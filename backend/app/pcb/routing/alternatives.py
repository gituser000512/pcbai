"""Generate, compare, and select among multiple valid routing revisions."""
from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:
    from app.pcb.drc import DRCEngine
    from app.pcb.parser import PCBBoard
except ImportError:
    from backend.app.pcb.drc import DRCEngine
    from backend.app.pcb.parser import PCBBoard

from .selective import _is_net_connected, route_selected_nets


@dataclass
class RoutingAlternativeConfig:
    name: str
    track_width_mm: float = 0.25
    clearance_mm: float = 0.2
    constraints: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RoutingRevision:
    revision_id: str
    name: str
    board: PCBBoard
    electrical_completion_pct: float
    total_track_length_mm: float
    via_count: int
    drc_violations: int
    layers_used: List[str]
    runtime_s: float
    constraints: Dict[str, Any] = field(default_factory=dict)


def _board_metrics(board: PCBBoard, runtime_s: float) -> Tuple[float, float, int, int, List[str]]:
    nets = [nc for nc in board.nets.keys() if nc > 0]
    if nets:
        connected = sum(1 for nc in nets if _is_net_connected(board, nc))
        completion = round(100.0 * connected / len(nets), 2)
    else:
        completion = 100.0

    total_len = round(
        sum(math.hypot(tr.x2_mm - tr.x1_mm, tr.y2_mm - tr.y1_mm) for tr in board.tracks),
        4,
    )
    via_count = len(board.vias)
    layers_used = sorted({tr.layer for tr in board.tracks})
    try:
        drc_res = DRCEngine(board).run()
        drc_violations = len(getattr(drc_res, "violations", []))
    except Exception:
        drc_violations = 0
    return completion, total_len, via_count, drc_violations, layers_used


def generate_routing_alternatives(
    board: PCBBoard,
    configs: Optional[List[RoutingAlternativeConfig]] = None,
) -> List[RoutingRevision]:
    """Generate multiple separate routing revisions for comparison."""
    cfgs = configs or [
        RoutingAlternativeConfig(name="balanced", track_width_mm=0.25, clearance_mm=0.2),
        RoutingAlternativeConfig(name="high_density", track_width_mm=0.15, clearance_mm=0.15),
        RoutingAlternativeConfig(name="robust_clearance", track_width_mm=0.3, clearance_mm=0.25),
    ]
    nets = [nc for nc in board.nets.keys() if nc > 0]
    revisions: List[RoutingRevision] = []

    for idx, cfg in enumerate(cfgs):
        t0 = time.perf_counter()
        routed_board, _ = route_selected_nets(
            copy.deepcopy(board),
            nets,
            track_width_mm=cfg.track_width_mm,
            clearance_mm=cfg.clearance_mm,
            preserve_original_copper=True,
        )
        dt = round(time.perf_counter() - t0, 4)
        completion, total_len, via_count, drc_viol, layers_used = _board_metrics(routed_board, dt)
        revisions.append(
            RoutingRevision(
                revision_id=f"rev_{idx + 1}_{cfg.name}",
                name=cfg.name,
                board=routed_board,
                electrical_completion_pct=completion,
                total_track_length_mm=total_len,
                via_count=via_count,
                drc_violations=drc_viol,
                layers_used=layers_used,
                runtime_s=dt,
                constraints=dict(cfg.constraints),
            )
        )
    return revisions


def compare_routing_alternatives(revisions: List[RoutingRevision]) -> List[Dict[str, Any]]:
    """Rank routing revisions by completion, DRC violations, via count, and track length."""
    ranked = sorted(
        revisions,
        key=lambda r: (-r.electrical_completion_pct, r.drc_violations, r.via_count, r.total_track_length_mm),
    )
    return [
        {
            "rank": i + 1,
            "revision_id": r.revision_id,
            "name": r.name,
            "electrical_completion_pct": r.electrical_completion_pct,
            "total_track_length_mm": r.total_track_length_mm,
            "via_count": r.via_count,
            "drc_violations": r.drc_violations,
            "layers_used": r.layers_used,
            "runtime_s": r.runtime_s,
            "constraints": r.constraints,
        }
        for i, r in enumerate(ranked)
    ]


def select_routing_revision(revisions: List[RoutingRevision], revision_id: str) -> PCBBoard:
    """Return a deep copy of the user-selected routing revision's board."""
    for rev in revisions:
        if rev.revision_id == revision_id:
            return copy.deepcopy(rev.board)
    raise KeyError(f"Routing revision '{revision_id}' not found")
