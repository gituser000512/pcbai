"""Geometry-aware pad escape candidate generation for fine-pitch and off-grid pads."""
from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from shapely.geometry import LineString

try:
    from app.pcb.connectivity import _expand_layers
    from app.pcb.models import Point
    from app.pcb.parser import PCBBoard, Pad, TrackSegment, Via
except ImportError:
    from backend.app.pcb.connectivity import _expand_layers
    from backend.app.pcb.models import Point
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment, Via

from .grid import RoutingGrid
from .validator import validate_route


@dataclass
class EscapeCandidate:
    layer: str
    wx: float
    wy: float
    tracks: List[TrackSegment]
    score: float
    vias: List[Via] = field(default_factory=list)


def _rotated_pad_bbox(pad: Pad) -> Tuple[float, float]:
    """Return axis-aligned (half_w, half_h) of a rotated pad."""
    theta = math.radians(-pad.rotation_deg)
    cos_t = abs(math.cos(theta))
    sin_t = abs(math.sin(theta))
    hw = (pad.width_mm * cos_t + pad.height_mm * sin_t) / 2.0
    hh = (pad.width_mm * sin_t + pad.height_mm * cos_t) / 2.0
    return hw, hh


def _pad_escape_directions(pad: Pad) -> List[Tuple[float, float, float]]:
    """Return unit escape directions (ux, uy, half_extent) ordered by pad-end first."""
    theta = math.radians(-pad.rotation_deg)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    # Local X axis in world coords: (cos_t, sin_t); Local Y axis: (-sin_t, cos_t)
    if pad.width_mm >= pad.height_mm:
        axes = [
            (cos_t, sin_t, pad.width_mm / 2.0),
            (-cos_t, -sin_t, pad.width_mm / 2.0),
            (-sin_t, cos_t, pad.height_mm / 2.0),
            (sin_t, -cos_t, pad.height_mm / 2.0),
        ]
    else:
        axes = [
            (-sin_t, cos_t, pad.height_mm / 2.0),
            (sin_t, -cos_t, pad.height_mm / 2.0),
            (cos_t, sin_t, pad.width_mm / 2.0),
            (-cos_t, -sin_t, pad.width_mm / 2.0),
        ]
    return axes


