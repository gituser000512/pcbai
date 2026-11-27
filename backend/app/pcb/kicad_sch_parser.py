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
                result["symbols"].append(
                    {
                        "reference": reference,
                        "value": value,
                        "lib_id": lib_id,
                    }
                )

        elif tag == "label" and len(node) >= 2:
            name = str(node[1])
            if name and name not in result["labels"]:
                result["labels"].append(name)

        elif tag == "global_label" and len(node) >= 2:
            name = str(node[1])
            if name and name not in result["global_labels"]:
                result["global_labels"].append(name)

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

    return {
        "matched_references": matched_references,
        "missing_in_pcb": missing_in_pcb,
        "extra_in_pcb": extra_in_pcb,
        "power_nets": sorted(power_nets),
    }
