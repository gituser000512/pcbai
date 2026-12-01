"""Deterministic PCB autorouting orchestrator."""
from __future__ import annotations

import copy
import re
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    from app.pcb.connectivity import _expand_layers, analyze_board_connectivity, refresh_net_connectivity
    from app.pcb.parser import PCBBoard, Pad, TrackSegment, Via
except ImportError:
    from backend.app.pcb.connectivity import _expand_layers, analyze_board_connectivity, refresh_net_connectivity
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment, Via

from .geometry import path_to_tracks_and_vias
from .cleanup import merge_collinear_tracks, remove_redundant_vias
from .grid import RoutingGrid
from .kicad_writer import append_routes_to_kicad_pcb
from .models import RouteAttempt, RouteConfig, RouteResult
from .pad_escape import generate_escape_candidates
from .pathfinder import find_path
from .validator import validate_route


def _extract_blocking_net(err: str) -> Optional[int]:
    """Extract blocking net_code from a validator error message if present."""
    m = re.search(r"against (?:track|via) on net (\d+)", err or "")
    return int(m.group(1)) if m else None


def _find_pad(board: PCBBoard, ref: str, pad_id: str) -> Optional[Pad]:
    for fp in board.footprints:
        if fp.reference == ref:
            for p in fp.pads:
                if p.pad_id == pad_id:
                    return p
    return None


def _resolve_net_rules(cfg: RouteConfig, net_name: str) -> Tuple[float, float, float, float]:
    """Resolve (trace_width_mm, clearance_mm, via_size_mm, via_drill_mm) for a net."""
    tw = cfg.trace_width_mm
    cl = cfg.clearance_mm
    vs = cfg.via_size_mm
    vd = cfg.via_drill_mm
    if cfg.rule_manager is not None and net_name:
        nc = cfg.rule_manager.resolve_net_constraints(net_name)
        if getattr(nc, "min_track_width_mm", None):
            tw = max(tw, float(nc.min_track_width_mm))
        if getattr(nc, "min_clearance_mm", None):
            cl = max(cl, float(nc.min_clearance_mm))
        if getattr(nc, "min_via_diameter_mm", None):
            vs = max(vs, float(nc.min_via_diameter_mm))
        if getattr(nc, "min_via_drill_mm", None):
            vd = max(vd, float(nc.min_via_drill_mm))
    return tw, cl, vs, vd


