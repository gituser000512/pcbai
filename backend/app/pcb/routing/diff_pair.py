"""Differential pair routing and net track length matching."""
from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Tuple

try:
    from app.pcb.layer_span import via_copper_layers
    from app.pcb.parser import PCBBoard, Pad
except ImportError:
    from backend.app.pcb.layer_span import via_copper_layers
    from backend.app.pcb.parser import PCBBoard, Pad

from .geometry import path_to_tracks_and_vias
from .grid import RoutingGrid
from .pathfinder import find_path


def measure_net_track_length_mm(board: PCBBoard, net_code: int) -> float:
    """Return total Euclidean track length (mm) for all segments on ``net_code``."""
    total = 0.0
    for tr in board.tracks:
        if tr.net_code == net_code:
            total += math.hypot(tr.x2_mm - tr.x1_mm, tr.y2_mm - tr.y1_mm)
    return round(total, 4)


def check_length_matching(
    board: PCBBoard,
    net_a: int,
    net_b: int,
    tolerance_mm: float = 0.5,
) -> Dict[str, Any]:
    """Compare routed track lengths of ``net_a`` and ``net_b`` against ``tolerance_mm``."""
    length_a = measure_net_track_length_mm(board, net_a)
    length_b = measure_net_track_length_mm(board, net_b)
    skew = round(abs(length_a - length_b), 4)
    return {
        "length_a_mm": length_a,
        "length_b_mm": length_b,
        "skew_mm": skew,
        "within_tolerance": skew <= tolerance_mm,
    }


def _collect_net_pads(board: PCBBoard, net_code: int) -> List[Pad]:
    pads: List[Pad] = []
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_code == net_code:
                pads.append(pad)
    return pads


def _pad_layers(pad: Pad, grid_layers: List[str]) -> List[str]:
    if "*.Cu" in pad.layers:
        return list(grid_layers)
    matched = [l for l in pad.layers if l in grid_layers]
    return matched if matched else list(grid_layers)


def _route_net_on_grid(
    board: PCBBoard,
    grid: RoutingGrid,
    net_code: int,
    track_width_mm: float,
    reserve_spacing_mm: float | None = None,
) -> None:
    pads = _collect_net_pads(board, net_code)
    if len(pads) < 2:
        return

    for idx in range(len(pads) - 1):
        p1 = pads[idx]
        p2 = pads[idx + 1]
        s_layers = _pad_layers(p1, grid.layers)
        e_layers = _pad_layers(p2, grid.layers)
        path = find_path(
            grid,
            p1.x_mm,
            p1.y_mm,
            s_layers,
            p2.x_mm,
            p2.y_mm,
            e_layers,
            net_code=net_code,
        )
        if not path:
            raise RuntimeError(
                f"Failed to route net {net_code} between ({p1.x_mm}, {p1.y_mm}) and ({p2.x_mm}, {p2.y_mm})"
            )

        tracks, vias = path_to_tracks_and_vias(
            grid,
            path,
            (p1.x_mm, p1.y_mm),
            (p2.x_mm, p2.y_mm),
            net_code=net_code,
            trace_width_mm=track_width_mm,
        )
        board.tracks.extend(tracks)
        board.vias.extend(vias)

        if reserve_spacing_mm is not None:
            half_reserve = track_width_mm / 2.0 + reserve_spacing_mm + track_width_mm / 2.0
            for tr in tracks:
                if tr.layer in grid.layer_to_idx:
                    li = grid.layer_to_idx[tr.layer]
                    grid.mark_segment(
                        li,
                        tr.x1_mm,
                        tr.y1_mm,
                        tr.x2_mm,
                        tr.y2_mm,
                        half_reserve,
                        net_code,
                    )
            for via in vias:
                for lyr in via_copper_layers(via.layers, grid.layers):
                    if lyr in grid.layer_to_idx:
                        li = grid.layer_to_idx[lyr]
                        grid.mark_circle(
                            li,
                            via.x_mm,
                            via.y_mm,
                            via.size_mm / 2.0 + reserve_spacing_mm + track_width_mm / 2.0,
                            net_code,
                        )


