"""Validated, extensible PCB Setup configuration model."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

ValueSource = Literal["imported", "default", "user_override"]

APP_DEFAULTS: Dict[str, Any] = {
    "track_width_mm": 0.25,
    "clearance_mm": 0.20,
    "via_diameter_mm": 0.80,
    "via_drill_mm": 0.40,
    "edge_clearance_mm": 0.30,
    "allowed_layers": ["F.Cu", "B.Cu"],
    "routing_strategy": "default",
    "max_passes": 20,
    "threads": 1,
}


def _is_finite(val: float) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _validate_setup_constraints(cfg: Any) -> Any:
    """Validate finite bounds and physical relationships for board setup constraints."""
    if not _is_finite(cfg.track_width_mm) or cfg.track_width_mm <= 0 or cfg.track_width_mm > 25.0:
        raise ValueError("track_width_mm must be finite and between 0 and 25.0 mm")
    if not _is_finite(cfg.clearance_mm) or cfg.clearance_mm < 0 or cfg.clearance_mm > 25.0:
        raise ValueError("clearance_mm must be finite and between 0 and 25.0 mm")
    if not _is_finite(cfg.via_diameter_mm) or cfg.via_diameter_mm <= 0 or cfg.via_diameter_mm > 25.0:
        raise ValueError("via_diameter_mm must be finite and between 0 and 25.0 mm")
    if not _is_finite(cfg.via_drill_mm) or cfg.via_drill_mm <= 0 or cfg.via_drill_mm > 25.0:
        raise ValueError("via_drill_mm must be finite and between 0 and 25.0 mm")
    if cfg.via_drill_mm >= cfg.via_diameter_mm:
        raise ValueError("via_drill_mm must be strictly less than via_diameter_mm")
    if (cfg.via_diameter_mm - cfg.via_drill_mm) / 2.0 < 0.05:
        raise ValueError("Via annular ring must be at least 0.05 mm")
    if not _is_finite(cfg.edge_clearance_mm) or cfg.edge_clearance_mm < 0 or cfg.edge_clearance_mm > 25.0:
        raise ValueError("edge_clearance_mm must be finite and between 0 and 25.0 mm")
    if not cfg.allowed_layers:
        raise ValueError("At least one routing layer must be selected")
    if cfg.max_passes < 1 or cfg.max_passes > 500:
        raise ValueError("max_passes must be between 1 and 500")
    if cfg.threads < 1 or cfg.threads > 32:
        raise ValueError("threads must be between 1 and 32")
    return cfg


class BoardSetupUpdateRequest(BaseModel):
    """Request payload for PUT /api/pcb/{board_id}/setup."""

    track_width_mm: float = 0.25
    clearance_mm: float = 0.20
    via_diameter_mm: float = 0.80
    via_drill_mm: float = 0.40
    edge_clearance_mm: float = 0.30
    allowed_layers: List[str] = Field(default_factory=lambda: ["F.Cu", "B.Cu"])
    routing_strategy: str = "default"
    max_passes: int = 20
    threads: int = 1
    expected_version: Optional[int] = None
    net_classes: Optional[Dict[str, Any]] = None
    net_assignments: Optional[Dict[str, str]] = None
    net_types: Optional[Dict[str, str]] = None
    reference_planes: Optional[List[Dict[str, Any]]] = None

    @model_validator(mode="after")
    def _validate_constraints(self) -> "BoardSetupUpdateRequest":
        return _validate_setup_constraints(self)


class BoardSetupConfig(BaseModel):
    """Per-board routing and constraint configuration."""

    board_id: str
    version: int = 1
    updated_at: float = Field(default_factory=time.time)

    track_width_mm: float = 0.25
    clearance_mm: float = 0.20
    via_diameter_mm: float = 0.80
    via_drill_mm: float = 0.40
    edge_clearance_mm: float = 0.30
    allowed_layers: List[str] = Field(default_factory=lambda: ["F.Cu", "B.Cu"])
    routing_strategy: str = "default"
    max_passes: int = 20
    threads: int = 1

    imported_defaults: Dict[str, Any] = Field(default_factory=dict)
    sources: Dict[str, str] = Field(default_factory=dict)

    # Extensible placeholders for future phases
    net_classes: Dict[str, Any] = Field(default_factory=dict)
    net_assignments: Dict[str, str] = Field(default_factory=dict)
    net_types: Dict[str, str] = Field(default_factory=dict)
    differential_pairs: List[Dict[str, Any]] = Field(default_factory=list)
    reference_planes: List[Dict[str, Any]] = Field(default_factory=list)
    custom_rules: List[Dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_constraints(self) -> "BoardSetupConfig":
        return _validate_setup_constraints(self)

    @classmethod
    def from_board(
        cls,
        board_id: str,
        board: Any,
        project_path: Optional[Path] = None,
        dru_path: Optional[Path] = None,
    ) -> "BoardSetupConfig":
        """Initialize BoardSetupConfig from parsed PCBBoard, optional .kicad_pro, and optional .kicad_dru."""
        dr = getattr(board, "design_rules", None)
        net_classes = dict(getattr(dr, "net_classes", {}) if dr else {})
        net_assignments: Dict[str, str] = {}
        custom_rules_list: List[Dict[str, Any]] = []
        edge_cl = float(APP_DEFAULTS["edge_clearance_mm"])
        edge_src = "default"

        pro_rules = None
        if project_path is not None and project_path.is_file():
            try:
                from .kicad_pro_parser import parse_kicad_pro
                pro_rules = parse_kicad_pro(project_path)
                for nc_name, nc_vals in pro_rules.net_classes.items():
                    net_classes.setdefault(nc_name, {}).update(
                        {k: v for k, v in nc_vals.items() if v is not None}
                    )
                net_assignments.update(pro_rules.net_assignments)
                if pro_rules.min_edge_clearance_mm:
                    edge_cl = pro_rules.min_edge_clearance_mm
                    edge_src = "kicad_pro"
            except Exception:
                pro_rules = None

        dru_rules = None
        if dru_path is not None and dru_path.is_file():
            try:
                from .kicad_dru_parser import parse_kicad_dru
                dru_rules = parse_kicad_dru(dru_path)
                custom_rules_list = [
                    {
                        "name": r.name,
                        "constraint_type": r.constraint_type,
                        "min_mm": r.min_mm,
                        "max_mm": r.max_mm,
                        "layer": r.layer,
                        "condition": r.condition,
                    }
                    for r in dru_rules.rules
                ]
                if dru_rules.min_edge_clearance_mm:
                    edge_cl = dru_rules.min_edge_clearance_mm
                    edge_src = "kicad_dru"
            except Exception:
                dru_rules = None

        default_nc = net_classes.get("Default") or (next(iter(net_classes.values())) if net_classes else {})

        copper_layers = [
            l.name for l in getattr(board, "layers", [])
            if getattr(l, "layer_type", "") in ("signal", "power", "mixed", "copper")
            or getattr(l, "name", "").endswith(".Cu")
        ]
        if not copper_layers:
            copper_layers = list(APP_DEFAULTS["allowed_layers"])

        def _pick(nc_key: str, dr_attr: str, default_key: str) -> tuple[float, str]:
            if isinstance(default_nc, dict) and nc_key in default_nc and float(default_nc[nc_key]) > 0:
                return float(default_nc[nc_key]), "imported"
            if dr is not None and hasattr(dr, dr_attr) and float(getattr(dr, dr_attr)) > 0 and net_classes:
                return float(getattr(dr, dr_attr)), "imported"
            return float(APP_DEFAULTS[default_key]), "default"

        tw, tw_src = _pick("trace_width", "trace_width_mm", "track_width_mm")
        cl, cl_src = _pick("clearance", "clearance_mm", "clearance_mm")
        vd, vd_src = _pick("via_dia", "via_dia_mm", "via_diameter_mm")
        vdr, vdr_src = _pick("via_drill", "via_drill_mm", "via_drill_mm")
        if vdr >= vd:
            vd = max(vd, vdr + 0.2)
            vd_src = "default"

        imported_defaults = {
            "track_width_mm": tw,
            "clearance_mm": cl,
            "via_diameter_mm": vd,
            "via_drill_mm": vdr,
            "edge_clearance_mm": edge_cl,
            "allowed_layers": copper_layers,
            "routing_strategy": APP_DEFAULTS["routing_strategy"],
            "max_passes": APP_DEFAULTS["max_passes"],
            "threads": APP_DEFAULTS["threads"],
        }

        return cls(
            board_id=board_id,
            version=1,
            updated_at=time.time(),
            track_width_mm=tw,
            clearance_mm=cl,
            via_diameter_mm=vd,
            via_drill_mm=vdr,
            edge_clearance_mm=APP_DEFAULTS["edge_clearance_mm"],
            allowed_layers=copper_layers,
            routing_strategy=APP_DEFAULTS["routing_strategy"],
            max_passes=APP_DEFAULTS["max_passes"],
            threads=APP_DEFAULTS["threads"],
            imported_defaults=imported_defaults,
            sources={
                "track_width_mm": tw_src,
                "clearance_mm": cl_src,
                "via_diameter_mm": vd_src,
                "via_drill_mm": vdr_src,
                "edge_clearance_mm": edge_src,
                "allowed_layers": "imported" if getattr(board, "layers", None) else "default",
                "routing_strategy": "default",
                "max_passes": "default",
                "threads": "default",
            },
            net_classes=net_classes,
            net_assignments=net_assignments,
            custom_rules=custom_rules_list,
        )

    def apply_to_board(self, board: Any) -> None:
        """Apply setup constraints to a PCBBoard's design_rules in memory."""
        dr = getattr(board, "design_rules", None)
        if dr is not None:
            dr.trace_width_mm = self.track_width_mm
            dr.clearance_mm = self.clearance_mm
            dr.via_dia_mm = self.via_diameter_mm
            dr.via_drill_mm = self.via_drill_mm
