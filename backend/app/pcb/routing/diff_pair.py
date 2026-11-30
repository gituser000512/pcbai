"""Differential pair routing and net track length matching."""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from app.pcb.layer_span import via_copper_layers
    from app.pcb.parser import PCBBoard, Pad, TrackSegment as Track, Via
except ImportError:
    from backend.app.pcb.layer_span import via_copper_layers
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment as Track, Via

from .geometry import path_to_tracks_and_vias
from .grid import RoutingGrid
from .pathfinder import find_path
from .validator import validate_board_copper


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


_DIFF_PAIR_PATTERNS = [
    (re.compile(r"^(.+?)(_P|\+)$", re.IGNORECASE), re.compile(r"^(.+?)(_N|-)$", re.IGNORECASE)),
    (re.compile(r"^(.+?)(_DP|DP)$", re.IGNORECASE), re.compile(r"^(.+?)(_DM|DM)$", re.IGNORECASE)),
    (re.compile(r"^(.+?)(_POS)$", re.IGNORECASE), re.compile(r"^(.+?)(_NEG)$", re.IGNORECASE)),
    (re.compile(r"^(.+?)(P)$"), re.compile(r"^(.+?)(N)$")),
]


def identify_differential_pairs(
    board: PCBBoard,
    explicit_pairs: Optional[List[Tuple[int, int]]] = None,
) -> List[Dict[str, Any]]:
    """Identify differential pairs from net names or explicit (net_p, net_n) tuples."""
    pairs: List[Dict[str, Any]] = []
    seen: set[Tuple[int, int]] = set()

    if explicit_pairs:
        for net_p, net_n in explicit_pairs:
            if net_p == net_n or (net_p, net_n) in seen or (net_n, net_p) in seen:
                continue
            name_p = board.nets.get(net_p, str(net_p))
            name_n = board.nets.get(net_n, str(net_n))
            pairs.append({
                "net_p": net_p,
                "net_n": net_n,
                "name_p": name_p,
                "name_n": name_n,
                "base_name": f"{name_p}/{name_n}",
            })
            seen.add((net_p, net_n))

    net_items = [
        (code, getattr(net_obj, "name", str(net_obj)))
        for code, net_obj in board.nets.items()
        if code > 0 and getattr(net_obj, "name", net_obj)
    ]
    for p_pat, n_pat in _DIFF_PAIR_PATTERNS:
        pos_by_base: Dict[str, Tuple[int, str]] = {}
        neg_by_base: Dict[str, Tuple[int, str]] = {}
        for code, name in net_items:
            m_p = p_pat.match(name)
            if m_p:
                pos_by_base[m_p.group(1).upper()] = (code, name)
                continue
            m_n = n_pat.match(name)
            if m_n:
                neg_by_base[m_n.group(1).upper()] = (code, name)
        for base, (code_p, name_p) in pos_by_base.items():
            if base in neg_by_base:
                code_n, name_n = neg_by_base[base]
                if code_p == code_n or (code_p, code_n) in seen or (code_n, code_p) in seen:
                    continue
                pairs.append({
                    "net_p": code_p,
                    "net_n": code_n,
                    "name_p": name_p,
                    "name_n": name_n,
                    "base_name": base,
                })
                seen.add((code_p, code_n))
    return pairs


def _pair_pad_endpoints(
    board: PCBBoard,
    net_p: int,
    net_n: int,
) -> Optional[Tuple[Pad, Pad, Pad, Pad]]:
    """Return (p1_p, p2_p, p1_n, p2_n) ordered by proximity for 2-pad differential nets."""
    pads_p = _collect_net_pads(board, net_p)
    pads_n = _collect_net_pads(board, net_n)
    if len(pads_p) != 2 or len(pads_n) != 2:
        return None
    d_same = math.hypot(pads_p[0].x_mm - pads_n[0].x_mm, pads_p[0].y_mm - pads_n[0].y_mm) + math.hypot(
        pads_p[1].x_mm - pads_n[1].x_mm, pads_p[1].y_mm - pads_n[1].y_mm
    )
    d_swap = math.hypot(pads_p[0].x_mm - pads_n[1].x_mm, pads_p[0].y_mm - pads_n[1].y_mm) + math.hypot(
        pads_p[1].x_mm - pads_n[0].x_mm, pads_p[1].y_mm - pads_n[0].y_mm
    )
    if d_swap < d_same:
        return pads_p[0], pads_p[1], pads_n[1], pads_n[0]
    return pads_p[0], pads_p[1], pads_n[0], pads_n[1]