def route_differential_pair(
    board: PCBBoard,
    net_p: int,
    net_n: int,
    pair_spacing_mm: float,
    track_width_mm: float,
    clearance_mm: float,
) -> Tuple[PCBBoard, float]:
    """Route ``net_p`` and ``net_n`` on ``board`` reserving ``pair_spacing_mm`` between them.

    Returns ``(updated_board, skew_mm)``.
    """
    work_board = copy.deepcopy(board)
    grid = RoutingGrid.from_board(
        work_board,
        res_mm=0.25,
        clearance_mm=clearance_mm,
        trace_width_mm=track_width_mm,
    )

    _route_net_on_grid(
        work_board,
        grid,
        net_p,
        track_width_mm=track_width_mm,
        reserve_spacing_mm=pair_spacing_mm,
    )
    _route_net_on_grid(
        work_board,
        grid,
        net_n,
        track_width_mm=track_width_mm,
        reserve_spacing_mm=None,
    )

    skew_mm = round(
        abs(
            measure_net_track_length_mm(work_board, net_p)
            - measure_net_track_length_mm(work_board, net_n)
        ),
        4,
    )
    return work_board, skew_mm


def optimize_length_matching(
    board: PCBBoard,
    net_a: int,
    net_b: int,
    tolerance_mm: float = 0.5,
    max_jogs: int = 10,
) -> Tuple[PCBBoard, Dict[str, Any]]:
    """Add bounded meander jogs on the shorter net's longest straight segments if skew > tolerance_mm."""
    work_board = copy.deepcopy(board)
    for _ in range(max_jogs):
        status = check_length_matching(work_board, net_a, net_b, tolerance_mm=tolerance_mm)
        if status["within_tolerance"]:
            return work_board, status

        shorter_net = net_a if status["length_a_mm"] < status["length_b_mm"] else net_b
        needed_mm = status["skew_mm"]

        best_idx = -1
        best_len = 0.0
        for idx, tr in enumerate(work_board.tracks):
            if tr.net_code == shorter_net:
                seg_len = math.hypot(tr.x2_mm - tr.x1_mm, tr.y2_mm - tr.y1_mm)
                if seg_len > best_len:
                    best_len = seg_len
                    best_idx = idx

        if best_idx == -1 or best_len <= 0.4:
            return work_board, status

        tr = work_board.tracks[best_idx]
        ux = (tr.x2_mm - tr.x1_mm) / best_len
        uy = (tr.y2_mm - tr.y1_mm) / best_len
        nx, ny = -uy, ux

        margin = min(0.5, best_len * 0.15)
        usable = best_len - 2.0 * margin
        if usable <= 0.1:
            return work_board, status

        w = min(1.0, usable * 0.5)
        h = min(needed_mm / 2.0, 2.0)

        mx = (tr.x1_mm + tr.x2_mm) / 2.0
        my = (tr.y1_mm + tr.y2_mm) / 2.0

        def _min_other_dist(sign: float) -> float:
            px = mx + sign * nx * h
            py = my + sign * ny * h
            min_d = float("inf")
            for other in work_board.tracks:
                if other.net_code != shorter_net and other.layer == tr.layer:
                    ox = (other.x1_mm + other.x2_mm) / 2.0
                    oy = (other.y1_mm + other.y2_mm) / 2.0
                    min_d = min(min_d, math.hypot(px - ox, py - oy))
            return min_d

        sign = 1.0 if _min_other_dist(1.0) >= _min_other_dist(-1.0) else -1.0

        p0 = (tr.x1_mm, tr.y1_mm)
        p1 = (round(mx - ux * w / 2.0, 4), round(my - uy * w / 2.0, 4))
        p2 = (round(p1[0] + sign * nx * h, 4), round(p1[1] + sign * ny * h, 4))
        p3 = (round(p2[0] + ux * w, 4), round(p2[1] + uy * w, 4))
        p4 = (round(mx + ux * w / 2.0, 4), round(my + uy * w / 2.0, 4))
        p5 = (tr.x2_mm, tr.y2_mm)

        new_tracks = []
        for (ax, ay), (bx, by) in [(p0, p1), (p1, p2), (p2, p3), (p3, p4), (p4, p5)]:
            if math.hypot(bx - ax, by - ay) > 1e-6:
                seg = copy.copy(tr)
                seg.x1_mm = ax
                seg.y1_mm = ay
                seg.x2_mm = bx
                seg.y2_mm = by
                new_tracks.append(seg)

        work_board.tracks[best_idx : best_idx + 1] = new_tracks

    return work_board, check_length_matching(work_board, net_a, net_b, tolerance_mm=tolerance_mm)