def _pad_end_escape_candidates(
    board: PCBBoard,
    grid: RoutingGrid,
    pad: Pad,
    net_code: int,
    pad_layers: List[str],
    trace_width_mm: float,
    clearance_mm: float,
    edge_clearance_mm: float,
    via_dia_mm: float,
    via_drill_mm: float,
    max_candidates: int,
    deadline: Optional[float] = None,
) -> List[EscapeCandidate]:
    """Generate short pad-end escape segments (including off-grid) to passable grid cells or vias."""
    results: List[EscapeCandidate] = []
    copper_layers = board.copper_layers or ["F.Cu", "B.Cu"]
    directions = _pad_escape_directions(pad)
    offsets = (0.25, 0.45, 0.70, 1.00)

    for ux, uy, half_ext in directions:
        if deadline is not None and time.perf_counter() >= deadline:
            break
        for extra in offsets:
            ex = pad.x_mm + ux * (half_ext + extra)
            ey = pad.y_mm + uy * (half_ext + extra)
            gx, gy = grid.to_grid(ex, ey)
            wx, wy = grid.to_world(gx, gy)

            for lyr in pad_layers:
                li = grid.layer_to_idx[lyr]
                # Direct pad-end to passable global grid cell
                if grid.is_passable(li, gx, gy, net_code):
                    t1 = TrackSegment(
                        x1_mm=pad.x_mm, y1_mm=pad.y_mm, x2_mm=ex, y2_mm=ey,
                        width_mm=trace_width_mm, layer=lyr, net_code=net_code, uuid=str(uuid.uuid4()),
                    )
                    segs = [t1]
                    if math.hypot(wx - ex, wy - ey) > 1e-4:
                        segs.append(TrackSegment(
                            x1_mm=ex, y1_mm=ey, x2_mm=wx, y2_mm=wy,
                            width_mm=trace_width_mm, layer=lyr, net_code=net_code, uuid=str(uuid.uuid4()),
                        ))
                    ok, _ = validate_route(
                        board, segs, [], net_code,
                        clearance_mm=clearance_mm, edge_clearance_mm=edge_clearance_mm,
                    )
                    if ok:
                        dist = math.hypot(wx - pad.x_mm, wy - pad.y_mm)
                        results.append(EscapeCandidate(layer=lyr, wx=wx, wy=wy, tracks=segs, score=dist))
                        if len(results) >= max_candidates:
                            return results

                # Alternative-layer escape via placement at (ex, ey)
                if len(grid.layers) > 1:
                    # Keep the physical via and the grid legality check at the
                    # same coordinate.  Checking the snapped cell while
                    # emitting an off-grid via can approve a location whose
                    # actual annulus intersects foreign copper.
                    vx, vy = wx, wy
                    t_via = TrackSegment(
                        x1_mm=pad.x_mm, y1_mm=pad.y_mm, x2_mm=vx, y2_mm=vy,
                        width_mm=trace_width_mm, layer=lyr, net_code=net_code, uuid=str(uuid.uuid4()),
                    )
                    via = Via(
                        x_mm=vx, y_mm=vy, size_mm=via_dia_mm, drill_mm=via_drill_mm,
                        layers=list(grid.layers), net_code=net_code, uuid=str(uuid.uuid4()),
                    )
                    for alt_lyr in grid.layers:
                        if alt_lyr == lyr:
                            continue
                        alt_li = grid.layer_to_idx[alt_lyr]
                        if not grid.is_passable(alt_li, gx, gy, net_code):
                            continue
                        ok_v, _ = validate_route(
                            board, [t_via], [via], net_code,
                            clearance_mm=clearance_mm, edge_clearance_mm=edge_clearance_mm,
                        )
                        if ok_v:
                            dist = math.hypot(vx - pad.x_mm, vy - pad.y_mm) + 0.5
                            results.append(EscapeCandidate(
                                layer=alt_lyr, wx=vx, wy=vy, tracks=[t_via], vias=[via], score=dist,
                            ))
                            if len(results) >= max_candidates:
                                return results
    return results


def _axial_escape_candidates(
    board: PCBBoard,
    grid: RoutingGrid,
    pad: Pad,
    net_code: int,
    pad_layers: List[str],
    trace_width_mm: float,
    clearance_mm: float,
    edge_clearance_mm: float,
    deadline: Optional[float] = None,
) -> List[EscapeCandidate]:
    """Generate straight centerline escape candidates along pad axes into passable grid cells."""
    rot = getattr(pad, "angle_deg", getattr(pad, "rotation_deg", 0.0)) or 0.0
    rad = math.radians(-rot)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    inflate = clearance_mm + trace_width_mm / 2.0
    axes = [
        (cos_a, sin_a, pad.width_mm / 2.0),
        (-cos_a, -sin_a, pad.width_mm / 2.0),
        (-sin_a, cos_a, pad.height_mm / 2.0),
        (sin_a, -cos_a, pad.height_mm / 2.0),
    ]

    results: List[EscapeCandidate] = []
    seen_pts: set[Tuple[str, int, int]] = set()

    for ux, uy, half_ext in axes:
        if deadline is not None and time.perf_counter() >= deadline:
            break
        for extra in (0.10, 0.35, 0.65):
            dist = half_ext + inflate + extra
            tx = pad.x_mm + ux * dist
            ty = pad.y_mm + uy * dist
            gx_c, gy_c = grid.to_grid(tx, ty)

            nearby: List[Tuple[float, int, int]] = []
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    gx, gy = gx_c + dx, gy_c + dy
                    wx, wy = grid.to_world(gx, gy)
                    nearby.append((math.hypot(wx - tx, wy - ty), gx, gy))
            nearby.sort(key=lambda item: item[0])

            for _, gx, gy in nearby[:6]:
                wx, wy = grid.to_world(gx, gy)
                for lyr in pad_layers:
                    li = grid.layer_to_idx[lyr]
                    if not grid.is_passable(li, gx, gy, net_code):
                        continue
                    if (lyr, gx, gy) in seen_pts:
                        continue
                    seen_pts.add((lyr, gx, gy))

                    segs: List[TrackSegment] = []
                    if math.hypot(wx - tx, wy - ty) < 0.02:
                        segs.append(
                            TrackSegment(
                                x1_mm=pad.x_mm,
                                y1_mm=pad.y_mm,
                                x2_mm=wx,
                                y2_mm=wy,
                                width_mm=trace_width_mm,
                                layer=lyr,
                                net_code=net_code,
                                uuid=str(uuid.uuid4()),
                            )
                        )
                    else:
                        segs.append(
                            TrackSegment(
                                x1_mm=pad.x_mm,
                                y1_mm=pad.y_mm,
                                x2_mm=tx,
                                y2_mm=ty,
                                width_mm=trace_width_mm,
                                layer=lyr,
                                net_code=net_code,
                                uuid=str(uuid.uuid4()),
                            )
                        )
                        segs.append(
                            TrackSegment(
                                x1_mm=tx,
                                y1_mm=ty,
                                x2_mm=wx,
                                y2_mm=wy,
                                width_mm=trace_width_mm,
                                layer=lyr,
                                net_code=net_code,
                                uuid=str(uuid.uuid4()),
                            )
                        )

                    ok, _ = validate_route(
                        board,
                        segs,
                        [],
                        net_code,
                        clearance_mm=clearance_mm,
                        edge_clearance_mm=edge_clearance_mm,
                    )
                    if ok:
                        score = sum(
                            math.hypot(s.x2_mm - s.x1_mm, s.y2_mm - s.y1_mm) for s in segs
                        )
                        results.append(
                            EscapeCandidate(layer=lyr, wx=wx, wy=wy, tracks=segs, score=score)
                        )
                        break

    return results


