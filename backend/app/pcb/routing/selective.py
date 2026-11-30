"""Selective routing, region routing, and locked copper preservation."""
from __future__ import annotations

import copy
import math
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

try:
    from app.pcb.layer_span import via_copper_layers
    from app.pcb.parser import PCBBoard, Pad, TrackSegment, Via
except ImportError:
    from backend.app.pcb.layer_span import via_copper_layers
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment, Via

from .geometry import path_to_tracks_and_vias
from .grid import RoutingGrid
from .pathfinder import find_path


def _track_key(tr: TrackSegment) -> Tuple[Any, ...]:
    return (
        round(tr.x1_mm, 4),
        round(tr.y1_mm, 4),
        round(tr.x2_mm, 4),
        round(tr.y2_mm, 4),
        tr.layer,
        tr.net_code,
    )


def _via_key(v: Via) -> Tuple[Any, ...]:
    return (round(v.x_mm, 4), round(v.y_mm, 4), tuple(v.layers), v.net_code)


def _pad_layers(pad: Pad, grid_layers: List[str]) -> List[str]:
    if "*.Cu" in pad.layers:
        return list(grid_layers)
    matched = [l for l in pad.layers if l in grid_layers]
    return matched if matched else list(grid_layers)


def _collect_net_pads(board: PCBBoard, net_code: int) -> List[Pad]:
    pads: List[Pad] = []
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_code == net_code:
                pads.append(pad)
    return pads


def _connection_order(board: PCBBoard, net_codes: Iterable[int]) -> List[int]:
    """Order nets deterministically, routing the most constrained nets first.

    Multi-pad nets and nets spanning a larger area consume more routing
    flexibility.  Scheduling them before short, simple nets reduces the chance
    that easy routes occupy the corridors needed by harder connections.  The
    net code is the final tie-breaker so repeated runs remain reproducible.
    """
    unique_codes = {int(nc) for nc in net_codes if int(nc) > 0}

    def priority(nc: int) -> Tuple[int, float, int]:
        pads = _collect_net_pads(board, nc)
        span = 0.0
        for i, pad in enumerate(pads):
            for other in pads[i + 1:]:
                span = max(span, math.hypot(pad.x_mm - other.x_mm, pad.y_mm - other.y_mm))
        return (-len(pads), -span, nc)

    return sorted(unique_codes, key=priority)


def _is_net_connected(board: PCBBoard, net_code: int) -> bool:
    """Check if all pads on ``net_code`` are connected by existing tracks/vias."""
    pads = _collect_net_pads(board, net_code)
    if len(pads) < 2:
        return True
    tracks = [tr for tr in board.tracks if tr.net_code == net_code]
    if not tracks:
        return False

    # Build simple adjacency over quantized endpoints
    def q(x: float, y: float) -> Tuple[int, int]:
        return (round(x * 100), round(y * 100))

    adj: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    for tr in tracks:
        a = q(tr.x1_mm, tr.y1_mm)
        b = q(tr.x2_mm, tr.y2_mm)
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)

    start = q(pads[0].x_mm, pads[0].y_mm)
    visited: Set[Tuple[int, int]] = {start}
    stack = [start]
    while stack:
        cur = stack.pop()
        for nxt in adj.get(cur, []):
            if nxt not in visited:
                visited.add(nxt)
                stack.append(nxt)

    return all(q(p.x_mm, p.y_mm) in visited for p in pads)


