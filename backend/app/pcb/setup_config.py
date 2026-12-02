"""Validated, extensible PCB Setup configuration model."""
from __future__ import annotations

import fnmatch
import math
import time
from dataclasses import dataclass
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
    netclass_patterns: List[Dict[str, str]] = Field(default_factory=list)
    net_types: Dict[str, str] = Field(default_factory=dict)
    differential_pairs: List[Dict[str, Any]] = Field(default_factory=list)
    reference_planes: List[Dict[str, Any]] = Field(default_factory=list)
    custom_rules: List[Dict[str, Any]] = Field(default_factory=list)
    project_min_rules: Dict[str, float] = Field(default_factory=dict)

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
        netclass_patterns: List[Dict[str, str]] = []
        project_min_rules: Dict[str, float] = {}
        if project_path is not None and project_path.is_file():
            try:
                from .kicad_pro_parser import parse_kicad_pro
                pro_rules = parse_kicad_pro(project_path)
                for nc_name, nc_vals in pro_rules.net_classes.items():
                    net_classes.setdefault(nc_name, {}).update(
                        {k: v for k, v in nc_vals.items() if v is not None}
                    )
                net_assignments.update(pro_rules.net_assignments)
                netclass_patterns = list(pro_rules.netclass_patterns)
                for attr, key in (
                    ("min_track_width_mm", "track_width_mm"),
                    ("min_clearance_mm", "clearance_mm"),
                    ("min_via_diameter_mm", "via_diameter_mm"),
                    ("min_via_drill_mm", "via_drill_mm"),
                    ("min_edge_clearance_mm", "edge_clearance_mm"),
                ):
                    val = getattr(pro_rules, attr, None)
                    if val is not None and val > 0:
                        project_min_rules[key] = float(val)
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

        copper_layers = list(getattr(board, "copper_layers", []) or [])
        if not copper_layers:
            copper_layers = [
                (l.get("name", "") if isinstance(l, dict) else getattr(l, "name", ""))
                for l in getattr(board, "layers", [])
                if (
                    (l.get("type", "") if isinstance(l, dict) else getattr(l, "layer_type", ""))
                    in ("signal", "power", "mixed", "copper")
                )
                or (l.get("name", "") if isinstance(l, dict) else getattr(l, "name", "")).endswith(".Cu")
            ]
        if not copper_layers:
            copper_layers = list(APP_DEFAULTS["allowed_layers"])

        def _pick(nc_keys: tuple[str, ...], dr_attr: str, pro_key: str, dru_attr: str, default_key: str) -> tuple[float, str]:
            if isinstance(default_nc, dict):
                for nk in nc_keys:
                    if nk in default_nc and default_nc[nk] is not None and float(default_nc[nk]) > 0:
                        src = "kicad_pro" if pro_rules is not None and nk.endswith("_mm") else "imported"
                        return float(default_nc[nk]), src
            if dr is not None and hasattr(dr, dr_attr) and float(getattr(dr, dr_attr)) > 0 and net_classes:
                return float(getattr(dr, dr_attr)), "imported"
            if pro_key in project_min_rules and project_min_rules[pro_key] > 0:
                return float(project_min_rules[pro_key]), "kicad_pro"
            if dru_rules is not None and getattr(dru_rules, dru_attr, None):
                return float(getattr(dru_rules, dru_attr)), "kicad_dru"
            return float(APP_DEFAULTS[default_key]), "default"

        tw, tw_src = _pick(("track_width_mm", "trace_width"), "trace_width_mm", "track_width_mm", "min_track_width_mm", "track_width_mm")
        cl, cl_src = _pick(("clearance_mm", "clearance"), "clearance_mm", "clearance_mm", "min_clearance_mm", "clearance_mm")
        vd, vd_src = _pick(("via_diameter_mm", "via_dia"), "via_dia_mm", "via_diameter_mm", "min_via_diameter_mm", "via_diameter_mm")
        vdr, vdr_src = _pick(("via_drill_mm", "via_drill"), "via_drill_mm", "via_drill_mm", "min_via_drill_mm", "via_drill_mm")
        # Net-class defaults are not permission to violate board/project
        # minimums.  KiCad evaluates the effective minimum after merging these
        # contexts, so make the exported geometry obey the strictest value.
        for value_name, value in (
            ("track_width_mm", project_min_rules.get("track_width_mm")),
            ("clearance_mm", project_min_rules.get("clearance_mm")),
            ("via_diameter_mm", project_min_rules.get("via_diameter_mm")),
            ("via_drill_mm", project_min_rules.get("via_drill_mm")),
        ):
            if value is not None and value > 0:
                if value_name == "track_width_mm":
                    tw, tw_src = max(tw, value), "kicad_pro" if value > tw else tw_src
                elif value_name == "clearance_mm":
                    cl, cl_src = max(cl, value), "kicad_pro" if value > cl else cl_src
                elif value_name == "via_diameter_mm":
                    vd, vd_src = max(vd, value), "kicad_pro" if value > vd else vd_src
                else:
                    vdr, vdr_src = max(vdr, value), "kicad_pro" if value > vdr else vdr_src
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
            edge_clearance_mm=edge_cl,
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
            netclass_patterns=netclass_patterns,
            custom_rules=custom_rules_list,
            project_min_rules=project_min_rules,
        )

    def _netclass_for_net(self, net_name: Optional[str]) -> Optional[str]:
        if not net_name:
            return "Default" if "Default" in self.net_classes else None
        if net_name in self.net_assignments:
            return self.net_assignments[net_name]
        for pat in self.netclass_patterns:
            pattern = pat.get("pattern", "")
            nc = pat.get("netclass", "")
            if pattern and nc and fnmatch.fnmatchcase(net_name, pattern):
                return nc
        return "Default" if "Default" in self.net_classes else None

    def resolve_effective_rules(
        self,
        net_name: Optional[str] = None,
        layer: Optional[str] = None,
        obj_type: str = "track",
    ) -> "EffectiveRules":
        """Resolve effective design rules for a net/layer/object type respecting KiCad precedence."""
        tw = self.track_width_mm
        cl = self.clearance_mm
        vd = self.via_diameter_mm
        vdr = self.via_drill_mm
        ec = self.edge_clearance_mm
        sources = {
            "track_width_mm": self.sources.get("track_width_mm", "default"),
            "clearance_mm": self.sources.get("clearance_mm", "default"),
            "via_diameter_mm": self.sources.get("via_diameter_mm", "default"),
            "via_drill_mm": self.sources.get("via_drill_mm", "default"),
            "edge_clearance_mm": self.sources.get("edge_clearance_mm", "default"),
        }

        # 1. Netclass rules (unless user explicitly overrode the board-level value)
        nc_name = self._netclass_for_net(net_name)
        nc = self.net_classes.get(nc_name, {}) if nc_name else {}
        if isinstance(nc, dict) and nc:
            for keys, attr, val_ref in (
                (("track_width_mm", "trace_width"), "track_width_mm", "tw"),
                (("clearance_mm", "clearance"), "clearance_mm", "cl"),
                (("via_diameter_mm", "via_dia"), "via_diameter_mm", "vd"),
                (("via_drill_mm", "via_drill"), "via_drill_mm", "vdr"),
            ):
                if sources[attr] == "user_override":
                    continue
                for k in keys:
                    v = nc.get(k)
                    if v is not None and float(v) > 0:
                        if val_ref == "tw":
                            tw = float(v)
                        elif val_ref == "cl":
                            cl = float(v)
                        elif val_ref == "vd":
                            vd = float(v)
                        elif val_ref == "vdr":
                            vdr = float(v)
                        sources[attr] = f"netclass:{nc_name}"
                        break

        # 2. .kicad_dru custom rules (layer & object-type specific, e.g., inner-layer neck-down)
        if self.custom_rules:
            from .kicad_dru_parser import KiCadCustomRule, KiCadDruRules, resolve_dru_constraints
            dru_obj = KiCadDruRules(
                rules=[
                    KiCadCustomRule(
                        name=r.get("name", ""),
                        constraint_type=r.get("constraint_type", ""),
                        min_mm=r.get("min_mm"),
                        max_mm=r.get("max_mm"),
                        layer=r.get("layer"),
                        condition=r.get("condition"),
                    )
                    for r in self.custom_rules
                ]
            )
            dru_vals = resolve_dru_constraints(dru_obj, layer=layer, obj_type=obj_type, net_name=net_name)
            for attr in ("track_width_mm", "clearance_mm", "via_diameter_mm", "via_drill_mm", "edge_clearance_mm"):
                dv = dru_vals.get(attr)
                if dv is not None and dv > 0 and sources[attr] != "user_override":
                    if attr == "track_width_mm":
                        tw = dv
                    elif attr == "clearance_mm":
                        cl = dv
                    elif attr == "via_diameter_mm":
                        vd = dv
                    elif attr == "via_drill_mm":
                        vdr = dv
                    elif attr == "edge_clearance_mm":
                        ec = dv
                    sources[attr] = "kicad_dru"

        # 3. Enforce manufacturing minimums (never reduce below explicit project minimums,
        #    unless an explicit .kicad_dru custom rule permits local neck-down)
        min_tw = self.project_min_rules.get("track_width_mm")
        min_cl = self.project_min_rules.get("clearance_mm")
        if min_tw is not None and tw < min_tw and sources["track_width_mm"] != "kicad_dru":
            tw = min_tw
        if min_cl is not None and cl < min_cl and sources["clearance_mm"] != "kicad_dru":
            cl = min_cl

        return EffectiveRules(
            track_width_mm=tw,
            clearance_mm=cl,
            via_diameter_mm=vd,
            via_drill_mm=vdr,
            edge_clearance_mm=ec,
            min_track_width_mm=min_tw if min_tw is not None else tw,
            min_clearance_mm=min_cl if min_cl is not None else cl,
            net_class=nc_name,
            sources=sources,
        )

    def apply_to_board(self, board: Any) -> None:
        """Apply setup constraints to a PCBBoard's design_rules in memory."""
        dr = getattr(board, "design_rules", None)
        if dr is not None:
            dr.trace_width_mm = self.track_width_mm
            dr.clearance_mm = self.clearance_mm
            dr.via_dia_mm = self.via_diameter_mm
            dr.via_drill_mm = self.via_drill_mm


@dataclass
class EffectiveRules:
    """Resolved effective design rules for a specific net/layer/object context."""

    track_width_mm: float
    clearance_mm: float
    via_diameter_mm: float
    via_drill_mm: float
    edge_clearance_mm: float
    min_track_width_mm: float
    min_clearance_mm: float
    net_class: Optional[str] = None
    sources: Dict[str, str] = None  # type: ignore[assignment]
