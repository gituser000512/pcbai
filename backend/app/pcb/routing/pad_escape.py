"""Geometry-aware pad escape candidate generation for fine-pitch and off-grid pads."""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import List, Tuple

try:
    from app.pcb.connectivity import _expand_layers
    from app.pcb.parser import PCBBoard, Pad, TrackSegment
except ImportError:
    from backend.app.pcb.connectivity import _expand_layers
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment

from .grid import RoutingGrid
from .validator import validate_route


@dataclass
class EscapeCandidate:
    layer: str
    wx: float
    wy: float
    tracks: List[TrackSegment]
    score: float


def generate_escape_candidates(
    board: PCBBoard,
    grid: RoutingGrid,
    pad: Pad,
    net_code: int,
    trace_width_mm: float = 0.25,
    clearance_mm: float = 0.20,
    edge_clearance_mm: float = 0.30,
    max_candidates: int = 8,
) -> List[EscapeCandidate]:
    """Generate and validate legal pad-escape segments to nearby passable grid cells."""
    copper_layers = board.copper_layers or ["F.Cu", "B.Cu"]
    pad_layers = sorted(_expand_layers(pad.layers, copper_layers) & set(grid.layers))
    if not pad_layers:
        return []

    gx0, gy0 = grid.to_grid(pad.x_mm, pad.y_mm)
    candidates: List[EscapeCandidate] = []
    seen_pts: set[Tuple[str, int, int]] = set()

    # Search concentric rings around the pad center (radius 1..3 grid cells)
    for radius in (1, 2, 3):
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

                if len(candidates) >= max_candidates * 2:
                    break
            if len(candidates) >= max_candidates * 2:
                break
        if len(candidates) >= max_candidates:
            break

    candidates.sort(key=lambda c: (c.score, c.layer, c.wx, c.wy))
    if not candidates:
        candidates = _local_fine_escape(
            board, grid, pad, net_code, pad_layers,
            trace_width_mm=trace_width_mm, clearance_mm=clearance_mm,
            edge_clearance_mm=edge_clearance_mm, max_candidates=max_candidates,
        )
    return candidates[:max_candidates]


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
) -> List[EscapeCandidate]:
    """Bounded 0.125mm local fine-grid search from pad to a passable global grid cell."""
    from .geometry import path_to_tracks_and_vias
    from .pathfinder import find_path

    min_x = max(global_grid.min_x, pad.x_mm - window_mm)
    min_y = max(global_grid.min_y, pad.y_mm - window_mm)
    max_x = min(global_grid.max_x, pad.x_mm + window_mm)
    max_y = min(global_grid.max_y, pad.y_mm + window_mm)
    fine = RoutingGrid(min_x, min_y, max_x, max_y, res_mm=fine_res_mm, layers=pad_layers)
    inflate = clearance_mm + trace_width_mm / 2.0

    for fp in board.footprints:
        for op in fp.pads:
            if abs(op.x_mm - pad.x_mm) > window_mm + 2.0 or abs(op.y_mm - pad.y_mm) > window_mm + 2.0:
                continue
            nc = op.net_code if op.net_code > 0 else -1
            hw = op.width_mm / 2.0 + inflate
            hh = op.height_mm / 2.0 + inflate
            for lyr in pad_layers:
                if "*.Cu" in op.layers or lyr in op.layers:
                    fine.mark_rect(fine.layer_to_idx[lyr], op.x_mm - hw, op.y_mm - hh, op.x_mm + hw, op.y_mm + hh, nc)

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
                    li = global_grid.layer_to_idx[lyr]
                    if not global_grid.is_passable(li, gx, gy, net_code):
                        continue
                    path = find_path(
                        fine, pad.x_mm, pad.y_mm, [lyr], wx, wy, [lyr],
                        net_code=net_code, via_cost=10.0, turn_cost=0.5, max_expansions=2000,
                    )
                    if not path:
                        continue
                    trs, _ = path_to_tracks_and_vias(
                        fine, path, (pad.x_mm, pad.y_mm), (wx, wy),
                        net_code=net_code, trace_width_mm=trace_width_mm,
                    )
                    ok, _ = validate_route(board, trs, [], net_code, clearance_mm=clearance_mm, edge_clearance_mm=edge_clearance_mm)
                    if ok:
                        results.append(EscapeCandidate(layer=lyr, wx=wx, wy=wy, tracks=trs, score=math.hypot(wx - pad.x_mm, wy - pad.y_mm)))
                        if len(results) >= max_candidates:
                            return results
    return results