def _route_coupled_pair_on_grid(
    board: PCBBoard,
    net_p: int,
    net_n: int,
    pair_spacing_mm: float,
    track_width_mm: float,
    clearance_mm: float,
) -> bool:
    """Route a 2-pin differential pair using coupled centerline offset geometry.

    Returns True if coupled routing succeeded, False if fallback is needed.
    """
    endpoints = _pair_pad_endpoints(board, net_p, net_n)
    if endpoints is None:
        return False
    p1_p, p2_p, p1_n, p2_n = endpoints

    pitch = track_width_mm + pair_spacing_mm
    half_pitch = pitch / 2.0

    # Centerline grid with inflated clearance so both offset traces fit cleanly.
    center_grid = RoutingGrid.from_board(
        board,
        res_mm=0.25,
        # Keep the centerline search conservative for foreign copper, while
        # allowing the pair's own two endpoint pads to be accessed.  The
        # generated offset traces and vias are checked against full geometry
        # immediately after generation.
        clearance_mm=clearance_mm,
        trace_width_mm=track_width_mm,
    )

    s_mid_x = (p1_p.x_mm + p1_n.x_mm) / 2.0
    s_mid_y = (p1_p.y_mm + p1_n.y_mm) / 2.0
    e_mid_x = (p2_p.x_mm + p2_n.x_mm) / 2.0
    e_mid_y = (p2_p.y_mm + p2_n.y_mm) / 2.0

    s_layers = _pad_layers(p1_p, center_grid.layers)
    e_layers = _pad_layers(p2_p, center_grid.layers)

    # Release only the pair's own pad cells so the centerline can enter/exit.
    # Foreign copper, keepouts, and boundaries remain blocked in the grid.
    clear_r = max(2.0, half_pitch + max(p1_p.width_mm, p1_p.height_mm) / 2.0 + clearance_mm + 0.5)
    for lyr in s_layers:
        if lyr in center_grid.layer_to_idx:
            center_grid.release_owned_circle(
                center_grid.layer_to_idx[lyr], s_mid_x, s_mid_y, clear_r, {net_p, net_n}
            )
    for lyr in e_layers:
        if lyr in center_grid.layer_to_idx:
            center_grid.release_owned_circle(
                center_grid.layer_to_idx[lyr], e_mid_x, e_mid_y, clear_r, {net_p, net_n}
            )

    path = find_path(
        center_grid,
        s_mid_x,
        s_mid_y,
        s_layers,
        e_mid_x,
        e_mid_y,
        e_layers,
        # The centerline is temporary geometry; use the free-cell owner so
        # released pair-pad cells remain passable without admitting foreign
        # copper or keepouts.
        net_code=0,
    )
    if not path:
        return False

    center_tracks, center_vias = path_to_tracks_and_vias(
        center_grid,
        path,
        (s_mid_x, s_mid_y),
        (e_mid_x, e_mid_y),
        net_code=0,
        trace_width_mm=track_width_mm,
    )
    if not center_tracks:
        return False

    # Determine consistent normal orientation so net_p stays on p1_p's side.
    first_tr = center_tracks[0]
    flen = math.hypot(first_tr.x2_mm - first_tr.x1_mm, first_tr.y2_mm - first_tr.y1_mm)
    if flen < 1e-6:
        return False
    fnx = -(first_tr.y2_mm - first_tr.y1_mm) / flen
    fny = (first_tr.x2_mm - first_tr.x1_mm) / flen
    side_dot = (p1_p.x_mm - s_mid_x) * fnx + (p1_p.y_mm - s_mid_y) * fny
    orient = 1.0 if side_dot >= 0 else -1.0

    p_tracks: List[Track] = []
    n_tracks: List[Track] = []
    for tr in center_tracks:
        seg_len = math.hypot(tr.x2_mm - tr.x1_mm, tr.y2_mm - tr.y1_mm)
        if seg_len < 1e-6:
            continue
        nx = -(tr.y2_mm - tr.y1_mm) / seg_len * orient
        ny = (tr.x2_mm - tr.x1_mm) / seg_len * orient
        p_tracks.append(Track(
            x1_mm=round(tr.x1_mm + nx * half_pitch, 4),
            y1_mm=round(tr.y1_mm + ny * half_pitch, 4),
            x2_mm=round(tr.x2_mm + nx * half_pitch, 4),
            y2_mm=round(tr.y2_mm + ny * half_pitch, 4),
            width_mm=track_width_mm,
            layer=tr.layer,
            net_code=net_p,
        ))
        n_tracks.append(Track(
            x1_mm=round(tr.x1_mm - nx * half_pitch, 4),
            y1_mm=round(tr.y1_mm - ny * half_pitch, 4),
            x2_mm=round(tr.x2_mm - nx * half_pitch, 4),
            y2_mm=round(tr.y2_mm - ny * half_pitch, 4),
            width_mm=track_width_mm,
            layer=tr.layer,
            net_code=net_n,
        ))

    if not p_tracks or not n_tracks:
        return False

    # Connect fan-in / fan-out from actual pads to coupled endpoints.
    for pad_s, pad_e, tr_list, ncode in [
        (p1_p, p2_p, p_tracks, net_p),
        (p1_n, p2_n, n_tracks, net_n),
    ]:
        first = tr_list[0]
        if math.hypot(first.x1_mm - pad_s.x_mm, first.y1_mm - pad_s.y_mm) > 1e-4:
            tr_list.insert(0, Track(
                x1_mm=pad_s.x_mm,
                y1_mm=pad_s.y_mm,
                x2_mm=first.x1_mm,
                y2_mm=first.y1_mm,
                width_mm=track_width_mm,
                layer=first.layer,
                net_code=ncode,
            ))
        last = tr_list[-1]
        if math.hypot(pad_e.x_mm - last.x2_mm, pad_e.y_mm - last.y2_mm) > 1e-4:
            tr_list.append(Track(
                x1_mm=last.x2_mm,
                y1_mm=last.y2_mm,
                x2_mm=pad_e.x_mm,
                y2_mm=pad_e.y_mm,
                width_mm=track_width_mm,
                layer=last.layer,
                net_code=ncode,
            ))

    # Coordinated layer transitions: paired vias offset perpendicular to the local direction.
    paired_vias: List[Via] = []
    for cvia in center_vias:
        nx, ny = fnx * orient, fny * orient
        paired_vias.append(Via(
            x_mm=round(cvia.x_mm + nx * half_pitch, 4),
            y_mm=round(cvia.y_mm + ny * half_pitch, 4),
            size_mm=cvia.size_mm,
            drill_mm=cvia.drill_mm,
            layers=list(cvia.layers),
            net_code=net_p,
        ))
        paired_vias.append(Via(
            x_mm=round(cvia.x_mm - nx * half_pitch, 4),
            y_mm=round(cvia.y_mm - ny * half_pitch, 4),
            size_mm=cvia.size_mm,
            drill_mm=cvia.drill_mm,
            layers=list(cvia.layers),
            net_code=net_n,
        ))

    board.tracks.extend(p_tracks)
    board.tracks.extend(n_tracks)
    board.vias.extend(paired_vias)
    return True