def _pad_local_offsets(pad: Pad, wx: float, wy: float) -> Tuple[float, float]:
    """Transform world point (wx, wy) into pad-local (|lx|, |ly|)."""
    rot = getattr(pad, "angle_deg", getattr(pad, "rotation_deg", 0.0)) or 0.0
    rad = math.radians(-rot)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    dx = wx - pad.x_mm
    dy = wy - pad.y_mm
    lx = dx * cos_a + dy * sin_a
    ly = -dx * sin_a + dy * cos_a
    return abs(lx), abs(ly)


def _is_inside_pad(pad: Pad, wx: float, wy: float) -> bool:
    """Return True if world point (wx, wy) falls inside the pad's own copper rectangle."""
    lx, ly = _pad_local_offsets(pad, wx, wy)
    return lx <= (pad.width_mm / 2.0 + 0.02) and ly <= (pad.height_mm / 2.0 + 0.02)


def _diversify_candidates(
    candidates: List[EscapeCandidate],
    pad: Pad,
    max_candidates: int,
    inflate_mm: float = 0.30,
) -> List[EscapeCandidate]:
    """Order candidates so true exterior escapes across all directions (N/S/E/W) are represented early."""
    if len(candidates) <= 1:
        return candidates[:max_candidates]

    def _sort_key(item: EscapeCandidate) -> Tuple[int, float, str, float, float]:
        lx, ly = _pad_local_offsets(pad, item.wx, item.wy)
        inside_copper = lx <= (pad.width_mm / 2.0 + 0.02) and ly <= (pad.height_mm / 2.0 + 0.02)
        inside_clearance = lx <= (pad.width_mm / 2.0 + inflate_mm - 0.05) and ly <= (pad.height_mm / 2.0 + inflate_mm - 0.05)
        tier = 2 if inside_copper else (1 if inside_clearance else 0)
        return (tier, item.score, item.layer, item.wx, item.wy)

    buckets: dict[int, List[EscapeCandidate]] = {0: [], 1: [], 2: [], 3: []}
    for c in sorted(candidates, key=_sort_key):
        angle = math.atan2(c.wy - pad.y_mm, c.wx - pad.x_mm)
        b = int(round(angle / (math.pi / 2.0))) % 4
        buckets[b].append(c)

    ordered: List[EscapeCandidate] = []
    bucket_keys = sorted(
        buckets.keys(),
        key=lambda k: _sort_key(buckets[k][0]) if buckets[k] else (999.0, float("inf"), "", 0.0, 0.0),
    )
    idx = 0
    while len(ordered) < max_candidates:
        added = False
        for k in bucket_keys:
            if idx < len(buckets[k]):
                ordered.append(buckets[k][idx])
                added = True
                if len(ordered) >= max_candidates:
                    break
        if not added:
            break
        idx += 1
    return ordered


