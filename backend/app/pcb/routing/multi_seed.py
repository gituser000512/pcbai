"""Parallel Multi-Seed Revision Optimizer for deterministic PCB routing.

Runs complementary routing strategies concurrently (balanced, horizontal_biased,
vertical_biased, via_minimized, adaptive_width) in isolated temp directories,
validates every candidate against baseline & DRC metrics, and selects the safest
optimal winning revision (or returns NO_SAFE_REVISION_AVAILABLE if all fail).
"""
from __future__ import annotations

import copy
import hashlib
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from app.pcb.drc import DRCEngine, DRCReport
    from app.pcb.parser import PCBBoard, PCBParser
except ImportError:
    from backend.app.pcb.drc import DRCEngine, DRCReport
    from backend.app.pcb.parser import PCBBoard, PCBParser

from .models import RouteConfig, RouteResult
from .router import route_board

STRATEGY_SEEDS: Dict[str, int] = {
    "balanced": 101,
    "horizontal_biased": 202,
    "vertical_biased": 303,
    "via_minimized": 404,
    "adaptive_width": 505,
}


@dataclass
class MultiSeedCandidate:
    strategy_name: str
    description: str
    result: RouteResult
    drc_report: DRCReport
    wire_length_mm: float
    via_count: int
    completion_percentage: float
    unconnected_count: int
    drc_violation_count: int
    score: Tuple[Any, ...]
    seed: int = 0
    config_snapshot: Dict[str, Any] = field(default_factory=dict)
    layer_transition_count: int = 0
    execution_time_seconds: float = 0.0
    is_safe: bool = True
    safety_reasons: List[str] = field(default_factory=list)
    new_shorts_count: int = 0
    new_violations_count: int = 0
    selection_reason: str = ""
    skip_reason: Optional[str] = None
    is_winner: bool = False


@dataclass
class MultiSeedOptimizationResult:
    winner: Optional[MultiSeedCandidate]
    candidates: List[MultiSeedCandidate] = field(default_factory=list)
    total_duration_seconds: float = 0.0
    strategies_run: int = 0
    strategies_skipped: List[Dict[str, str]] = field(default_factory=list)
    status: str = "OK"
    no_safe_revision_reason: Optional[str] = None


def _alternating_hv_bias(layers: List[str], first_dir: str) -> Dict[str, str]:
    """Build alternating directional layer biases across any number of copper layers."""
    second_dir = "vertical" if first_dir == "horizontal" else "horizontal"
    return {
        lyr: (first_dir if idx % 2 == 0 else second_dir)
        for idx, lyr in enumerate(layers)
    }


def _evaluate_strategy_applicability(
    strat_name: str, layers: List[str], base_cfg: RouteConfig
) -> Optional[str]:
    """Return a skip reason if a strategy is inapplicable to this board, else None."""
    if strat_name == "via_minimized" and len(layers) < 2:
        return f"Skipped: single copper layer board ({layers[0] if layers else 'none'}) has no layer transitions to minimize."
    if strat_name == "vertical_biased" and len(layers) < 2 and base_cfg.layer_bias:
        return "Skipped: explicit layer_bias already set on single copper layer."
    return None