def route_board(
    board: PCBBoard,
    config: Optional[RouteConfig] = None,
    original_text: Optional[str] = None,
) -> RouteResult:
    """Route incomplete nets on a PCBBoard deterministically."""
    cfg = config or RouteConfig()
    t0 = time.perf_counter()
    deadline = t0 + cfg.max_time_seconds
    grid_rebuild_count = 0
    ripup_transaction_count = 0

    work_board = copy.deepcopy(board)
    conn_before = analyze_board_connectivity(work_board)
    copper_layers = work_board.copper_layers or ["F.Cu", "B.Cu"]

    effective_layers = cfg.allowed_layers if cfg.allowed_layers is not None else (copper_layers or ["F.Cu", "B.Cu"])
    grid_clearance = cfg.clearance_mm
    grid_trace_width = cfg.trace_width_mm
    if cfg.rule_manager is not None:
        for n_info in conn_before.get("nets", []):
            nc = cfg.rule_manager.resolve_net_constraints(n_info.get("net_name", ""))
            grid_trace_width = max(grid_trace_width, float(getattr(nc, "min_track_width_mm", 0.0) or 0.0))
            grid_clearance = max(grid_clearance, float(getattr(nc, "min_clearance_mm", 0.0) or 0.0))
    grid = RoutingGrid.from_board(
        work_board,
        res_mm=cfg.grid_res_mm,
        clearance_mm=grid_clearance,
        trace_width_mm=grid_trace_width,
        edge_clearance_mm=cfg.edge_clearance_mm,
        allowed_layers=effective_layers,
    )
    grid_rebuild_count += 1

    attempts: List[RouteAttempt] = []
    generated_tracks: List[TrackSegment] = []
    generated_vias: List[Via] = []
    warnings: List[str] = []
    validation_errors: List[str] = []

    routes_attempted = 0
    routes_succeeded = 0
    routes_failed = 0
    work_used = 0
    ripups_used = 0
    termination_reason = "completed"
    net_order_log: List[Dict[str, Any]] = []
    seen_nets_in_log: set[int] = set()
    committed_nets: set[int] = set()

    current_conn = copy.deepcopy(conn_before)
    failed_pairs: set[Tuple[int, str, str, str, str]] = set()
    protected_nets: set[str] = set(cfg.protected_net_names or [])
    history_cost: Dict[Tuple[int, int, int], float] = {}
    layer_dir_bias: Optional[Dict[int, str]] = (
        {grid.layer_to_idx[l]: d for l, d in cfg.layer_bias.items() if l in grid.layer_to_idx}
        if cfg.layer_bias
        else None
    )
    priority_net_ids: set[int] = set()
    pass_idx = 1
    attempt_map: Dict[Tuple[int, str, str, str, str], RouteAttempt] = {}
    best_score: Tuple[int, int, int] = (
        int(conn_before.get("fully_connected_nets", 0)),
        -int(conn_before.get("incomplete_nets", 0)),
        0,
    )
    best_tracks: List[TrackSegment] = list(work_board.tracks)
    best_vias: List[Via] = list(work_board.vias)
    best_gen_tracks: List[TrackSegment] = []
    best_gen_vias: List[Via] = []

    if cfg.rule_manager is not None:
        unsupported = cfg.rule_manager.get_unsupported_mandatory_rules()
        if unsupported:
            return RouteResult(
                routes_attempted=0,
                routes_succeeded=0,
                routes_failed=0,
                tracks_generated=0,
                vias_generated=0,
                nets_completed=0,
                nets_still_incomplete=int(conn_before.get("incomplete_nets", 0)),
                connectivity_before=conn_before,
                connectivity_after=conn_before,
                attempts=[],
                duration_seconds=round(time.perf_counter() - t0, 3),
                termination_reason="unsupported_mandatory_constraint",
                warnings=["Routing rejected due to unsupported mandatory constraints"],
                validation_errors=[
                    f"Unsupported mandatory constraint: {r.rule_id} ({r.category})" for r in unsupported
                ],
            )
        for n_info in current_conn.get("nets", []):
            n_name = n_info.get("net_name", "")
            if n_name and cfg.rule_manager.resolve_net_constraints(n_name).is_protected:
                protected_nets.add(n_name)

    while True:
        if routes_attempted >= cfg.max_routes:
            termination_reason = "max_routes_reached"
            break
        if work_used >= cfg.max_work_budget:
            termination_reason = "work_budget_exhausted"
            warnings.append("Deterministic work budget exhausted")
            break
        if time.perf_counter() - t0 > cfg.max_time_seconds:
            termination_reason = "safety_timeout"
            warnings.append("Safety timeout reached")
            break

        candidates = current_conn.get("missing_connection_candidates", [])
        if protected_nets:
            candidates = [c for c in candidates if c.get("net_name") not in protected_nets]
        if cfg.selected_net_ids is not None:
            allowed = set(cfg.selected_net_ids)
            candidates = [c for c in candidates if c["net_id"] in allowed]

        # Deterministic net ordering: PathFinder priority nets first, fewest unconnected components, then shortest distance
        comp_map = {n["net_id"]: n.get("connected_components", 2) for n in current_conn.get("nets", [])}
        candidates = sorted(
            candidates,
            key=lambda c: (
                0 if c["net_id"] in priority_net_ids else 1,
                comp_map.get(c["net_id"], 999),
                c.get("distance_mm", 0.0),
                c["net_id"],
                c["from_ref"],
                c["from_pad"],
                c["to_ref"],
                c["to_pad"],
            ),
        )

        # Pick first candidate not yet failed
        cand = None
        for c in candidates:
            key = (c["net_id"], c["from_ref"], c["from_pad"], c["to_ref"], c["to_pad"])
            if key not in failed_pairs:
                cand = c
                break
        if cand is None:
            # Multi-pass PathFinder negotiated congestion rip-up & re-order
            can_negotiate = (
                bool(failed_pairs)
                and pass_idx < max(1, cfg.pathfinder_max_passes)
                and cfg.enable_ripup
                and not cfg.dry_run
                and bool(committed_nets)
                and ripups_used < cfg.max_ripups
                and work_used < cfg.max_work_budget
                and time.perf_counter() < deadline
            )
            if can_negotiate:
                pass_idx += 1
                failed_net_ids = {fk[0] for fk in failed_pairs}
                # Rank committed nets closest to failed connections for negotiated rip-up
                corridor_pts: List[Tuple[float, float]] = []
                for fk in failed_pairs:
                    fp1 = _find_pad(work_board, fk[1], fk[2])
                    fp2 = _find_pad(work_board, fk[3], fk[4])
                    if fp1 and fp2:
                        corridor_pts.append(((fp1.x_mm + fp2.x_mm) / 2.0, (fp1.y_mm + fp2.y_mm) / 2.0))
                obstructing_scores: Dict[int, float] = {}
                for tr in generated_tracks:
                    if tr.net_code in committed_nets and tr.net_code not in failed_net_ids:
                        for mx, my in corridor_pts:
                            d = min(
                                (tr.x1_mm - mx) ** 2 + (tr.y1_mm - my) ** 2,
                                (tr.x2_mm - mx) ** 2 + (tr.y2_mm - my) ** 2,
                            )
                            prev_d = obstructing_scores.get(tr.net_code, float("inf"))
                            if d < prev_d:
                                obstructing_scores[tr.net_code] = d
                victims = sorted(obstructing_scores.keys(), key=lambda nc: obstructing_scores[nc])[:2]
                if victims:
                    for v_net in victims:
                        if ripups_used >= cfg.max_ripups:
                            break
                        ripups_used += 1
                        committed_nets.discard(v_net)
                        for tr in generated_tracks:
                            if tr.net_code == v_net and tr.layer in grid.layer_to_idx:
                                li = grid.layer_to_idx[tr.layer]
                                steps = max(1, int(round(max(abs(tr.x2_mm - tr.x1_mm), abs(tr.y2_mm - tr.y1_mm)) / max(grid.res, 0.05))))
                                for s_idx in range(steps + 1):
                                    t_frac = s_idx / steps
                                    gx, gy = grid.to_grid(
                                        tr.x1_mm + t_frac * (tr.x2_mm - tr.x1_mm),
                                        tr.y1_mm + t_frac * (tr.y2_mm - tr.y1_mm),
                                    )
                                    pt = (li, gx, gy)
                                    history_cost[pt] = history_cost.get(pt, 0.0) + 4.0 * pass_idx
                        v_tr_ids = {id(t) for t in generated_tracks if t.net_code == v_net}
                        v_via_ids = {id(v) for v in generated_vias if v.net_code == v_net}
                        work_board.tracks = [t for t in work_board.tracks if id(t) not in v_tr_ids]
                        work_board.vias = [v for v in work_board.vias if id(v) not in v_via_ids]
                        generated_tracks = [t for t in generated_tracks if id(t) not in v_tr_ids]
                        generated_vias = [v for v in generated_vias if id(v) not in v_via_ids]

                    priority_net_ids |= failed_net_ids
                    failed_pairs.clear()
                    grid = RoutingGrid.from_board(
                        work_board,
                        res_mm=cfg.grid_res_mm,
                        clearance_mm=cfg.clearance_mm,
                        trace_width_mm=cfg.trace_width_mm,
                        edge_clearance_mm=cfg.edge_clearance_mm,
                        allowed_layers=effective_layers,
                    )
                    current_conn = analyze_board_connectivity(work_board)
                    continue

            termination_reason = (
                "completed" if (any(a.success for a in attempt_map.values()) or not candidates) else "no_route_found"
            )
            break

        if cand["net_id"] not in seen_nets_in_log:
            seen_nets_in_log.add(cand["net_id"])
            net_order_log.append({
                "net_id": cand["net_id"],
                "net_name": cand["net_name"],
                "components": comp_map.get(cand["net_id"], 0),
                "distance_mm": cand.get("distance_mm", 0.0),
                "reason": "fewest_components_then_shortest_distance",
            })

        routes_attempted += 1
        net_id = cand["net_id"]
        net_name = cand["net_name"]
        p1 = _find_pad(work_board, cand["from_ref"], cand["from_pad"])
        p2 = _find_pad(work_board, cand["to_ref"], cand["to_pad"])
        key = (net_id, cand["from_ref"], cand["from_pad"], cand["to_ref"], cand["to_pad"])
        new_tracks = []
        new_vias = []
        ok = False
        err = ""

        if p1 is None or p2 is None:
            failed_pairs.add(key)
            attempt_map[key] = RouteAttempt(
                net_id=net_id,
                net_name=net_name,
                from_ref=cand["from_ref"],
                from_pad=cand["from_pad"],
                to_ref=cand["to_ref"],
                to_pad=cand["to_pad"],
                success=False,
                reason="Pad not found on board",
            )
            continue

        l1 = sorted(_expand_layers(p1.layers, copper_layers) & set(grid.layers))
        l2 = sorted(_expand_layers(p2.layers, copper_layers) & set(grid.layers))
        net_tw, net_cl, net_vs, net_vd = _resolve_net_rules(cfg, net_name)

        path_stats: Dict[str, int] = {}
        remaining_budget = max(1, cfg.max_work_budget - work_used)
        path = find_path(
            grid,
            p1.x_mm,
            p1.y_mm,
            l1,
            p2.x_mm,
            p2.y_mm,
            l2,
            net_code=net_id,
            via_cost=cfg.via_cost,
            turn_cost=cfg.turn_cost,
            max_expansions=min(100000, remaining_budget),
            stats=path_stats,
            deadline=deadline,
            history_cost=history_cost,
<<<<<<< HEAD
            via_size_mm=net_vs,
            via_drill_mm=net_vd,
=======
            layer_dir_bias=layer_dir_bias,
            non_preferred_dir_penalty=cfg.non_preferred_dir_penalty,
>>>>>>> 5955671 (version 1.2)
        )
        work_used += path_stats.get("expansions", 0)

        if not path and cfg.enable_ripup and ripups_used < cfg.max_ripups and committed_nets and not cfg.dry_run and work_used < cfg.max_work_budget:
            mx = (p1.x_mm + p2.x_mm) / 2.0
            my = (p1.y_mm + p2.y_mm) / 2.0
            net_min_dist: Dict[int, float] = {}
            for tr in generated_tracks:
                if tr.net_code in committed_nets and tr.net_code != net_id:
                    d = min(
                        (tr.x1_mm - mx) ** 2 + (tr.y1_mm - my) ** 2,
                        (tr.x2_mm - mx) ** 2 + (tr.y2_mm - my) ** 2,
                        (tr.x1_mm - p1.x_mm) ** 2 + (tr.y1_mm - p1.y_mm) ** 2,
                        (tr.x2_mm - p1.x_mm) ** 2 + (tr.y2_mm - p1.y_mm) ** 2,
                        (tr.x1_mm - p2.x_mm) ** 2 + (tr.y1_mm - p2.y_mm) ** 2,
                        (tr.x2_mm - p2.x_mm) ** 2 + (tr.y2_mm - p2.y_mm) ** 2,
                    )
                    prev = net_min_dist.get(tr.net_code)
                    if prev is None or d < prev:
                        net_min_dist[tr.net_code] = d
            rip_candidates = [nc for nc, _ in sorted(net_min_dist.items(), key=lambda kv: kv[1])]
            max_tries = min(3, cfg.max_ripups - ripups_used, len(rip_candidates))
            for best_rip_net in rip_candidates[:max_tries]:
                if work_used >= cfg.max_work_budget or time.perf_counter() >= deadline:
                    break
                ripups_used += 1
                ripup_transaction_count += 1
                grid_snapshot = grid.occupancy_snapshot()
                snap_wb_tr = list(work_board.tracks)
                snap_wb_via = list(work_board.vias)
                snap_gen_tr = list(generated_tracks)
                snap_gen_via = list(generated_vias)

                ripped_tr_ids = {id(t) for t in generated_tracks if t.net_code == best_rip_net}
                ripped_via_ids = {id(v) for v in generated_vias if v.net_code == best_rip_net}
                work_board.tracks = [t for t in work_board.tracks if id(t) not in ripped_tr_ids]
                work_board.vias = [v for v in work_board.vias if id(v) not in ripped_via_ids]
                generated_tracks = [t for t in generated_tracks if id(t) not in ripped_tr_ids]
                generated_vias = [v for v in generated_vias if id(v) not in ripped_via_ids]

                grid = RoutingGrid.from_board(
                    work_board,
                    res_mm=cfg.grid_res_mm,
                    clearance_mm=grid_clearance,
                    trace_width_mm=grid_trace_width,
                    edge_clearance_mm=cfg.edge_clearance_mm,
                    allowed_layers=effective_layers,
                )
                grid_rebuild_count += 1
                rip_stats: Dict[str, int] = {}
                rem = max(1, cfg.max_work_budget - work_used)
                path = find_path(
                    grid, p1.x_mm, p1.y_mm, l1, p2.x_mm, p2.y_mm, l2,
                    net_code=net_id, via_cost=cfg.via_cost, turn_cost=cfg.turn_cost,
                    max_expansions=min(80000, rem), stats=rip_stats, deadline=deadline,
                    history_cost=history_cost,
                    layer_dir_bias=layer_dir_bias,
                    non_preferred_dir_penalty=cfg.non_preferred_dir_penalty,
                )
                work_used += rip_stats.get("expansions", 0)
                if not path:
                    work_board.tracks = snap_wb_tr
                    work_board.vias = snap_wb_via
                    generated_tracks = snap_gen_tr
                    generated_vias = snap_gen_via
                    grid.restore_occupancy(grid_snapshot)
                else:
                    committed_nets.discard(best_rip_net)
                    current_conn = refresh_net_connectivity(work_board, current_conn, best_rip_net)
                    break

        def _try_escape_routing(
            tw: float, cl: float, vs: float, vd: float
        ) -> Tuple[bool, List[TrackSegment], List[Via], Optional[List[Tuple[int, int, int]]]]:
            nonlocal work_used
            esc1 = generate_escape_candidates(
                work_board, grid, p1, net_id,
                trace_width_mm=tw, clearance_mm=cl, edge_clearance_mm=cfg.edge_clearance_mm, max_candidates=6,
            )