def route_selected_nets(
    board: PCBBoard,
    net_codes: Iterable[int],
    track_width_mm: float = 0.25,
    clearance_mm: float = 0.2,
    locked_track_keys: Optional[Set[Tuple[Any, ...]]] = None,
    locked_via_keys: Optional[Set[Tuple[Any, ...]]] = None,
    preserve_original_copper: bool = True,
) -> Tuple[PCBBoard, Dict[str, Any]]:
    """Route only ``net_codes`` while preserving original and locked copper."""
    work_board = copy.deepcopy(board)
    locked_t = set(locked_track_keys or set())
    locked_v = set(locked_via_keys or set())

    if preserve_original_copper:
        for tr in work_board.tracks:
            locked_t.add(_track_key(tr))
        for v in work_board.vias:
            locked_v.add(_via_key(v))

    grid = RoutingGrid.from_board(
        work_board,
        res_mm=0.25,
        clearance_mm=clearance_mm,
        trace_width_mm=track_width_mm,
    )

    routed_nets: List[int] = []
    failed_nets: List[int] = []

    for nc in _connection_order(work_board, net_codes):
        pads = _collect_net_pads(work_board, nc)
        if len(pads) < 2:
            routed_nets.append(nc)
            continue

        ok = True
        for i in range(len(pads) - 1):
            p1, p2 = pads[i], pads[i + 1]
            path = find_path(
                grid,
                p1.x_mm,
                p1.y_mm,
                _pad_layers(p1, grid.layers),
                p2.x_mm,
                p2.y_mm,
                _pad_layers(p2, grid.layers),
                net_code=nc,
            )
            if not path:
                ok = False
                break
            tracks, vias = path_to_tracks_and_vias(
                grid,
                path,
                (p1.x_mm, p1.y_mm),
                (p2.x_mm, p2.y_mm),
                net_code=nc,
                trace_width_mm=track_width_mm,
            )
            work_board.tracks.extend(tracks)
            work_board.vias.extend(vias)
            for tr in tracks:
                if tr.layer in grid.layer_to_idx:
                    grid.mark_segment(
                        grid.layer_to_idx[tr.layer],
                        tr.x1_mm,
                        tr.y1_mm,
                        tr.x2_mm,
                        tr.y2_mm,
                        track_width_mm / 2.0 + clearance_mm,
                        nc,
                    )
            for via in vias:
                for lyr in via_copper_layers(via.layers, grid.layers):
                    if lyr in grid.layer_to_idx:
                        grid.mark_circle(
                            grid.layer_to_idx[lyr],
                            via.x_mm,
                            via.y_mm,
                            via.size_mm / 2.0 + clearance_mm,
                            nc,
                        )
        if ok:
            routed_nets.append(nc)
        else:
            failed_nets.append(nc)

    return work_board, {
        "routed_nets": routed_nets,
        "failed_nets": failed_nets,
        "locked_tracks_preserved": len(locked_t),
        "locked_vias_preserved": len(locked_v),
    }


def route_incomplete_nets(
    board: PCBBoard,
    track_width_mm: float = 0.25,
    clearance_mm: float = 0.2,
    preserve_original_copper: bool = True,
) -> Tuple[PCBBoard, Dict[str, Any]]:
    """Route only nets that are not yet electrically connected."""
    incomplete = [
        nc
        for nc in board.nets.keys()
        if nc > 0 and not _is_net_connected(board, nc)
    ]
    return route_selected_nets(
        board,
        incomplete,
        track_width_mm=track_width_mm,
        clearance_mm=clearance_mm,
        preserve_original_copper=preserve_original_copper,
    )


def route_selected_region(
    board: PCBBoard,
    region: Tuple[float, float, float, float],
    track_width_mm: float = 0.25,
    clearance_mm: float = 0.2,
) -> Tuple[PCBBoard, Dict[str, Any]]:
    """Route nets that have at least one pad inside ``(xmin, ymin, xmax, ymax)``."""
    xmin, ymin, xmax, ymax = region
    region_nets: Set[int] = set()
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_code > 0 and xmin <= pad.x_mm <= xmax and ymin <= pad.y_mm <= ymax:
                region_nets.add(pad.net_code)
    return route_selected_nets(
        board,
        sorted(region_nets),
        track_width_mm=track_width_mm,
        clearance_mm=clearance_mm,
        preserve_original_copper=True,
    )


def reroute_selected_nets(
    board: PCBBoard,
    net_codes: Iterable[int],
    locked_track_keys: Optional[Set[Tuple[Any, ...]]] = None,
    locked_via_keys: Optional[Set[Tuple[Any, ...]]] = None,
    track_width_mm: float = 0.25,
    clearance_mm: float = 0.2,
) -> Tuple[PCBBoard, Dict[str, Any]]:
    """Remove unlocked generated routes for ``net_codes`` and re-route them, preserving locked copper."""
    work_board = copy.deepcopy(board)
    target_nets = set(net_codes)
    locked_t = set(locked_track_keys or set())
    locked_v = set(locked_via_keys or set())

    work_board.tracks = [
        tr for tr in work_board.tracks
        if tr.net_code not in target_nets or _track_key(tr) in locked_t
    ]
    work_board.vias = [
        v for v in work_board.vias
        if v.net_code not in target_nets or _via_key(v) in locked_v
    ]

    return route_selected_nets(
        work_board,
        sorted(target_nets),
        track_width_mm=track_width_mm,
        clearance_mm=clearance_mm,
        locked_track_keys=locked_t,
        locked_via_keys=locked_v,
        preserve_original_copper=False,
    )