def build_multi_seed_configs(
    base_cfg: RouteConfig,
    board: Optional[PCBBoard] = None,
) -> Tuple[List[Tuple[str, str, RouteConfig, int]], List[Dict[str, str]]]:
    """Build up to 5 complementary deterministic routing configurations dynamically."""
    board_layers = list(board.copper_layers) if (board and board.copper_layers) else []
    layers = list(base_cfg.allowed_layers or board_layers or ["F.Cu", "B.Cu"])

    horiz_bias = _alternating_hv_bias(layers, "horizontal") if layers else {}
    vert_bias = _alternating_hv_bias(layers, "vertical") if layers else {}

    def _clone(**overrides: object) -> RouteConfig:
        d = {
            "grid_res_mm": base_cfg.grid_res_mm,
            "trace_width_mm": base_cfg.trace_width_mm,
            "via_size_mm": base_cfg.via_size_mm,
            "via_drill_mm": base_cfg.via_drill_mm,
            "clearance_mm": base_cfg.clearance_mm,
            "edge_clearance_mm": base_cfg.edge_clearance_mm,
            "via_cost": base_cfg.via_cost,
            "turn_cost": base_cfg.turn_cost,
            "allowed_layers": list(layers),
            "selected_net_ids": list(base_cfg.selected_net_ids) if base_cfg.selected_net_ids else None,
            "max_time_seconds": base_cfg.max_time_seconds,
            "max_work_budget": base_cfg.max_work_budget,
            "max_routes": base_cfg.max_routes,
            "enable_ripup": base_cfg.enable_ripup,
            "max_ripups": base_cfg.max_ripups,
            "pathfinder_max_passes": max(base_cfg.pathfinder_max_passes, 3),
            "layer_bias": dict(base_cfg.layer_bias) if base_cfg.layer_bias else None,
            "non_preferred_dir_penalty": base_cfg.non_preferred_dir_penalty,
            "adaptive_width_fallback": base_cfg.adaptive_width_fallback,
            "dry_run": base_cfg.dry_run,
            "rule_manager": base_cfg.rule_manager,
            "protected_net_names": list(base_cfg.protected_net_names) if base_cfg.protected_net_names else None,
        }
        d.update(overrides)
        return RouteConfig(**d)  # type: ignore[arg-type]

    adaptive_tw = max(0.15, min(base_cfg.trace_width_mm, 0.20))

    raw_specs = [
        (
            "balanced",
            "Balanced PathFinder multi-pass negotiated congestion",
            _clone(
                strategy_name="balanced",
                layer_bias=None,
                non_preferred_dir_penalty=0.0,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 3),
            ),
            STRATEGY_SEEDS["balanced"],
        ),
        (
            "via_minimized",
            "Via-minimized routing with high layer-transition penalty",
            _clone(
                strategy_name="via_minimized",
                via_cost=max(22.0, base_cfg.via_cost * 2.0),
                turn_cost=0.35,
                layer_bias=None,
                non_preferred_dir_penalty=0.0,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 3),
            ),
            STRATEGY_SEEDS["via_minimized"],
        ),
        (
            "adaptive_width",
            "Adaptive fine-pitch escape width & extended rip-up budget",
            _clone(
                strategy_name="adaptive_width",
                trace_width_mm=adaptive_tw,
                max_ripups=max(base_cfg.max_ripups, 35),
                adaptive_width_fallback=True,
                layer_bias=horiz_bias or None,
                non_preferred_dir_penalty=0.5,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 4),
            ),
            STRATEGY_SEEDS["adaptive_width"],
        ),
        (
            "horizontal_biased",
            f"Horizontal-biased routing ({layers[0] if layers else 'top'} horizontal preference across {len(layers)} layer(s))",
            _clone(
                strategy_name="horizontal_biased",
                layer_bias=horiz_bias or None,
                non_preferred_dir_penalty=max(0.75, float(base_cfg.non_preferred_dir_penalty)),
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 4),
            ),
            STRATEGY_SEEDS["horizontal_biased"],
        ),
        (
            "vertical_biased",
            f"Vertical-biased routing ({layers[0] if layers else 'top'} vertical preference across {len(layers)} layer(s))",
            _clone(
                strategy_name="vertical_biased",
                layer_bias=vert_bias or None,
                non_preferred_dir_penalty=max(0.75, float(base_cfg.non_preferred_dir_penalty)),
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 4),
            ),
            STRATEGY_SEEDS["vertical_biased"],
        ),
    ]

    active_specs: List[Tuple[str, str, RouteConfig, int]] = []
    skipped: List[Dict[str, str]] = []
    for name, desc, cfg, seed in raw_specs:
        skip_reason = _evaluate_strategy_applicability(name, layers, base_cfg)
        if skip_reason:
            skipped.append({"strategy": name, "reason": skip_reason})
        else:
            active_specs.append((name, desc, cfg, seed))

    return active_specs, skipped


