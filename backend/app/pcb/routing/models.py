"""Data models for deterministic PCB copper routing."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class RouteConfig:
    grid_res_mm: float = 0.25
    trace_width_mm: float = 0.25
    via_size_mm: float = 0.6
    via_drill_mm: float = 0.3
    clearance_mm: float = 0.2
    edge_clearance_mm: float = 0.30
    via_cost: float = 10.0
    turn_cost: float = 0.5
    allowed_layers: Optional[List[str]] = None
    selected_net_ids: Optional[List[int]] = None
    max_time_seconds: float = 120.0
    max_work_budget: int = 2_000_000
    max_routes: int = 200
    enable_ripup: bool = True
    max_ripups: int = 20
    pathfinder_max_passes: int = 1
    layer_bias: Optional[Dict[str, str]] = None
    non_preferred_dir_penalty: float = 0.75
    adaptive_width_fallback: bool = True
    strategy_name: str = "balanced"
    dry_run: bool = False
    rule_manager: Optional[Any] = None
    protected_net_names: Optional[List[str]] = None

    @classmethod
    def from_profile(cls, profile: str = "balanced", **overrides: Any) -> "RouteConfig":
        """Create a RouteConfig from a named routing profile ('quick', 'balanced', 'quality')."""
        profiles = {
            "quick": {"max_time_seconds": 20.0, "max_work_budget": 2_000_000, "max_routes": 200, "max_ripups": 10, "pathfinder_max_passes": 1},
            "balanced": {"max_time_seconds": 60.0, "max_work_budget": 6_000_000, "max_routes": 400, "max_ripups": 25, "pathfinder_max_passes": 3},
            "quality": {"max_time_seconds": 120.0, "max_work_budget": 12_000_000, "max_routes": 800, "max_ripups": 50, "pathfinder_max_passes": 4},
        }
        base = dict(profiles.get(profile.lower(), profiles["balanced"]))
        base.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**base)


@dataclass
class RouteAttempt:
    net_id: int
    net_name: str
    from_ref: str
    from_pad: str
    to_ref: str
    to_pad: str
    success: bool
    reason: str = ""
    tracks_added: int = 0
    vias_added: int = 0


@dataclass
class RouteResult:
    routes_attempted: int
    routes_succeeded: int
    routes_failed: int
    tracks_generated: int
    vias_generated: int
    nets_completed: int
    nets_still_incomplete: int
    connectivity_before: Dict[str, Any]
    connectivity_after: Dict[str, Any]
    attempts: List[RouteAttempt] = field(default_factory=list)
    validation_errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0
    work_used: int = 0
    termination_reason: str = "completed"
    strategy_name: str = "balanced"
    net_order_log: List[Dict[str, Any]] = field(default_factory=list)
    output_kicad_pcb: Optional[str] = None
    grid_rebuild_count: int = 0
    ripup_transaction_count: int = 0
    passes_run: int = 1
    ripped_up_nets: int = 0
    rerouted_connections: int = 0
    congestion_history_cells: int = 0