def route_differential_pair(
    board: PCBBoard,
    net_p: int,
    net_n: int,
    pair_spacing_mm: float,
    track_width_mm: float,
    clearance_mm: float,
    max_skew_mm: Optional[float] = None,
) -> Tuple[PCBBoard, float]:
    """Route ``net_p`` and ``net_n`` as a coupled differential pair on ``board``.

    Returns ``(updated_board, skew_mm)``.
    """
    work_board = copy.deepcopy(board)

    coupled_ok = _route_coupled_pair_on_grid(
        work_board,
        net_p,
        net_n,
        pair_spacing_mm=pair_spacing_mm,
        track_width_mm=track_width_mm,
        clearance_mm=clearance_mm,
    )

    if not coupled_ok:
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

    if max_skew_mm is not None:
        work_board, _ = optimize_length_matching(
            work_board, net_p, net_n, tolerance_mm=max_skew_mm
        )

    copper_ok, copper_errors = validate_board_copper(work_board, clearance_mm=clearance_mm)
    if not copper_ok:
        raise RuntimeError(
            "Differential-pair route failed full swept-geometry validation: "
            + "; ".join(copper_errors[:5])
        )

    skew_mm = round(
        abs(
            measure_net_track_length_mm(work_board, net_p)
            - measure_net_track_length_mm(work_board, net_n)
        ),
        4,
    )
    return work_board, skew_mm