def _assess_candidate_safety(
    drc: DRCReport,
    baseline_drc: DRCReport,
    res: RouteResult,
) -> Tuple[bool, int, int, List[str]]:
    """Enforce electrical safety-first checks against the immutable baseline DRC."""
    reasons: List[str] = []
    new_shorts = max(0, int(drc.short_circuit_count) - int(baseline_drc.short_circuit_count))
    new_clearance = max(0, int(drc.clearance_violation_count) - int(baseline_drc.clearance_violation_count))
    new_rule = max(0, int(drc.rule_violation_count) - int(baseline_drc.rule_violation_count))
    new_violations = max(0, int(drc.total_violations) - int(baseline_drc.total_violations))

    if new_shorts > 0:
        reasons.append(f"Introduced {new_shorts} new short-circuit violation(s) (total shorts={drc.short_circuit_count}).")
    if new_clearance > 0:
        reasons.append(f"Introduced {new_clearance} new clearance violation(s).")
    if new_rule > 0:
        reasons.append(f"Introduced {new_rule} new design-rule violation(s) (width/via/boundary).")
    if new_violations > 0 and not reasons:
        reasons.append(f"Total DRC violations worsened from {baseline_drc.total_violations} to {drc.total_violations}.")
    if drc.unconnected_count > baseline_drc.unconnected_count:
        reasons.append(
            f"Connectivity regressed from {baseline_drc.unconnected_count} to {drc.unconnected_count} airwires."
        )
    if res.termination_reason == "unsupported_mandatory_constraint":
        reasons.append("Rejected due to unsupported mandatory engineering constraint.")

    is_safe = len(reasons) == 0
    return is_safe, new_shorts, new_violations, reasons


def _config_snapshot(cfg: RouteConfig, seed: int) -> Dict[str, Any]:
    return {
        "seed": seed,
        "strategy_name": cfg.strategy_name,
        "trace_width_mm": cfg.trace_width_mm,
        "clearance_mm": cfg.clearance_mm,
        "via_size_mm": cfg.via_size_mm,
        "via_drill_mm": cfg.via_drill_mm,
        "via_cost": cfg.via_cost,
        "turn_cost": cfg.turn_cost,
        "pathfinder_max_passes": cfg.pathfinder_max_passes,
        "max_ripups": cfg.max_ripups,
        "layer_bias": dict(cfg.layer_bias) if cfg.layer_bias else None,
        "non_preferred_dir_penalty": cfg.non_preferred_dir_penalty,
        "allowed_layers": list(cfg.allowed_layers) if cfg.allowed_layers else None,
    }


def _run_single_strategy(
    board: PCBBoard,
    original_text: Optional[str],
    baseline_drc: DRCReport,
    strat_name: str,
    description: str,
    cfg: RouteConfig,
    seed: int,
    sub_progress_cb: Optional[Callable[[int, str], None]] = None,
) -> MultiSeedCandidate:
    t_cand = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=f"pcbai_{strat_name}_{seed}_") as cand_dir:
        baseline_copy = copy.deepcopy(board)
        res = route_board(
            baseline_copy,
            config=cfg,
            original_text=original_text,
            progress_callback=sub_progress_cb,
        )
        out_file = Path(cand_dir) / f"{strat_name}.kicad_pcb"
        if res.output_kicad_pcb:
            out_file.write_text(res.output_kicad_pcb, encoding="utf-8")
            eval_board = PCBParser.from_file(out_file)
        else:
            eval_board = copy.deepcopy(board)
        drc = DRCEngine.check_board(eval_board)

    elapsed = round(time.perf_counter() - t_cand, 3)
    wire_len = round(eval_board.total_track_length_mm, 2)
    via_cnt = len(eval_board.vias)
    baseline_vias = len(board.vias)
    layer_transitions = max(0, via_cnt - baseline_vias)
    is_safe, new_shorts, new_violations, safety_reasons = _assess_candidate_safety(drc, baseline_drc, res)

    # Safety-first transparent ranking tuple:
    # 1. Safe (no new shorts, no new DRC regressions, no connectivity regression)
    # 2. Fewest new shorts / total DRC violations
    # 3. Highest completion %, fewest remaining airwires
    # 4. Fewer vias, shorter legal routing, less elapsed time
    score = (
        1 if is_safe else 0,
        -int(new_shorts),
        -int(new_violations),
        -int(drc.short_circuit_count),
        -int(drc.total_violations),
        round(drc.completion_percentage, 2),
        -int(drc.unconnected_count),
        -int(via_cnt),
        -round(wire_len, 2),
        -elapsed,
    )
    return MultiSeedCandidate(
        strategy_name=strat_name,
        description=description,
        result=res,
        drc_report=drc,
        wire_length_mm=wire_len,
        via_count=via_cnt,
        completion_percentage=drc.completion_percentage,
        unconnected_count=drc.unconnected_count,
        drc_violation_count=drc.total_violations,
        score=score,
        seed=seed,
        config_snapshot=_config_snapshot(cfg, seed),
        layer_transition_count=layer_transitions,
        execution_time_seconds=elapsed,
        is_safe=is_safe,
        safety_reasons=safety_reasons,
        new_shorts_count=new_shorts,
        new_violations_count=new_violations,
    )