<<<<<<< HEAD
            continue

        new_tracks, new_vias = path_to_tracks_and_vias(
            grid,
            path,
            (p1.x_mm, p1.y_mm),
            (p2.x_mm, p2.y_mm),
            net_code=net_id,
            trace_width_mm=net_tw,
            via_size_mm=net_vs,
            via_drill_mm=net_vd,
        )

        ok, err = validate_route(work_board, new_tracks, new_vias, net_id, clearance_mm=net_cl, edge_clearance_mm=cfg.edge_clearance_mm)
        if not ok and time.perf_counter() < deadline and work_used < cfg.max_work_budget:
            # Penalize offending path cells and retry find_path once before escape/rip-up
            for pt in path:
                history_cost[pt] = history_cost.get(pt, 0.0) + 5.0
            retry_stats: Dict[str, int] = {}
            rem_b = max(1, cfg.max_work_budget - work_used)
            retry_path = find_path(
                grid, p1.x_mm, p1.y_mm, l1, p2.x_mm, p2.y_mm, l2,
                net_code=net_id, via_cost=cfg.via_cost, turn_cost=cfg.turn_cost,
                max_expansions=min(30000, rem_b), stats=retry_stats, deadline=deadline,
                history_cost=history_cost, via_size_mm=net_vs, via_drill_mm=net_vd,
            )
            work_used += retry_stats.get("expansions", 0)
            if retry_path and retry_path != path:
                r_tr, r_via = path_to_tracks_and_vias(
                    grid, retry_path, (p1.x_mm, p1.y_mm), (p2.x_mm, p2.y_mm),
                    net_code=net_id, trace_width_mm=net_tw, via_size_mm=net_vs, via_drill_mm=net_vd,
                )
                ok_r, err_r = validate_route(work_board, r_tr, r_via, net_id, clearance_mm=net_cl, edge_clearance_mm=cfg.edge_clearance_mm)
                if ok_r:
                    new_tracks, new_vias, ok, err = r_tr, r_via, True, ""
                else:
                    path, err = retry_path, err_r
        if not ok and time.perf_counter() < deadline and work_used < cfg.max_work_budget:
            esc1 = generate_escape_candidates(work_board, grid, p1, net_id, trace_width_mm=net_tw, clearance_mm=net_cl, edge_clearance_mm=cfg.edge_clearance_mm, max_candidates=4)
            esc2 = generate_escape_candidates(work_board, grid, p2, net_id, trace_width_mm=net_tw, clearance_mm=net_cl, edge_clearance_mm=cfg.edge_clearance_mm, max_candidates=4)
            for e1 in esc1[:2]:
=======
            esc2 = generate_escape_candidates(
                work_board, grid, p2, net_id,
                trace_width_mm=tw, clearance_mm=cl, edge_clearance_mm=cfg.edge_clearance_mm, max_candidates=6,
            )
            for e1 in esc1[:4]:
>>>>>>> 5955671 (version 1.2)
                if time.perf_counter() >= deadline or work_used >= cfg.max_work_budget:
                    break
                for e2 in esc2[:4]:
                    if time.perf_counter() >= deadline or work_used >= cfg.max_work_budget:
                        break
                    esc_stats: Dict[str, int] = {}
                    rem_b = max(1, cfg.max_work_budget - work_used)
                    esc_path = find_path(
                        grid, e1.wx, e1.wy, [e1.layer], e2.wx, e2.wy, [e2.layer],
                        net_code=net_id, via_cost=cfg.via_cost, turn_cost=cfg.turn_cost,
                        max_expansions=min(15000, rem_b), stats=esc_stats, deadline=deadline,
                        history_cost=history_cost,
                        layer_dir_bias=layer_dir_bias,
                        non_preferred_dir_penalty=cfg.non_preferred_dir_penalty,
                    )
                    work_used += esc_stats.get("expansions", 0)
                    if not esc_path:
                        continue
                    mid_tr, mid_via = path_to_tracks_and_vias(
                        grid, esc_path, (e1.wx, e1.wy), (e2.wx, e2.wy),
                        net_code=net_id, trace_width_mm=tw, via_size_mm=vs, via_drill_mm=vd,
                    )
                    cand_tr = list(e1.tracks) + mid_tr + list(e2.tracks)
                    ok_esc, _ = validate_route(
                        work_board, cand_tr, mid_via, net_id,
                        clearance_mm=cl, edge_clearance_mm=cfg.edge_clearance_mm,
                    )
                    if ok_esc:
                        return True, cand_tr, mid_via, esc_path
            return False, [], [], None

        if not path and time.perf_counter() < deadline and work_used < cfg.max_work_budget:
            net_tw_esc, net_cl_esc, net_vs_esc, net_vd_esc = _resolve_net_rules(cfg, net_name)
            ok_e, cand_tr, mid_via, esc_path = _try_escape_routing(net_tw_esc, net_cl_esc, net_vs_esc, net_vd_esc)
            if not ok_e and cfg.adaptive_width_fallback and net_tw_esc > 0.16 and time.perf_counter() < deadline:
                eff_tw = max(0.15, round(net_tw_esc * 0.8, 3))
                ok_e, cand_tr, mid_via, esc_path = _try_escape_routing(eff_tw, net_cl_esc, net_vs_esc, net_vd_esc)
            if ok_e and esc_path is not None:
                new_tracks, new_vias, ok, err = cand_tr, mid_via, True, ""
                path = esc_path

        if not path:
            failed_pairs.add(key)
            attempt_map[key] = RouteAttempt(
                net_id=net_id,
                net_name=net_name,
                from_ref=cand["from_ref"],
                from_pad=cand["from_pad"],
                to_ref=cand["to_ref"],
                to_pad=cand["to_pad"],
                success=False,
                reason="No geometric path found",
            )
            continue

        net_tw, net_cl, net_vs, net_vd = _resolve_net_rules(cfg, net_name)
        if not ok:
            new_tracks, new_vias = path_to_tracks_and_vias(
                grid,
                path,
                (p1.x_mm, p1.y_mm),
                (p2.x_mm, p2.y_mm),
                net_code=net_id,
                trace_width_mm=net_tw,
                via_size_mm=net_vs,
                via_drill_mm=net_vd,
            )
            ok, err = validate_route(work_board, new_tracks, new_vias, net_id, clearance_mm=net_cl, edge_clearance_mm=cfg.edge_clearance_mm)
        if not ok and time.perf_counter() < deadline and work_used < cfg.max_work_budget:
            ok_e, cand_tr, mid_via, _ = _try_escape_routing(net_tw, net_cl, net_vs, net_vd)
            if not ok_e and cfg.adaptive_width_fallback and net_tw > 0.16 and time.perf_counter() < deadline:
                eff_tw = max(0.15, round(net_tw * 0.8, 3))
                ok_e, cand_tr, mid_via, _ = _try_escape_routing(eff_tw, net_cl, net_vs, net_vd)
            if ok_e:
                new_tracks, new_vias, ok, err = cand_tr, mid_via, True, ""
        if not ok:
            for pt in path:
                history_cost[pt] = history_cost.get(pt, 0.0) + 2.0
            failed_pairs.add(key)
            validation_errors.append(f"Net {net_name}: {err}")
            attempt_map[key] = RouteAttempt(
                net_id=net_id,
                net_name=net_name,
                from_ref=cand["from_ref"],
                from_pad=cand["from_pad"],
                to_ref=cand["to_ref"],
                to_pad=cand["to_pad"],
                success=False,
                reason=f"Clearance constraint blocked: {err}",
            )
            continue

        # Accept route into working board & grid
        if not new_tracks and not new_vias:
            failed_pairs.add(key)
        if not cfg.dry_run:
            committed_nets.add(net_id)
            work_board.tracks.extend(new_tracks)
            work_board.vias.extend(new_vias)
            generated_tracks.extend(new_tracks)
            generated_vias.extend(new_vias)

            inflate = net_cl + net_tw / 2.0
            for tr in new_tracks:
                if tr.layer in grid.layer_to_idx:
                    grid.mark_segment(
                        grid.layer_to_idx[tr.layer],
                        tr.x1_mm,
                        tr.y1_mm,
                        tr.x2_mm,
                        tr.y2_mm,
                        tr.width_mm / 2.0 + inflate,
                        net_id,
                    )
            for via in new_vias:
                grid.mark_hole(via.x_mm, via.y_mm, via.drill_mm)
                is_through = "*.Cu" in via.layers or len(via.layers) == 2
                for lyr in grid.layers:
                    if is_through or lyr in via.layers:
                        grid.mark_circle(
                            grid.layer_to_idx[lyr],
                            via.x_mm,
                            via.y_mm,
                            via.size_mm / 2.0 + inflate,
                            net_id,
                        )
            current_conn = refresh_net_connectivity(work_board, current_conn, net_id)
            cur_score = (
                int(current_conn.get("fully_connected_nets", 0)),
                -int(current_conn.get("incomplete_nets", 0)),
                -len(generated_vias),
            )
            if cur_score > best_score:
                best_score = cur_score
                best_tracks = list(work_board.tracks)
                best_vias = list(work_board.vias)
                best_gen_tracks = list(generated_tracks)
                best_gen_vias = list(generated_vias)
        else:
            failed_pairs.add(key)

        attempt_map[key] = RouteAttempt(
            net_id=net_id,
            net_name=net_name,
            from_ref=cand["from_ref"],
            from_pad=cand["from_pad"],
            to_ref=cand["to_ref"],
            to_pad=cand["to_pad"],
            success=True,
            tracks_added=len(new_tracks),
            vias_added=len(new_vias),
        )

    final_attempts = list(attempt_map.values())
    routes_succeeded = sum(1 for a in final_attempts if a.success)
    routes_failed = sum(1 for a in final_attempts if not a.success)

    # Restore best valid board state if a rip-up left the board worse
    if not cfg.dry_run and best_gen_tracks is not None:
        final_conn = analyze_board_connectivity(work_board)
        final_score = (
            int(final_conn.get("fully_connected_nets", 0)),
            -int(final_conn.get("incomplete_nets", 0)),
            -len(generated_vias),
        )
        if best_score > final_score:
            work_board.tracks = best_tracks
            work_board.vias = best_vias
            generated_tracks = best_gen_tracks
            generated_vias = best_gen_vias

    # Post-route geometry cleanup with safety validation & rollback
    if not cfg.dry_run and (generated_tracks or generated_vias):
        cleaned_vias = remove_redundant_vias(generated_vias, generated_tracks, work_board)
        cleaned_tracks = merge_collinear_tracks(generated_tracks, work_board, cleaned_vias)
        if len(cleaned_tracks) != len(generated_tracks) or len(cleaned_vias) != len(generated_vias):
            pre_cleanup_incomplete = int(analyze_board_connectivity(work_board).get("incomplete_nets", 0))
            base_board = copy.deepcopy(board)
            cleanup_ok = True
            for nc in sorted({t.net_code for t in cleaned_tracks} | {v.net_code for v in cleaned_vias}):
                nt = [t for t in cleaned_tracks if t.net_code == nc]
                nv = [v for v in cleaned_vias if v.net_code == nc]
                ok, _ = validate_route(base_board, nt, nv, nc, clearance_mm=cfg.clearance_mm, edge_clearance_mm=cfg.edge_clearance_mm)
                if not ok:
                    cleanup_ok = False
                    break
                base_board.tracks.extend(nt)
                base_board.vias.extend(nv)
            if cleanup_ok:
                post_cleanup_incomplete = int(analyze_board_connectivity(base_board).get("incomplete_nets", 0))
                if post_cleanup_incomplete > pre_cleanup_incomplete:
                    cleanup_ok = False
            if cleanup_ok:
                generated_tracks = cleaned_tracks
                generated_vias = cleaned_vias
                work_board = base_board

    conn_after = analyze_board_connectivity(work_board)
    output_pcb: Optional[str] = None
    if original_text is not None and not cfg.dry_run and (generated_tracks or generated_vias):
        output_pcb = append_routes_to_kicad_pcb(original_text, generated_tracks, generated_vias)
        try:
            from app.pcb.parser import PCBParser
        except ImportError:
            from backend.app.pcb.parser import PCBParser
        reparsed = PCBParser.from_string(output_pcb)
        reparsed_conn = analyze_board_connectivity(reparsed)
        if reparsed_conn.get("incomplete_nets", 0) > conn_after.get("incomplete_nets", 0):
            warnings.append(
                f"Post-export connectivity check: reparsed incomplete_nets={reparsed_conn.get('incomplete_nets')} "
                f"> in-memory incomplete_nets={conn_after.get('incomplete_nets')}"
            )

    return RouteResult(
        routes_attempted=routes_attempted,
        routes_succeeded=routes_succeeded,
        routes_failed=routes_failed,
        tracks_generated=len(generated_tracks),
        vias_generated=len(generated_vias),
        nets_completed=conn_after["fully_connected_nets"],
        nets_still_incomplete=conn_after["incomplete_nets"],
        connectivity_before=conn_before,
        connectivity_after=conn_after,
        attempts=final_attempts,
        validation_errors=validation_errors,
        warnings=warnings,
        duration_seconds=round(time.perf_counter() - t0, 3),
        work_used=work_used,
        termination_reason=termination_reason,
        strategy_name=cfg.strategy_name,
        net_order_log=net_order_log,
        output_kicad_pcb=output_pcb,
        grid_rebuild_count=grid_rebuild_count,
        ripup_transaction_count=ripup_transaction_count,
    )