def validate_differential_pair(
    board: PCBBoard,
    net_p: int,
    net_n: int,
    pair_spacing_mm: float,
    track_width_mm: float,
    max_skew_mm: float = 0.5,
    spacing_tolerance_mm: float = 0.25,
) -> Dict[str, Any]:
    """Validate coupled geometry, track width, layer transitions, and skew for a differential pair."""
    tracks_p = [tr for tr in board.tracks if tr.net_code == net_p]
    tracks_n = [tr for tr in board.tracks if tr.net_code == net_n]
    vias_p = [v for v in board.vias if v.net_code == net_p]
    vias_n = [v for v in board.vias if v.net_code == net_n]

    width_ok = all(
        abs(tr.width_mm - track_width_mm) <= 1e-3 for tr in tracks_p + tracks_n
    ) and bool(tracks_p) and bool(tracks_n)

    expected_pitch = track_width_mm + pair_spacing_mm
    coupled_segments = 0
    measured_spacings: List[float] = []

    for tp in tracks_p:
        lp = math.hypot(tp.x2_mm - tp.x1_mm, tp.y2_mm - tp.y1_mm)
        if lp < 0.2:
            continue
        upx, upy = (tp.x2_mm - tp.x1_mm) / lp, (tp.y2_mm - tp.y1_mm) / lp
        mpx, mpy = (tp.x1_mm + tp.x2_mm) / 2.0, (tp.y1_mm + tp.y2_mm) / 2.0
        for tn in tracks_n:
            if tn.layer != tp.layer:
                continue
            ln = math.hypot(tn.x2_mm - tn.x1_mm, tn.y2_mm - tn.y1_mm)
            if ln < 0.2:
                continue
            unx, uny = (tn.x2_mm - tn.x1_mm) / ln, (tn.y2_mm - tn.y1_mm) / ln
            if abs(upx * unx + upy * uny) < 0.95:
                continue
            mnx, mny = (tn.x1_mm + tn.x2_mm) / 2.0, (tn.y1_mm + tn.y2_mm) / 2.0
            center_dist = math.hypot(mpx - mnx, mpy - mny)
            edge_spacing = center_dist - track_width_mm
            if abs(center_dist - expected_pitch) <= spacing_tolerance_mm + 0.15:
                coupled_segments += 1
                measured_spacings.append(round(edge_spacing, 4))

    vias_coordinated = len(vias_p) == len(vias_n)
    if vias_p and vias_n and vias_coordinated:
        max_via_pair_dist = expected_pitch + spacing_tolerance_mm + 1.0
        for vp in vias_p:
            if not any(math.hypot(vp.x_mm - vn.x_mm, vp.y_mm - vn.y_mm) <= max_via_pair_dist for vn in vias_n):
                vias_coordinated = False
                break

    length_status = check_length_matching(board, net_p, net_n, tolerance_mm=max_skew_mm)
    spacing_ok = coupled_segments > 0 and all(
        abs(s - pair_spacing_mm) <= spacing_tolerance_mm for s in measured_spacings
    )

    return {
        "valid": bool(width_ok and spacing_ok and vias_coordinated and length_status["within_tolerance"]),
        "width_ok": width_ok,
        "spacing_ok": spacing_ok,
        "coupled_segments": coupled_segments,
        "measured_spacings_mm": measured_spacings,
        "vias_coordinated": vias_coordinated,
        "skew_mm": length_status["skew_mm"],
        "within_skew_tolerance": length_status["within_tolerance"],
    }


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


def measure_net_length_mm(
    board: PCBBoard,
    net_code: int,
    board_thickness_mm: Optional[float] = None,
) -> float:
    """Return total track length plus via barrel length (mm) for ``net_code``."""
    track_len = measure_net_track_length_mm(board, net_code)
    thickness = board_thickness_mm
    if thickness is None:
        thickness = getattr(board, "board_thickness_mm", None)
    if thickness is None or thickness <= 0:
        return track_len
    via_count = sum(1 for v in board.vias if v.net_code == net_code)
    return round(track_len + via_count * float(thickness), 4)