def run_multi_seed_optimization(
    board: PCBBoard,
    base_cfg: Optional[RouteConfig] = None,
    original_text: Optional[str] = None,
    max_workers: int = 1,
    deduplicate_identical: bool = True,
    per_strategy_timeout_seconds: Optional[float] = 25.0,
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> MultiSeedOptimizationResult:
    """Execute multi-seed routing strategies in parallel and rank candidate revisions safely."""
    t0 = time.perf_counter()
    cfg = copy.copy(base_cfg) if base_cfg else RouteConfig()
    if per_strategy_timeout_seconds is not None:
        cfg.max_time_seconds = min(cfg.max_time_seconds, float(per_strategy_timeout_seconds))

    baseline_drc = DRCEngine.check_board(board)
    configs, skipped = build_multi_seed_configs(cfg, board=board)

    total_strats = max(1, len(configs))
    prog_lock = threading.Lock()
    strat_fractions: Dict[str, float] = {name: 0.0 for name, *_ in configs}
    last_overall_pct = 0

    def _report_overall(strat_name: str, frac: float, msg: str) -> None:
        nonlocal last_overall_pct
        if progress_callback is None:
            return
        with prog_lock:
            strat_fractions[strat_name] = max(strat_fractions.get(strat_name, 0.0), min(1.0, max(0.0, frac)))
            overall = int(round((sum(strat_fractions.values()) / total_strats) * 97.0))
            last_overall_pct = max(last_overall_pct, min(97, overall))
            pct_out = last_overall_pct
        try:
            progress_callback(pct_out, msg)
        except Exception:
            pass

    if progress_callback is not None:
        try:
            progress_callback(1, f"Starting {total_strats}-strategy Multi-Seed Revision Optimizer...")
        except Exception:
            pass

    def _make_sub_cb(strat_name: str, s_idx: int) -> Callable[[int, str], None]:
        prefix = f"[{s_idx + 1}/{total_strats} {strat_name}]"
        return lambda sub_pct, sub_msg: _report_overall(
            strat_name,
            min(0.95, max(0.01, float(sub_pct) / 100.0)),
            f"{prefix} {sub_msg}",
        )

    candidates: List[MultiSeedCandidate] = []
    workers = max(1, min(max_workers, len(configs)))
    if workers == 1:
        for s_idx, (name, desc, c, seed) in enumerate(configs):
            try:
                _report_overall(name, 0.01, f"[{s_idx + 1}/{total_strats} {name}] Initializing strategy...")
                cand = _run_single_strategy(
                    board, original_text, baseline_drc, name, desc, c, seed,
                    sub_progress_cb=_make_sub_cb(name, s_idx),
                )
                candidates.append(cand)
                _report_overall(
                    name,
                    1.0,
                    f"[{s_idx + 1}/{total_strats} {name}] Finished: {cand.completion_percentage:.1f}% ({cand.drc_violation_count} DRC, {cand.via_count} vias)",
                )
            except Exception as exc:
                skipped.append({"strategy": name, "reason": f"Execution failed: {exc}"})
                _report_overall(name, 1.0, f"[{s_idx + 1}/{total_strats} {name}] Skipped ({exc})")
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = [
                (
                    s_idx,
                    name,
                    pool.submit(
                        _run_single_strategy,
                        board,
                        original_text,
                        baseline_drc,
                        name,
                        desc,
                        c,
                        seed,
                        _make_sub_cb(name, s_idx),
                    ),
                )
                for s_idx, (name, desc, c, seed) in enumerate(configs)
            ]
            for s_idx, name, fut in future_map:
                try:
                    cand = fut.result()
                    candidates.append(cand)
                    _report_overall(
                        name,
                        1.0,
                        f"[{s_idx + 1}/{total_strats} {name}] Finished: {cand.completion_percentage:.1f}% ({cand.drc_violation_count} DRC, {cand.via_count} vias)",
                    )
                except Exception as exc:
                    skipped.append({"strategy": name, "reason": f"Execution failed: {exc}"})
                    _report_overall(name, 1.0, f"[{s_idx + 1}/{total_strats} {name}] Skipped ({exc})")

    if progress_callback is not None:
        try:
            progress_callback(98, "Ranking safe candidate revisions by DRC & connectivity...")
        except Exception:
            pass

    candidates.sort(key=lambda c: c.score, reverse=True)

    if deduplicate_identical and len(candidates) > 1:
        seen_hashes: set[str] = set()
        unique_cands: List[MultiSeedCandidate] = []
        for cand in candidates:
            sig_src = cand.result.output_kicad_pcb or f"{cand.score}"
            h = hashlib.sha256(sig_src.encode("utf-8", errors="ignore")).hexdigest()[:16]
            if h not in seen_hashes:
                seen_hashes.add(h)
                unique_cands.append(cand)
        if unique_cands:
            candidates = unique_cands

    safe_cands = [c for c in candidates if c.is_safe]
    if safe_cands:
        winner = safe_cands[0]
        winner.is_winner = True
        winner.selection_reason = (
            f"Safe revision selected ('{winner.strategy_name}', seed={winner.seed}): "
            f"{winner.completion_percentage:.1f}% connected, {winner.new_shorts_count} new shorts, "
            f"{winner.new_violations_count} new DRC violations, {winner.via_count} vias, {winner.wire_length_mm} mm."
        )
        for cand in candidates:
            if not cand.is_winner:
                if not cand.is_safe:
                    cand.selection_reason = "Rejected: " + "; ".join(cand.safety_reasons)
                else:
                    cand.selection_reason = (
                        f"Safe alternative ranked below winner ({cand.completion_percentage:.1f}% complete, "
                        f"{cand.drc_violation_count} DRC, {cand.via_count} vias, {cand.wire_length_mm} mm)."
                    )
        return MultiSeedOptimizationResult(
            winner=winner,
            candidates=candidates,
            total_duration_seconds=round(time.perf_counter() - t0, 3),
            strategies_run=len(configs),
            strategies_skipped=skipped,
            status="OK",
        )

    reason_summary = "; ".join(
        f"{c.strategy_name}: {' '.join(c.safety_reasons)}" for c in candidates
    ) or "No routing candidates completed safely."
    for cand in candidates:
        cand.selection_reason = "Rejected (unsafe): " + "; ".join(cand.safety_reasons)

    return MultiSeedOptimizationResult(
        winner=None,
        candidates=candidates,
        total_duration_seconds=round(time.perf_counter() - t0, 3),
        strategies_run=len(configs),
        strategies_skipped=skipped,
        status="NO_SAFE_REVISION_AVAILABLE",
        no_safe_revision_reason=reason_summary,
    )
