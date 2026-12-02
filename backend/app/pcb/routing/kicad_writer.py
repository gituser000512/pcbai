"""KiCad .kicad_pcb writer that preserves original board and applies controlled copper edits."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

try:
    from app.pcb.parser import PCBParser, TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import PCBParser, TrackSegment, Via


def append_routes_to_kicad_pcb(
    original_text: str,
    tracks: List[TrackSegment],
    vias: List[Via],
) -> str:
    """Append generated tracks and vias to an existing .kicad_pcb S-expression."""
    lines: List[str] = []
    for tr in tracks:
        lines.append(
            f'  (segment (start {tr.x1_mm:.4f} {tr.y1_mm:.4f}) '
            f'(end {tr.x2_mm:.4f} {tr.y2_mm:.4f}) '
            f'(width {tr.width_mm:.4f}) (layer "{tr.layer}") '
            f'(net {tr.net_code}) (uuid "{tr.uuid}"))'
        )
    for via in vias:
        lyrs = " ".join(f'"{l}"' for l in via.layers)
        lines.append(
            f'  (via (at {via.x_mm:.4f} {via.y_mm:.4f}) '
            f'(size {via.size_mm:.4f}) (drill {via.drill_mm:.4f}) '
            f'(layers {lyrs}) (net {via.net_code}) (uuid "{via.uuid}"))'
        )

    insertion = "\n" + "\n".join(lines) + "\n"
    idx = original_text.rfind(")")
    if idx == -1:
        raise ValueError("Invalid .kicad_pcb: missing closing parenthesis")
    updated = original_text[:idx] + insertion + original_text[idx:]
    PCBParser.from_string(updated, filename="routed.kicad_pcb")
    return updated


def _iter_top_level_blocks(text: str, keyword: str) -> List[Tuple[int, int, str]]:
    """Find character ranges (start, end, block_text) for `(keyword ...)` blocks."""
    results: List[Tuple[int, int, str]] = []
    pat = re.compile(rf"\({re.escape(keyword)}\b")
    pos = 0
    n = len(text)
    while pos < n:
        m = pat.search(text, pos)
        if not m:
            break
        start = m.start()
        depth = 0
        in_quotes = False
        escaped = False
        i = start
        while i < n:
            ch = text[i]
            if escaped:
                escaped = False
            elif ch == "\\" and in_quotes:
                escaped = True
            elif ch == '"':
                in_quotes = not in_quotes
            elif not in_quotes:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        results.append((start, i + 1, text[start : i + 1]))
                        pos = i + 1
                        break
            i += 1
        else:
            break
    return results


def widen_underwidth_segments(
    kicad_text: str,
    min_width_mm: float,
    target_width_mm: Optional[float] = None,
) -> Tuple[str, int]:
    """Widen all `(segment ... (width W) ...)` blocks below `min_width_mm` safely."""
    tgt = float(target_width_mm if target_width_mm is not None else min_width_mm)
    blocks = _iter_top_level_blocks(kicad_text, "segment")
    if not blocks:
        return kicad_text, 0

    w_pat = re.compile(r"\(width\s+([0-9]*\.?[0-9]+)\)")
    out_parts: List[str] = []
    last_idx = 0
    modified = 0

    for start, end, block in blocks:
        m = w_pat.search(block)
        if m:
            cur_w = float(m.group(1))
            if cur_w < min_width_mm - 1e-4:
                new_block = block[: m.start(1)] + f"{tgt:.4f}" + block[m.end(1) :]
                out_parts.append(kicad_text[last_idx:start])
                out_parts.append(new_block)
                last_idx = end
                modified += 1
    out_parts.append(kicad_text[last_idx:])
    updated = "".join(out_parts)
    if modified > 0:
        PCBParser.from_string(updated, filename="widened.kicad_pcb")
    return updated, modified


def prune_vias_from_kicad_pcb(
    kicad_text: str,
    vias_to_remove: List[Via],
) -> Tuple[str, int]:
    """Remove only the specified redundant `(via ...)` S-expression blocks from `.kicad_pcb`."""
    if not vias_to_remove:
        return kicad_text, 0

    target_uuids = {v.uuid for v in vias_to_remove if v.uuid}
    target_coords = [
        (round(v.x_mm, 3), round(v.y_mm, 3), int(v.net_code))
        for v in vias_to_remove
    ]
    blocks = _iter_top_level_blocks(kicad_text, "via")
    if not blocks:
        return kicad_text, 0

    uuid_pat = re.compile(r'\((?:uuid|tstamp)\s+"?([^"\s)]+)"?\)')
    at_pat = re.compile(r"\(at\s+(-?[0-9]*\.?[0-9]+)\s+(-?[0-9]*\.?[0-9]+)")
    net_pat = re.compile(r"\(net\s+(\d+)")

    out_parts: List[str] = []
    last_idx = 0
    removed = 0
    for start, end, block in blocks:
        remove_this = False
        um = uuid_pat.search(block)
        if um and um.group(1) in target_uuids:
            remove_this = True
        else:
            am = at_pat.search(block)
            nm = net_pat.search(block)
            if am:
                vx = round(float(am.group(1)), 3)
                vy = round(float(am.group(2)), 3)
                vnet = int(nm.group(1)) if nm else 0
                if (vx, vy, vnet) in target_coords:
                    remove_this = True
        if remove_this:
            # Strip trailing whitespace/newline up to next line cleanly
            trail_end = end
            while trail_end < len(kicad_text) and kicad_text[trail_end] in (" ", "\t"):
                trail_end += 1
            if trail_end < len(kicad_text) and kicad_text[trail_end] == "\n":
                trail_end += 1
            out_parts.append(kicad_text[last_idx:start])
            last_idx = trail_end
            removed += 1
    out_parts.append(kicad_text[last_idx:])
    updated = "".join(out_parts)
    if removed > 0:
        PCBParser.from_string(updated, filename="pruned_vias.kicad_pcb")
    return updated, removed