def _point_to_seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _meander_clearance_ok(
    board: PCBBoard,
    net_code: int,
    layer: str,
    width_mm: float,
    pts: List[Tuple[float, float]],
    clearance_mm: float,
) -> bool:
    """Check that proposed meander points maintain clearance from other-net copper and board edges."""
    min_req = width_mm / 2.0 + clearance_mm
    # Check against other-net tracks on the same layer
    for (ax, ay), (bx, by) in zip(pts[:-1], pts[1:]):
        mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
        for tr in board.tracks:
            if tr.net_code != net_code and tr.layer == layer:
                req = min_req + tr.width_mm / 2.0
                if (
                    _point_to_seg_dist(ax, ay, tr.x1_mm, tr.y1_mm, tr.x2_mm, tr.y2_mm) < req
                    or _point_to_seg_dist(bx, by, tr.x1_mm, tr.y1_mm, tr.x2_mm, tr.y2_mm) < req
                    or _point_to_seg_dist(mx, my, tr.x1_mm, tr.y1_mm, tr.x2_mm, tr.y2_mm) < req
                ):
                    return False
        for via in board.vias:
            if via.net_code != net_code:
                req = min_req + via.size_mm / 2.0
                if _point_to_seg_dist(via.x_mm, via.y_mm, ax, ay, bx, by) < req:
                    return False
        for fp in board.footprints:
            for pad in fp.pads:
                if pad.net_code != net_code:
                    req = min_req + max(pad.width_mm, pad.height_mm) / 2.0
                    if _point_to_seg_dist(pad.x_mm, pad.y_mm, ax, ay, bx, by) < req:
                        return False
    return True


def optimize_net_group_length_matching(
    board: PCBBoard,
    net_codes: List[int],
    target_length_mm: Optional[float] = None,
    tolerance_mm: float = 0.5,
    clearance_mm: float = 0.2,
    board_thickness_mm: Optional[float] = None,
    max_jogs_per_net: int = 12,
) -> Tuple[PCBBoard, Dict[str, Any]]:
    """Tune a group of nets to match ``target_length_mm`` (or longest net) within ``tolerance_mm``."""
    work_board = copy.deepcopy(board)
    if not net_codes:
        return work_board, {"within_tolerance": True, "lengths_mm": {}, "target_length_mm": 0.0, "max_skew_mm": 0.0}

    lengths = {nc: measure_net_length_mm(work_board, nc, board_thickness_mm) for nc in net_codes}
    target = float(target_length_mm) if target_length_mm is not None else max(lengths.values())

    for nc in net_codes:
        for _ in range(max_jogs_per_net):
            cur_len = measure_net_length_mm(work_board, nc, board_thickness_mm)
            deficit = target - cur_len
            if deficit <= tolerance_mm:
                break

            best_idx = -1
            best_len = 0.0
            for idx, tr in enumerate(work_board.tracks):
                if tr.net_code == nc:
                    seg_len = math.hypot(tr.x2_mm - tr.x1_mm, tr.y2_mm - tr.y1_mm)
                    if seg_len > best_len:
                        best_len = seg_len
                        best_idx = idx
            if best_idx == -1 or best_len <= 0.4:
                break

            tr = work_board.tracks[best_idx]
            ux = (tr.x2_mm - tr.x1_mm) / best_len
            uy = (tr.y2_mm - tr.y1_mm) / best_len
            nx, ny = -uy, ux

            margin = min(0.5, best_len * 0.15)
            usable = best_len - 2.0 * margin
            if usable <= 0.1:
                break

            w = min(1.0, usable * 0.5)
            h = min(deficit / 2.0, 2.0)
            mx = (tr.x1_mm + tr.x2_mm) / 2.0
            my = (tr.y1_mm + tr.y2_mm) / 2.0

            placed = False
            for sign in (1.0, -1.0):
                p0 = (tr.x1_mm, tr.y1_mm)
                p1 = (round(mx - ux * w / 2.0, 4), round(my - uy * w / 2.0, 4))
                p2 = (round(p1[0] + sign * nx * h, 4), round(p1[1] + sign * ny * h, 4))
                p3 = (round(p2[0] + ux * w, 4), round(p2[1] + uy * w, 4))
                p4 = (round(mx + ux * w / 2.0, 4), round(my + uy * w / 2.0, 4))
                p5 = (tr.x2_mm, tr.y2_mm)
                if _meander_clearance_ok(work_board, nc, tr.layer, tr.width_mm, [p1, p2, p3, p4], clearance_mm):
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
                    placed = True
                    break
            if not placed:
                break

    final_lengths = {nc: measure_net_length_mm(work_board, nc, board_thickness_mm) for nc in net_codes}
    max_skew = round(max(abs(target - v) for v in final_lengths.values()), 4) if final_lengths else 0.0
    within_tol = all(abs(target - v) <= tolerance_mm for v in final_lengths.values())
    return work_board, {
        "target_length_mm": round(target, 4),
        "lengths_mm": final_lengths,
        "max_skew_mm": max_skew,
        "within_tolerance": within_tol,
    }
