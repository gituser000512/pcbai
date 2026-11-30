"""Parser for KiCad .kicad_dru custom design rules files."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


_UNIT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(mm|mil|um|in)?\s*$", re.IGNORECASE)
_RULE_HEADER_RE = re.compile(r'\(\s*rule\s+"([^"]+)"', re.IGNORECASE)
_CONSTRAINT_RE = re.compile(r'\(\s*constraint\s+([a-zA-Z0-9_]+)(.*?)\)\s*(?=\(|$)', re.IGNORECASE | re.DOTALL)
_MIN_RE = re.compile(r'\(\s*min\s+([^\)\s]+)\s*\)', re.IGNORECASE)
_MAX_RE = re.compile(r'\(\s*max\s+([^\)\s]+)\s*\)', re.IGNORECASE)
_LAYER_RE = re.compile(r'\(\s*layer\s+"?([^"\)\s]+)"?\s*\)', re.IGNORECASE)
_COND_RE = re.compile(r'\(\s*condition\s+"([^"]+)"\s*\)', re.IGNORECASE)


def _to_mm(token: str) -> Optional[float]:
    m = _UNIT_RE.match(token)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "mm").lower()
    if unit == "mm":
        return val
    if unit == "mil":
        return round(val * 0.0254, 6)
    if unit == "um":
        return round(val * 0.001, 6)
    if unit == "in":
        return round(val * 25.4, 6)
    return None


@dataclass
class KiCadCustomRule:
    """Single custom rule parsed from a .kicad_dru file."""

    name: str
    constraint_type: str
    min_mm: Optional[float] = None
    max_mm: Optional[float] = None
    layer: Optional[str] = None
    condition: Optional[str] = None


@dataclass
class KiCadDruRules:
    """Aggregated custom rules from a .kicad_dru file."""

    version: Optional[int] = None
    rules: List[KiCadCustomRule] = field(default_factory=list)
    min_track_width_mm: Optional[float] = None
    min_clearance_mm: Optional[float] = None
    min_edge_clearance_mm: Optional[float] = None
    min_via_diameter_mm: Optional[float] = None
    min_via_drill_mm: Optional[float] = None


def _strip_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        lines.append(line)
    return "\n".join(lines)


def _extract_rule_blocks(text: str) -> List[str]:
    blocks: List[str] = []
    idx = 0
    n = len(text)
    while idx < n:
        m = _RULE_HEADER_RE.search(text, idx)
        if not m:
            break
        start = m.start()
        depth = 0
        in_str = False
        esc = False
        pos = start
        while pos < n:
            ch = text[pos]
            if esc:
                esc = False
            elif ch == "\\" and in_str:
                esc = True
            elif ch == '"':
                in_str = not in_str
            elif not in_str:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        blocks.append(text[start : pos + 1])
                        idx = pos + 1
                        break
            pos += 1
        else:
            break
    return blocks


def parse_kicad_dru(path: Path) -> KiCadDruRules:
    """Parse a KiCad .kicad_dru custom rules file."""
    raw = _strip_comments(path.read_text(encoding="utf-8"))
    ver_match = re.search(r"\(\s*version\s+(\d+)\s*\)", raw, re.IGNORECASE)
    version = int(ver_match.group(1)) if ver_match else None

    parsed_rules: List[KiCadCustomRule] = []
    for block in _extract_rule_blocks(raw):
        name_m = _RULE_HEADER_RE.search(block)
        if not name_m:
            continue
        rule_name = name_m.group(1)
        layer_m = _LAYER_RE.search(block)
        cond_m = _COND_RE.search(block)
        layer = layer_m.group(1) if layer_m else None
        condition = cond_m.group(1) if cond_m else None

        for cm in _CONSTRAINT_RE.finditer(block):
            ctype = cm.group(1).lower()
            cbody = cm.group(2)
            min_m = _MIN_RE.search(cbody)
            max_m = _MAX_RE.search(cbody)
            min_mm = _to_mm(min_m.group(1)) if min_m else None
            max_mm = _to_mm(max_m.group(1)) if max_m else None
            parsed_rules.append(
                KiCadCustomRule(
                    name=rule_name,
                    constraint_type=ctype,
                    min_mm=min_mm,
                    max_mm=max_mm,
                    layer=layer,
                    condition=condition,
                )
            )

    def _first_min(ctype: str) -> Optional[float]:
        vals = [r.min_mm for r in parsed_rules if r.constraint_type == ctype and r.min_mm is not None and r.min_mm > 0]
        return min(vals) if vals else None

    return KiCadDruRules(
        version=version,
        rules=parsed_rules,
        min_track_width_mm=_first_min("track_width"),
        min_clearance_mm=_first_min("clearance"),
        min_edge_clearance_mm=_first_min("edge_clearance"),
        min_via_diameter_mm=_first_min("via_diameter"),
        min_via_drill_mm=_first_min("hole_size"),
    )


def _layer_matches(rule_layer: Optional[str], target_layer: Optional[str]) -> bool:
    if not rule_layer or not target_layer:
        return True
    rl = rule_layer.strip().lower()
    tl = target_layer.strip().lower()
    if rl == tl or rl == "*":
        return True
    if rl == "outer":
        return tl in ("f.cu", "b.cu")
    if rl == "inner":
        return tl.startswith("in") and tl.endswith(".cu")
    return False


def _condition_matches(
    condition: Optional[str],
    obj_type: str = "track",
    net_name: Optional[str] = None,
) -> bool:
    if not condition:
        return True
    cond = condition.strip()
    # Simple, safe evaluation of common KiCad DRU conditions
    if "A.Type" in cond:
        m = re.search(r"A\.Type\s*==\s*'([^']+)'", cond)
        if m and m.group(1).lower() != obj_type.lower():
            return False
    if "A.isPlated()" in cond and obj_type.lower() == "track":
        return False
    if net_name and "A.NetName" in cond:
        m = re.search(r"A\.NetName\s*==\s*'([^']+)'", cond)
        if m and m.group(1) != net_name:
            return False
    return True


def resolve_dru_constraints(
    dru_rules: Optional[KiCadDruRules],
    layer: Optional[str] = None,
    obj_type: str = "track",
    net_name: Optional[str] = None,
) -> Dict[str, Optional[float]]:
    """Resolve applicable .kicad_dru minimum constraints for a given layer, object type, and net."""
    result: Dict[str, Optional[float]] = {
        "track_width_mm": None,
        "clearance_mm": None,
        "via_diameter_mm": None,
        "via_drill_mm": None,
        "edge_clearance_mm": None,
    }
    if dru_rules is None:
        return result

    type_map = {
        "track_width": "track_width_mm",
        "clearance": "clearance_mm",
        "via_diameter": "via_diameter_mm",
        "hole_size": "via_drill_mm",
        "edge_clearance": "edge_clearance_mm",
    }
    for rule in dru_rules.rules:
        key = type_map.get(rule.constraint_type)
        if not key or rule.min_mm is None or rule.min_mm <= 0:
            continue
        if not _layer_matches(rule.layer, layer):
            continue
        if not _condition_matches(rule.condition, obj_type=obj_type, net_name=net_name):
            continue
        cur = result[key]
        if cur is None or rule.min_mm > cur:
            result[key] = rule.min_mm
    return result
