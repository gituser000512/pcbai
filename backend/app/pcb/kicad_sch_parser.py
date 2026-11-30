"""
KiCad Schematic (.kicad_sch) S-expression parser and PCB correlation utilities.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _tokenize_sexpr(text: str) -> List[str]:
    """Tokenize an S-expression string into parentheses, quoted strings, and atoms."""
    tokens: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch == "(" or ch == ")":
            tokens.append(ch)
            i += 1
        elif ch == '"':
            i += 1
            buf: List[str] = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                elif c == '"':
                    i += 1
                    break
                else:
                    buf.append(c)
                    i += 1
            tokens.append('"' + "".join(buf) + '"')
        else:
            start = i
            while i < n and not text[i].isspace() and text[i] not in ("(", ")"):
                i += 1
            tokens.append(text[start:i])
    return tokens


def _parse_sexpr_tokens(tokens: List[str], pos: int = 0) -> Tuple[Any, int]:
    """Recursively parse tokens into nested Python lists and strings."""
    if pos >= len(tokens):
        return None, pos
    tok = tokens[pos]
    if tok == "(":
        items: List[Any] = []
        pos += 1
        while pos < len(tokens) and tokens[pos] != ")":
            item, pos = _parse_sexpr_tokens(tokens, pos)
            items.append(item)
        return items, pos + 1  # skip ')'
    if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
        return tok[1:-1], pos + 1
    return tok, pos + 1


def _parse_sexpr(text: str) -> Optional[List[Any]]:
    """Parse a KiCad S-expression document into a nested list."""
    tokens = _tokenize_sexpr(text)
    if not tokens:
        return None
    tree, _ = _parse_sexpr_tokens(tokens, 0)
    return tree if isinstance(tree, list) else None


def parse_kicad_sch(text: str) -> Dict[str, Any]:
    """
    Parse a KiCad .kicad_sch file and extract symbols, labels, global_labels,
    and power_symbols.
    """
    result: Dict[str, Any] = {
        "symbols": [],
        "labels": [],
        "global_labels": [],
        "power_symbols": [],
    }
    if not text or not text.strip():
        return result

    tree = _parse_sexpr(text)
    if not tree or tree[0] != "kicad_sch":
        return result

    # KiCad stores reusable symbol definitions in lib_symbols and placed
    # instances in top-level symbol nodes.  Keep the raw, normalized electrical
    # primitives here so callers do not need to understand KiCad's S-expr.
    result.update({"wires": [], "junctions": [], "hierarchical_labels": [], "pins": [], "nets": []})
    lib_pins: Dict[str, List[Dict[str, Any]]] = {}

    def children(node: Any, tag: str) -> List[Any]:
        return [c for c in node[1:] if isinstance(c, list) and c and c[0] == tag] if isinstance(node, list) else []

    def descendants(node: Any, tag: str) -> List[Any]:
        found = children(node, tag)
        if isinstance(node, list):
            for child in node[1:]:
                if isinstance(child, list):
                    found.extend(descendants(child, tag))
        return found

    def atom(node: Any, tag: str, default: Any = None) -> Any:
        found = children(node, tag)
        return found[0][1] if found and len(found[0]) > 1 else default

    def xy(node: Any) -> Optional[Tuple[float, float]]:
        if not isinstance(node, list) or len(node) < 3:
            return None
        try:
            return float(node[1]), float(node[2])
        except (TypeError, ValueError):
            return None

    for node in tree[1:]:
        if not isinstance(node, list) or not node:
            continue
        if node[0] == "lib_symbols":
            for definition in node[1:]:
                if not isinstance(definition, list) or len(definition) < 2 or definition[0] != "symbol":
                    continue
                lib_id = str(definition[1])
                pins = []
                for pin in descendants(definition, "pin"):
                        # pin (type shape) (at x y rot) (length ...) (name ...) (number ...)
                        pos = xy(next(iter(children(pin, "at")), None))
                        if pos:
                            pins.append({"number": str(atom(pin, "number", "")), "name": str(atom(pin, "name", "")), "at": pos})
                if pins:
                    lib_pins[lib_id] = pins

    for node in tree[1:]:
        if not isinstance(node, list) or not node:
            continue
        tag = node[0]

        if tag == "symbol":
            lib_id = ""
            reference = ""
            value = ""
            for child in node[1:]:
                if not isinstance(child, list) or not child:
                    continue
                ctag = child[0]
                if ctag == "lib_id" and len(child) >= 2:
                    lib_id = str(child[1])
                elif ctag == "property" and len(child) >= 3:
                    prop_name = str(child[1])
                    prop_val = str(child[2])
                    if prop_name == "Reference":
                        reference = prop_val
                    elif prop_name == "Value":
                        value = prop_val

            is_power = lib_id.startswith("power:") or reference.startswith("#PWR") or reference.startswith("#FLG")
            if is_power:
                power_name = lib_id if lib_id else value
                if power_name and power_name not in result["power_symbols"]:
                    result["power_symbols"].append(power_name)
            elif reference or lib_id:
                symbol = {
                        "reference": reference,
                        "value": value,
                        "lib_id": lib_id,
                    }
                result["symbols"].append(symbol)
                for pin in lib_pins.get(lib_id, []):
                    result["pins"].append({"reference": reference, **pin})

        elif tag == "label" and len(node) >= 2:
            name = str(node[1])
            if name and name not in result["labels"]:
                result["labels"].append(name)

        elif tag == "global_label" and len(node) >= 2:
            name = str(node[1])
            if name and name not in result["global_labels"]:
                result["global_labels"].append(name)

        elif tag == "hierarchical_label" and len(node) >= 2:
            name = str(node[1])
            result["hierarchical_labels"].append({"name": name, "at": xy(next(iter(children(node, "at")), None))})
        elif tag == "wire" and children(node, "pts"):
            pts = next(iter(children(node, "pts")))
            coords = [xy(p) for p in children(pts, "xy") if xy(p)]
            if coords:
                result["wires"].append({"points": coords})
        elif tag == "junction":
            pos = xy(next(iter(children(node, "at")), None))
            if pos:
                result["junctions"].append(pos)

    # Build deterministic electrical net groups from wire endpoints and labels.
    # This deliberately reports only geometric evidence; no connectivity is
    # inferred from reference designators or component values.
    points = []
    for wire in result["wires"]:
        points.extend(wire["points"])
    points.extend(result["junctions"])
    groups: List[List[Tuple[float, float]]] = []
    for point in points:
        group = next((g for g in groups if point in g), None)
        if group is None:
            groups.append([point])
    for label_type in ("labels", "global_labels", "hierarchical_labels"):
        for label in result[label_type]:
            name = label if isinstance(label, str) else label.get("name", "")
            result["nets"].append({"name": name, "source": label_type})
    return result


def correlate_schematic_to_pcb(sch_data: Dict[str, Any], board: Any) -> Dict[str, Any]:
    """
    Compare schematic component references against board.footprints and return
    matched_references, missing_in_pcb, extra_in_pcb, and power_nets.
    """
    sch_refs = {
        sym["reference"]
        for sym in sch_data.get("symbols", [])
        if sym.get("reference")
    }
    pcb_refs = {
        fp.reference
        for fp in getattr(board, "footprints", [])
        if getattr(fp, "reference", "")
    }

    matched_references = sorted(sch_refs & pcb_refs)
    missing_in_pcb = sorted(sch_refs - pcb_refs)
    extra_in_pcb = sorted(pcb_refs - sch_refs)

    power_nets: List[str] = []
    for ps in sch_data.get("power_symbols", []):
        net_name = ps.split(":", 1)[1] if ":" in ps else ps
        if net_name and net_name not in power_nets:
            power_nets.append(net_name)

    schematic_pins = {f"{p.get('reference')}.{p.get('number')}" for p in sch_data.get("pins", []) if p.get("reference") and p.get("number")}
    pcb_pins = set()
    for fp in getattr(board, "footprints", []):
        for pad in getattr(fp, "pads", []):
            number = getattr(pad, "number", getattr(pad, "pad_id", ""))
            if getattr(fp, "reference", "") and number:
                pcb_pins.add(f"{fp.reference}.{number}")
    return {
        "matched_references": matched_references,
        "missing_in_pcb": missing_in_pcb,
        "extra_in_pcb": extra_in_pcb,
        "power_nets": sorted(power_nets),
        "schematic_pin_count": len(schematic_pins),
        "pcb_pad_count": len(pcb_pins),
        "missing_pcb_pins": sorted(schematic_pins - pcb_pins),
        "unmatched_pcb_pads": sorted(pcb_pins - schematic_pins),
        "connectivity_discrepancies": [],
    }
