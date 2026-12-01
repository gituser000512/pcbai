"""Parallel Multi-Seed Revision Optimizer for deterministic PCB routing.

Runs complementary routing strategies concurrently (balanced, H/V layer-biased,
via-minimized, adaptive fine-pitch width), evaluates every candidate against
DRC & electrical metrics, and selects the optimal winning revision.
"""
from __future__ import annotations

import copy
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

try:
    from app.pcb.drc import DRCEngine, DRCReport
    from app.pcb.parser import PCBBoard, PCBParser
except ImportError:
    from backend.app.pcb.drc import DRCEngine, DRCReport
    from backend.app.pcb.parser import PCBBoard, PCBParser

from .models import RouteConfig, RouteResult
from .router import route_board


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
    score: Tuple[float, int, int, int, float]
    is_winner: bool = False


@dataclass
class MultiSeedOptimizationResult:
    winner: MultiSeedCandidate
    candidates: List[MultiSeedCandidate] = field(default_factory=list)
    total_duration_seconds: float = 0.0
    strategies_run: int = 0


def build_multi_seed_configs(base_cfg: RouteConfig) -> List[Tuple[str, str, RouteConfig]]:
    """Build 4 complementary deterministic routing configurations from a base config."""
    layers = list(base_cfg.allowed_layers or ["F.Cu", "B.Cu"])
    hv_bias: Dict[str, str] = {}
    if len(layers) >= 2:
        hv_bias[layers[0]] = "horizontal"
        hv_bias[layers[1]] = "vertical"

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
            "allowed_layers": list(base_cfg.allowed_layers) if base_cfg.allowed_layers else None,
            "selected_net_ids": list(base_cfg.selected_net_ids) if base_cfg.selected_net_ids else None,
            "max_time_seconds": base_cfg.max_time_seconds,
            "max_work_budget": base_cfg.max_work_budget,
            "max_routes": base_cfg.max_routes,
            "enable_ripup": base_cfg.enable_ripup,
            "max_ripups": base_cfg.max_ripups,
            "pathfinder_max_passes": max(base_cfg.pathfinder_max_passes, 3),
            "layer_bias": base_cfg.layer_bias,
            "non_preferred_dir_penalty": base_cfg.non_preferred_dir_penalty,
            "adaptive_width_fallback": base_cfg.adaptive_width_fallback,
            "dry_run": base_cfg.dry_run,
            "rule_manager": base_cfg.rule_manager,
            "protected_net_names": list(base_cfg.protected_net_names) if base_cfg.protected_net_names else None,
        }
        d.update(overrides)
        return RouteConfig(**d)  # type: ignore[arg-type]

    adaptive_tw = max(0.15, min(base_cfg.trace_width_mm, 0.20))

    return [
        (
            "hv_biased",
            "Orthogonal H/V layer bias (F.Cu horizontal, B.Cu vertical) with PathFinder passes",
            _clone(
                strategy_name="hv_biased",
                layer_bias=hv_bias or None,
                non_preferred_dir_penalty=0.75,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 4),
            ),
        ),
        (
            "balanced",
            "Balanced PathFinder multi-pass negotiated congestion",
            _clone(
                strategy_name="balanced",
                layer_bias=None,
                non_preferred_dir_penalty=0.0,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 3),
            ),
        ),
        (
            "via_minimized",
            "Via-minimized single-layer preferred routing",
            _clone(
                strategy_name="via_minimized",
                via_cost=max(22.0, base_cfg.via_cost * 2.0),
                turn_cost=0.35,
                layer_bias=None,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 3),
            ),
        ),
        (
            "adaptive_width",
            "Adaptive fine-pitch escape width & extended rip-up budget",
            _clone(
                strategy_name="adaptive_width",
                trace_width_mm=adaptive_tw,
                max_ripups=max(base_cfg.max_ripups, 35),
                adaptive_width_fallback=True,
                layer_bias=hv_bias or None,
                non_preferred_dir_penalty=0.5,
                pathfinder_max_passes=max(base_cfg.pathfinder_max_passes, 4),
            ),
        ),
    ]


def _run_single_strategy(
    board: PCBBoard,
    original_text: Optional[str],
    strat_name: str,
    description: str,
    cfg: RouteConfig,
) -> MultiSeedCandidate:
    res = route_board(copy.deepcopy(board), config=cfg, original_text=original_text)
    if res.output_kicad_pcb:
        eval_board = PCBParser.from_string(res.output_kicad_pcb, filename=f"{strat_name}.kicad_pcb")
    else:
        eval_board = copy.deepcopy(board)
    drc = DRCEngine.check_board(eval_board)
    wire_len = round(eval_board.total_track_length_mm, 2)
    via_cnt = len(eval_board.vias)
    # Higher tuple = better revision
    score = (
        round(drc.completion_percentage, 2),
        -int(drc.unconnected_count),
        -int(drc.total_violations),
        -int(via_cnt),
        -round(wire_len, 2),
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
    )


def run_multi_seed_optimization(
    board: PCBBoard,
    base_cfg: Optional[RouteConfig] = None,
    original_text: Optional[str] = None,
    max_workers: int = 4,
    deduplicate_identical: bool = True,
    per_strategy_timeout_seconds: Optional[float] = 25.0,
) -> MultiSeedOptimizationResult:
    """Execute multi-seed routing strategies in parallel and rank candidate revisions."""
    t0 = time.perf_counter()
    cfg = copy.copy(base_cfg) if base_cfg else RouteConfig()
    if per_strategy_timeout_seconds is not None:
        cfg.max_time_seconds = min(cfg.max_time_seconds, float(per_strategy_timeout_seconds))
    configs = build_multi_seed_configs(cfg)

    candidates: List[MultiSeedCandidate] = []
    workers = max(1, min(max_workers, len(configs)))
    if workers == 1:
        for name, desc, c in configs:
            candidates.append(_run_single_strategy(board, original_text, name, desc, c))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_run_single_strategy, board, original_text, name, desc, c)
                for name, desc, c in configs
            ]
            for fut in futures:
                candidates.append(fut.result())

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

    candidates[0].is_winner = True

    return MultiSeedOptimizationResult(
        winner=candidates[0],
        candidates=candidates,
        total_duration_seconds=round(time.perf_counter() - t0, 3),
        strategies_run=len(configs),
    )
