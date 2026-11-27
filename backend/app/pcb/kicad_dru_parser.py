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