def generate_escape_candidates(
    board: PCBBoard,
    grid: RoutingGrid,
    pad: Pad,
    net_code: int,
    trace_width_mm: float = 0.25,
    clearance_mm: float = 0.20,
    edge_clearance_mm: float = 0.30,
    max_candidates: int = 8,
    min_track_width_mm: Optional[float] = None,
    via_dia_mm: float = 0.60,
    via_drill_mm: float = 0.30,
    deadline: Optional[float] = None,
    max_work: Optional[int] = None,
    stats: Optional[Dict[str, int]] = None,
) -> List[EscapeCandidate]:
    """Generate and validate legal pad-escape segments to nearby passable grid cells."""
    copper_layers = board.copper_layers or ["F.Cu", "B.Cu"]
    pad_layers = sorted(_expand_layers(pad.layers, copper_layers) & set(grid.layers))
    if not pad_layers or (deadline is not None and time.perf_counter() >= deadline):
        return []
    if stats is None:
        stats = {}

    gx0, gy0 = grid.to_grid(pad.x_mm, pad.y_mm)
    candidates: List[EscapeCandidate] = _axial_escape_candidates(
        board,
        grid,
        pad,
        net_code,
        pad_layers,
        trace_width_mm=trace_width_mm,
        clearance_mm=clearance_mm,
        edge_clearance_mm=edge_clearance_mm,
        deadline=deadline,
    )
    seen_pts: set[Tuple[str, int, int]] = {
        (c.layer, *grid.to_grid(c.wx, c.wy)) for c in candidates
    }

    max_half = max(pad.width_mm, pad.height_mm) / 2.0
    min_escape_r = max(3, int(math.ceil((max_half + clearance_mm + trace_width_mm) / max(grid.res, 1e-4))) + 1)
    max_r = min(10, max(3, min_escape_r))

    # Search concentric rings around the pad center
    for radius in range(1, max_r + 1):
        if deadline is not None and time.perf_counter() >= deadline:
            break
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if max(abs(dx), abs(dy)) != radius:
                    continue
                gx, gy = gx0 + dx, gy0 + dy
                wx, wy = grid.to_world(gx, gy)
                for lyr in pad_layers:
                    li = grid.layer_to_idx[lyr]
                    if not grid.is_passable(li, gx, gy, net_code):
                        continue
                    if (lyr, gx, gy) in seen_pts:
                        continue
                    seen_pts.add((lyr, gx, gy))

                    # 1. Direct segment from pad center to (wx, wy)
                    tr_direct = TrackSegment(
                        x1_mm=pad.x_mm,
                        y1_mm=pad.y_mm,
                        x2_mm=wx,
                        y2_mm=wy,
                        width_mm=trace_width_mm,
                        layer=lyr,
                        net_code=net_code,
                        uuid=str(uuid.uuid4()),
                    )
                    ok, _ = validate_route(
                        board, [tr_direct], [], net_code,
                        clearance_mm=clearance_mm, edge_clearance_mm=edge_clearance_mm,
                    )
                    if ok:
                        dist = math.hypot(wx - pad.x_mm, wy - pad.y_mm)
                        candidates.append(EscapeCandidate(layer=lyr, wx=wx, wy=wy, tracks=[tr_direct], score=dist))
                        continue

                    # 2. Orthogonal-first dogleg: (pad.x, pad.y) -> (wx, pad.y) -> (wx, wy)
                    if abs(wx - pad.x_mm) > 1e-4 and abs(wy - pad.y_mm) > 1e-4:
                        for mid_x, mid_y in ((wx, pad.y_mm), (pad.x_mm, wy)):
                            t1 = TrackSegment(
                                x1_mm=pad.x_mm, y1_mm=pad.y_mm, x2_mm=mid_x, y2_mm=mid_y,
                                width_mm=trace_width_mm, layer=lyr, net_code=net_code, uuid=str(uuid.uuid4()),
                            )
                            t2 = TrackSegment(
                                x1_mm=mid_x, y1_mm=mid_y, x2_mm=wx, y2_mm=wy,
                                width_mm=trace_width_mm, layer=lyr, net_code=net_code, uuid=str(uuid.uuid4()),
                            )
                            ok2, _ = validate_route(
                                board, [t1, t2], [], net_code,
                                clearance_mm=clearance_mm, edge_clearance_mm=edge_clearance_mm,
                            )
                            if ok2:
                                dist = abs(wx - pad.x_mm) + abs(wy - pad.y_mm) + 0.1
                                candidates.append(EscapeCandidate(layer=lyr, wx=wx, wy=wy, tracks=[t1, t2], score=dist))
                                break

                if len(candidates) >= max_candidates * 3:
                    break
            if len(candidates) >= max_candidates * 3:
                break
        if len(candidates) >= max_candidates * 2:
            break

    # 3. Pad-end & via escape if concentric ring search found nothing
    if not candidates:
        widths_to_try = [trace_width_mm]
        if min_track_width_mm is not None and 0 < min_track_width_mm < trace_width_mm:
            widths_to_try.append(min_track_width_mm)
        for tw in widths_to_try:
            candidates = _pad_end_escape_candidates(
                board, grid, pad, net_code, pad_layers,
                trace_width_mm=tw, clearance_mm=clearance_mm,
                edge_clearance_mm=edge_clearance_mm,
                via_dia_mm=via_dia_mm, via_drill_mm=via_drill_mm,
                max_candidates=max_candidates,
                deadline=deadline,
            )
            if candidates:
                break

    # 4. Adaptive local fine-grid search (0.125 mm, then 0.0625 mm)
    if not candidates:
        fine_widths = [trace_width_mm]
        if min_track_width_mm is not None and 0 < min_track_width_mm < trace_width_mm:
            fine_widths.append(min_track_width_mm)
        for tw in fine_widths:
            for fine_res in (0.125, 0.0625):
                candidates = _local_fine_escape(
                    board, grid, pad, net_code, pad_layers,
                    trace_width_mm=tw, clearance_mm=clearance_mm,
                    edge_clearance_mm=edge_clearance_mm, max_candidates=max_candidates,
                    fine_res_mm=fine_res,
                    via_dia_mm=via_dia_mm, via_drill_mm=via_drill_mm,
                    deadline=deadline, max_work=max_work, stats=stats,
                )
                if candidates:
                    break
            if candidates:
                break
                break

    return _diversify_candidates(
        candidates,
        pad,
        max_candidates,
        inflate_mm=clearance_mm + trace_width_mm / 2.0,
    )


