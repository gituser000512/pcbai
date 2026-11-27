"""
Specctra SES (Session) to KiCad PCB Importer.

Losslessly imports Freerouting .ses routed tracks and vias into a copy of
the original .kicad_pcb file, preserving the original board as an immutable baseline.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


_TOKEN_RE = re.compile(
    r"""
    \s+                       |  # whitespace
    \(                        |  # open
    \)                        |  # close
    "(?:[^"\\]|\\.)*"         |  # quoted string
    [^\s()"]+                    # bareword
""",
    re.VERBOSE,
)


def _tokenize_ses(text: str) -> List[str]:
    pos = 0
    n = len(text)
    out = []
    for m in _TOKEN_RE.finditer(text):
        pos = m.end()
        tok = m.group(0)
        if tok.isspace():
            continue
        out.append(tok)
    return out


def _parse_ses_tokens(tokens: List[str], i: int = 0) -> Tuple[Any, int]:
    if i >= len(tokens):
        return None, i
    t = tokens[i]
    if t == "(":
        i += 1
        node = []
        while i < len(tokens) and tokens[i] != ")":
            child, i = _parse_ses_tokens(tokens, i)
            if child is not None:
                node.append(child)
        return node, i + 1
    elif t == ")":
        return None, i + 1
    else:
        if t.startswith('"') and t.endswith('"') and len(t) >= 2:
            return t[1:-1], i + 1
        return t, i + 1


def parse_ses(text: str) -> List[Any]:
    tokens = _tokenize_ses(text)
    tree, _ = _parse_ses_tokens(tokens, 0)
    return tree if isinstance(tree, list) else []


def head(node: Any) -> Optional[str]:
    return node[0] if isinstance(node, list) and node and isinstance(node[0], str) else None


def find_child(node: List[Any], name: str) -> Optional[List[Any]]:
    if not isinstance(node, list):
        return None
    for c in node[1:]:
        if isinstance(c, list) and head(c) == name:
            return c
    return None


def find_children(node: List[Any], name: str) -> List[List[Any]]:
    if not isinstance(node, list):
        return []
    return [c for c in node[1:] if isinstance(c, list) and head(c) == name]


def parse_padstack_dimensions(name: str) -> Tuple[float, float]:
    """Extract (diameter_mm, drill_mm) from padstack name e.g. Via[0-1]_600:300_um."""
    m = re.search(r'_(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)_um', name)
    if m:
        return float(m.group(1)) / 1000.0, float(m.group(2)) / 1000.0
    return 0.6, 0.3  # Safe default


def fmt_num(v: float) -> str:
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return s if s else "0"


def fmt_seg(x1: float, y1: float, x2: float, y2: float, width: float, layer: str, net_id: int) -> str:
    return (
        "  (segment\n"
        f"    (start {fmt_num(x1)} {fmt_num(y1)})\n"
        f"    (end {fmt_num(x2)} {fmt_num(y2)})\n"
        f"    (width {fmt_num(width)})\n"
        f'    (layer "{layer}")\n'
        f"    (net {net_id})\n"
        f'    (uuid "{uuid.uuid4()}")\n'
        "  )"
    )


def fmt_via(x: float, y: float, size: float, drill: float, layer_a: str, layer_b: str, net_id: int) -> str:
    return (
        "  (via\n"
        f"    (at {fmt_num(x)} {fmt_num(y)})\n"
        f"    (size {fmt_num(size)})\n"
        f"    (drill {fmt_num(drill)})\n"
        f'    (layers "{layer_a}" "{layer_b}")\n'
        f"    (net {net_id})\n"
        f'    (uuid "{uuid.uuid4()}")\n'
        "  )"
    )


class SESImporter:
    """Imports Specctra SES routes into a KiCad PCB file."""

    @classmethod
    def import_ses(
        cls,
        ses_path: str | Path,
        base_pcb_path: str | Path,
        output_pcb_path: str | Path,
    ) -> Dict[str, Any]:
        ses_file = Path(ses_path)
        base_file = Path(base_pcb_path)
        out_file = Path(output_pcb_path)

        ses_text = ses_file.read_text(encoding="utf-8", errors="replace")
        base_text = base_file.read_text(encoding="utf-8", errors="replace")

        # Map net names to net IDs from base PCB
        net_map: Dict[str, int] = {}
        for m in re.finditer(r'\(net\s+(\d+)\s+"((?:[^"\\]|\\.)*)"\)', base_text):
            nid = int(m.group(1))
            nname = m.group(2)
            if nname:
                net_map[nname] = nid

        # Parse SES tree
        tree = parse_ses(ses_text)
        if head(tree) != "session":
            raise ValueError(f"File {ses_path} is not a valid Specctra session file")

        routes = find_child(tree, "routes")
        if not routes:
            raise ValueError("No (routes) section found in SES file")

        # Resolution: default (resolution um 10) => unit = 0.1 um = 1e-4 mm
        ses_unit_mm = 0.0001
        res_node = find_child(routes, "resolution")
        if res_node and len(res_node) >= 3:
            unit = res_node[1]
            val = float(res_node[2])
            if unit == "um":
                ses_unit_mm = (1.0 / val) / 1000.0
            elif unit == "mm":
                ses_unit_mm = 1.0 / val

        network_out = find_child(routes, "network_out")
        if not network_out:
            raise ValueError("No (network_out) section found in SES file")

        out_blocks: List[str] = []
        track_count = 0
        via_count = 0
        total_track_length = 0.0

        for net_node in find_children(network_out, "net"):
            if len(net_node) < 2:
                continue
            net_name = str(net_node[1])
            net_id = net_map.get(net_name, 0)
            if net_id == 0:
                # Try finding in map ignoring case/quotes
                for k, v in net_map.items():
                    if k.strip('"').lower() == net_name.strip('"').lower():
                        net_id = v
                        break

            # Parse wires
            for wire in find_children(net_node, "wire"):
                path_node = find_child(wire, "path")
                if not path_node or len(path_node) < 5:
                    continue

                layer = str(path_node[1])
                width_units = float(path_node[2])
                width_mm = width_units * ses_unit_mm

                coords = [float(c) for c in path_node[3:]]
                if len(coords) % 2 != 0 or len(coords) < 4:
                    continue

                pts = list(zip(coords[0::2], coords[1::2]))
                for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:]):
                    x1 = xa * ses_unit_mm
                    y1 = -ya * ses_unit_mm  # Invert Y back to KiCad
                    x2 = xb * ses_unit_mm
                    y2 = -yb * ses_unit_mm

                    seg_len = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
                    if seg_len < 1e-6:
                        continue

                    out_blocks.append(fmt_seg(x1, y1, x2, y2, width_mm, layer, net_id))
                    track_count += 1
                    total_track_length += seg_len

            # Parse vias
            for via_node in find_children(net_node, "via"):
                if len(via_node) < 4:
                    continue
                ps_name = str(via_node[1])
                vx_units = float(via_node[2])
                vy_units = float(via_node[3])
                dia, drill = parse_padstack_dimensions(ps_name)

                vx = vx_units * ses_unit_mm
                vy = -vy_units * ses_unit_mm
                out_blocks.append(fmt_via(vx, vy, dia, drill, "F.Cu", "B.Cu", net_id))
                via_count += 1

        # Injection into copy of base PCB
        rstripped = base_text.rstrip()
        if not rstripped.endswith(")"):
            raise ValueError(f"Base PCB file {base_file} does not end with closing parenthesis")

        body = rstripped[:-1].rstrip()
        injected_pcb = body + "\n\n" + "\n".join(out_blocks) + "\n)\n"

        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(injected_pcb, encoding="utf-8")

        return {
            "output_file": str(out_file),
            "tracks_written": track_count,
            "vias_written": via_count,
            "total_track_length_mm": round(total_track_length, 3),
            "nets_routed": len(find_children(network_out, "net")),
        }
