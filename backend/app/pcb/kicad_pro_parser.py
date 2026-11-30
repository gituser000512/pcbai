"""Parser for KiCad .kicad_pro project files (netclasses & design rules)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class KiCadProjectRules:
    """Extracted design rules and netclasses from a .kicad_pro file."""

    min_track_width_mm: Optional[float] = None
    min_clearance_mm: Optional[float] = None
    min_via_diameter_mm: Optional[float] = None
    min_via_drill_mm: Optional[float] = None
    min_edge_clearance_mm: Optional[float] = None
    net_classes: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    net_assignments: Dict[str, str] = field(default_factory=dict)
    netclass_patterns: List[Dict[str, str]] = field(default_factory=list)
    raw_rules: Dict[str, Any] = field(default_factory=dict)


def _positive_float(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
        return float(val)
    return None


def parse_kicad_pro(path: Path) -> KiCadProjectRules:
    """Parse a KiCad .kicad_pro JSON file and extract design rules & netclasses."""
    data = json.loads(path.read_text(encoding="utf-8"))
    board_sec = data.get("board", {}) if isinstance(data, dict) else {}
    design_settings = board_sec.get("design_settings", {}) if isinstance(board_sec, dict) else {}
    rules = design_settings.get("rules", {}) if isinstance(design_settings, dict) else {}

    net_settings = data.get("net_settings", {}) if isinstance(data, dict) else {}
    classes_raw = net_settings.get("classes", []) if isinstance(net_settings, dict) else []
    assignments_raw = net_settings.get("netclass_assignments", {}) if isinstance(net_settings, dict) else {}
    patterns_raw = net_settings.get("netclass_patterns", []) if isinstance(net_settings, dict) else []

    net_classes: Dict[str, Dict[str, Any]] = {}
    if isinstance(classes_raw, list):
        for cls_item in classes_raw:
            if not isinstance(cls_item, dict):
                continue
            name = cls_item.get("name")
            if not name:
                continue
            net_classes[str(name)] = {
                "clearance_mm": _positive_float(cls_item.get("clearance")),
                "track_width_mm": _positive_float(cls_item.get("track_width")),
                "via_diameter_mm": _positive_float(cls_item.get("via_diameter")),
                "via_drill_mm": _positive_float(cls_item.get("via_drill")),
                "diff_pair_width_mm": _positive_float(cls_item.get("diff_pair_width")),
                "diff_pair_gap_mm": _positive_float(cls_item.get("diff_pair_gap")),
                "bus_width_mm": _positive_float(cls_item.get("bus_width")),
            }

    net_assignments: Dict[str, str] = {}
    if isinstance(assignments_raw, dict):
        for net_name, cls_name in assignments_raw.items():
            if net_name and cls_name:
                net_assignments[str(net_name)] = str(cls_name)

    netclass_patterns: List[Dict[str, str]] = []
    if isinstance(patterns_raw, list):
        for pat in patterns_raw:
            if isinstance(pat, dict) and pat.get("pattern") and pat.get("netclass"):
                netclass_patterns.append(
                    {"pattern": str(pat["pattern"]), "netclass": str(pat["netclass"])}
                )

    return KiCadProjectRules(
        min_track_width_mm=_positive_float(rules.get("min_track_width")),
        min_clearance_mm=_positive_float(rules.get("min_clearance")),
        min_via_diameter_mm=_positive_float(rules.get("min_via_diameter")),
        # KiCad applies the through-hole minimum to plated via drills when no
        # narrower via-specific minimum is configured.  Preserve that
        # effective constraint instead of exporting sub-minimum drills.
        min_via_drill_mm=max(
            _positive_float(rules.get("min_via_drill")) or 0.0,
            _positive_float(rules.get("min_through_hole_diameter")) or 0.0,
        ) or None,
        min_edge_clearance_mm=_positive_float(rules.get("min_copper_edge_clearance")),
        net_classes=net_classes,
        net_assignments=net_assignments,
        netclass_patterns=netclass_patterns,
        raw_rules=rules if isinstance(rules, dict) else {},
    )