def _local_fine_escape(
    board: PCBBoard,
    global_grid: RoutingGrid,
    pad: Pad,
    net_code: int,
    pad_layers: List[str],
    trace_width_mm: float = 0.25,
    clearance_mm: float = 0.20,
    edge_clearance_mm: float = 0.30,
    max_candidates: int = 4,
    window_mm: float = 2.0,
    fine_res_mm: float = 0.125,
    via_dia_mm: float = 0.60,
    via_drill_mm: float = 0.30,
    deadline: Optional[float] = None,
    max_work: Optional[int] = None,
    stats: Optional[Dict[str, int]] = None,
) -> List[EscapeCandidate]:
    """Bounded local fine-grid search from pad to a passable global grid cell."""
    from .geometry import path_to_tracks_and_vias
    from .pathfinder import find_path

    if stats is None:
        stats = {}
    if deadline is not None and time.perf_counter() >= deadline:
        return []
    if max_work is not None and stats.get("expansions", 0) >= max_work:
        return []

    min_x = max(global_grid.min_x, pad.x_mm - window_mm)
    min_y = max(global_grid.min_y, pad.y_mm - window_mm)
    max_x = min(global_grid.max_x, pad.x_mm + window_mm)
    max_y = min(global_grid.max_y, pad.y_mm + window_mm)
    fine = RoutingGrid(min_x, min_y, max_x, max_y, res_mm=fine_res_mm, layers=pad_layers)
    fine.copper_stack = global_grid.copper_stack
    fine.trace_width_mm = trace_width_mm
    inflate = clearance_mm + trace_width_mm / 2.0

    for fp in board.footprints:
        for op in fp.pads:
            if abs(op.x_mm - pad.x_mm) > window_mm + 2.0 or abs(op.y_mm - pad.y_mm) > window_mm + 2.0:
                continue
            nc = op.net_code if op.net_code > 0 else -1
            if op.drill_mm > 0:
                fine.mark_hole(op.x_mm, op.y_mm, op.drill_mm)
            for lyr in pad_layers:
                if "*.Cu" in op.layers or lyr in op.layers:
                    if op.custom_copper_geometry is not None:
                        fine.mark_geometry(fine.layer_to_idx[lyr], op.custom_copper_geometry, nc, inflate)
                    else:
                        fine.mark_rotated_rect(
                            fine.layer_to_idx[lyr], op.x_mm, op.y_mm,
                            op.width_mm / 2.0 + inflate, op.height_mm / 2.0 + inflate,
                            -op.rotation_deg, nc,
                        )

    for track in board.tracks:
        radius = track.width_mm / 2.0 + inflate
        if (
            track.layer in fine.layer_to_idx
            and max(track.x1_mm, track.x2_mm) + radius >= min_x
            and min(track.x1_mm, track.x2_mm) - radius <= max_x
            and max(track.y1_mm, track.y2_mm) + radius >= min_y
            and min(track.y1_mm, track.y2_mm) - radius <= max_y
        ):
            line = LineString([(track.x1_mm, track.y1_mm), (track.x2_mm, track.y2_mm)])
            fine.mark_geometry(fine.layer_to_idx[track.layer], line, track.net_code or -1, radius)

    for via in board.vias:
        radius = via.size_mm / 2.0 + inflate
        if min_x - radius <= via.x_mm <= max_x + radius and min_y - radius <= via.y_mm <= max_y + radius:
            fine.mark_hole(via.x_mm, via.y_mm, via.drill_mm)
            for li in range(len(fine.layers)):
                fine.mark_circle(li, via.x_mm, via.y_mm, radius, via.net_code or -1)

    gx0, gy0 = global_grid.to_grid(pad.x_mm, pad.y_mm)
    results: List[EscapeCandidate] = []
    for radius in (2, 3, 4):
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if max(abs(dx), abs(dy)) != radius:
                    continue
                gx, gy = gx0 + dx, gy0 + dy
                wx, wy = global_grid.to_world(gx, gy)
                if not (min_x <= wx <= max_x and min_y <= wy <= max_y):
                    continue
                for lyr in pad_layers:
                    used = stats.get("expansions", 0)
                    remaining = min(2000, max_work - used) if max_work is not None else 2000
                    if remaining <= 0 or (deadline is not None and time.perf_counter() >= deadline):
                        return results
                    li = global_grid.layer_to_idx[lyr]
                    if not global_grid.is_passable(li, gx, gy, net_code):
                        continue
                    local_stats: Dict[str, int] = {}
                    path = find_path(
                        fine, pad.x_mm, pad.y_mm, [lyr], wx, wy, [lyr],
                        net_code=net_code, via_cost=10.0, turn_cost=0.5, max_expansions=remaining,
                        via_size_mm=via_dia_mm, via_drill_mm=via_drill_mm,
                        deadline=deadline, stats=local_stats,
                    )
                    stats["expansions"] = used + local_stats.get("expansions", 0)
                    if not path:
                        continue
                    trs, vias = path_to_tracks_and_vias(
                        fine, path, (pad.x_mm, pad.y_mm), (wx, wy),
                        net_code=net_code, trace_width_mm=trace_width_mm,
                        via_size_mm=via_dia_mm, via_drill_mm=via_drill_mm,
                    )
                    # Preserve and validate every via generated by a
                    # multi-layer fine-grid path before exporting it.
                    ok, _ = validate_route(board, trs, vias, net_code, clearance_mm=clearance_mm, edge_clearance_mm=edge_clearance_mm)
                    if ok:
                        results.append(EscapeCandidate(layer=lyr, wx=wx, wy=wy, tracks=trs, vias=vias, score=math.hypot(wx - pad.x_mm, wy - pad.y_mm)))
                        if len(results) >= max_candidates:
                            return results
    return results
