"""Authoritative engineering rule resolution for differential pairs, decoupling, and unified rules."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.rules.manager import EngineeringRule, RuleManager

_DIFF_PAIR_RE = re.compile(r"^(.+?)(_P|_N|\+|-|DP|DM)$", re.IGNORECASE)
_CAP_VAL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(pf|nf|uf|µf|mf|f)\b", re.IGNORECASE)


def _parse_capacitance_nf(value: Optional[str]) -> Optional[float]:
    """Parse capacitor value string (e.g. '100n', '0.1uF', '10u') into nanofarads."""
    if not value:
        return None
    m = _CAP_VAL_RE.search(value.strip())
    if not m:
        # Handle shorthand like '100n' or '10u' without trailing 'F'
        m2 = re.search(r"(\d+(?:\.\d+)?)\s*(p|n|u|µ|m)\b", value.strip(), re.IGNORECASE)
        if not m2:
            return None
        num = float(m2.group(1))
        unit = m2.group(2).lower()
    else:
        num = float(m.group(1))
        unit = m.group(2).lower()[0]
    scale = {"p": 1e-3, "n": 1.0, "u": 1e3, "µ": 1e3, "m": 1e6, "f": 1e9}.get(unit)
    return num * scale if scale is not None else None


def is_ground_net(net_name: Optional[str]) -> bool:
    if not net_name:
        return False
    upper = net_name.strip().upper()
    return upper in {"GND", "AGND", "DGND", "PGND", "VSS", "AVSS", "DVSS", "GNDA", "GNDD"} or upper.startswith("GND")


def is_power_net(net_name: Optional[str], setup_cfg: Any = None) -> bool:
    if not net_name or is_ground_net(net_name):
        return False
    if setup_cfg and getattr(setup_cfg, "net_types", None):
        nt = (setup_cfg.net_types.get(net_name) or "").lower()
        if nt in {"power", "pwr", "supply"}:
            return True
    upper = net_name.strip().upper()
    return (
        upper.startswith("+")
        or upper.startswith("VCC")
        or upper.startswith("VDD")
        or upper.startswith("VBUS")
        or upper.startswith("AVDD")
        or upper.startswith("DVDD")
        or upper in {"3V3", "5V", "1V8", "2V5", "12V", "VIN", "VOUT"}
    )


def resolve_differential_pairs(board: Any, setup_cfg: Any = None) -> List[Dict[str, Any]]:
    """Resolve differential pairs from setup_cfg first, falling back to net-name polarity inference."""
    net_pins: Dict[str, int] = {}
    for fp in getattr(board, "footprints", None) or []:
        for p in getattr(fp, "pads", None) or []:
            nn = getattr(p, "net_name", None)
            if nn:
                net_pins[nn] = net_pins.get(nn, 0) + 1

    pairs: List[Dict[str, Any]] = []
    configured = getattr(setup_cfg, "differential_pairs", None) if setup_cfg else None
    if isinstance(configured, list) and configured:
        for dp in configured:
            pos = dp.get("pos_net") if isinstance(dp, dict) else getattr(dp, "pos_net", None)
            neg = dp.get("neg_net") if isinstance(dp, dict) else getattr(dp, "neg_net", None)
            name = (dp.get("name") if isinstance(dp, dict) else getattr(dp, "name", None)) or pos
            if pos and neg:
                pairs.append({
                    "name": name,
                    "pos_net": pos,
                    "neg_net": neg,
                    "pin_count": net_pins.get(pos, 0) + net_pins.get(neg, 0),
                    "source": "configured",
                })
        if pairs:
            return pairs

    by_base: Dict[str, Dict[str, str]] = {}
    for nn in net_pins:
        m = _DIFF_PAIR_RE.match(nn)
        if not m:
            continue
        base, suf = m.group(1), m.group(2).upper()
        entry = by_base.setdefault(base, {})
        if suf in {"_P", "+", "DP"}:
            entry["pos"] = nn
        else:
            entry["neg"] = nn

    for name, entry in by_base.items():
        if "pos" in entry and "neg" in entry:
            pairs.append({
                "name": name,
                "pos_net": entry["pos"],
                "neg_net": entry["neg"],
                "pin_count": net_pins.get(entry["pos"], 0) + net_pins.get(entry["neg"], 0),
                "source": "inferred",
            })
    return pairs


def _fp_ref(fp: Any) -> str:
    return (getattr(fp, "ref", None) or getattr(fp, "reference", None) or "").strip()


def _pad_xy(pad: Any) -> tuple[float, float]:
    if hasattr(pad, "x_mm") and hasattr(pad, "y_mm"):
        return float(pad.x_mm), float(pad.y_mm)
    pos = getattr(pad, "pos", None)
    if pos is not None:
        return float(getattr(pos, "x", 0.0)), float(getattr(pos, "y", 0.0))
    return float(getattr(pad, "x", 0.0)), float(getattr(pad, "y", 0.0))


def _pad_id(pad: Any) -> str:
    return str(
        getattr(pad, "pad_id", None)
        or getattr(pad, "number", None)
        or getattr(pad, "id", None)
        or getattr(pad, "pin", None)
        or ""
    )


def resolve_decoupling_pairs(
    board: Any,
    setup_cfg: Any = None,
    rule_manager: Optional[RuleManager] = None,
    max_search_dist_mm: float = 15.0,
) -> List[Dict[str, Any]]:
    """Resolve decoupling capacitor-to-IC power pin relationships.

    - Preserves explicit user/configured decoupling rules from RuleManager.
    - Infers 2-pad capacitors bridging ground + power to the nearest multi-pin IC on the same power net.
    - Excludes relationships explicitly REJECTED in RuleManager.
    """
    footprints = getattr(board, "footprints", None) or []
    if not footprints:
        return []

    rejected_ids = set()
    explicit_rules: List[EngineeringRule] = []
    if rule_manager is not None:
        for r in rule_manager.list_rules():
            if r.category == "decoupling":
                if r.approval_status == "REJECTED":
                    rejected_ids.add(r.rule_id)
                elif r.source_type in ("user", "imported") and r.approval_status in ("APPROVED", "MODIFIED"):
                    explicit_rules.append(r)

    fp_by_ref = {_fp_ref(fp): fp for fp in footprints if _fp_ref(fp)}
    results: List[Dict[str, Any]] = []
    seen_caps = set()

    # 1. Explicit user/configured rules
    for r in explicit_rules:
        meta = r.metadata or {}
        cap_ref = meta.get("cap_ref")
        ic_ref = meta.get("ic_ref")
        cap_fp = fp_by_ref.get(cap_ref or "")
        ic_fp = fp_by_ref.get(ic_ref or "")
        if not cap_fp or not ic_fp:
            continue
        cap_pad = next((p for p in cap_fp.pads if str(p.id) == str(meta.get("cap_pad_id", ""))), None)
        ic_pad = next((p for p in ic_fp.pads if str(p.id) == str(meta.get("ic_pad_id", ""))), None)
        if not cap_pad or not ic_pad:
            continue
        cx, cy = _pad_xy(cap_pad)
        ix, iy = _pad_xy(ic_pad)
        dist = ((ix - cx) ** 2 + (iy - cy) ** 2) ** 0.5
        seen_caps.add(cap_ref)
        results.append({
            "rule_id": r.rule_id,
            "cap_ref": cap_ref,
            "cap_pad_id": str(cap_pad.id),
            "cap_gnd_pad_id": meta.get("cap_gnd_pad_id"),
            "cap_pos": {"x": cx, "y": cy},
            "ic_ref": ic_ref,
            "ic_pad_id": str(ic_pad.id),
            "ic_pos": {"x": ix, "y": iy},
            "power_net": cap_pad.net_name or meta.get("power_net", ""),
            "gnd_net": meta.get("gnd_net", "GND"),
            "net_id": getattr(cap_pad, "net_id", None),
            "distance_mm": round(dist, 3),
            "source": "configured",
            "status": r.approval_status,
        })

    # 2. Inferred proximity-based suggestions
    ics = [fp for fp in footprints if len(getattr(fp, "pads", None) or []) >= 3 and not _fp_ref(fp).upper().startswith("J")]
    if not ics:
        return results

    for fp in footprints:
        ref = _fp_ref(fp)
        if not ref or ref in seen_caps:
            continue
        pads = getattr(fp, "pads", None) or []
        if not ref.upper().startswith("C") or len(pads) != 2:
            continue

        gnd_pad = next((p for p in pads if is_ground_net(getattr(p, "net_name", None))), None)
        pwr_pad = next((p for p in pads if is_power_net(getattr(p, "net_name", None), setup_cfg)), None)
        if not gnd_pad or not pwr_pad:
            continue

        pwr_net = pwr_pad.net_name
        best_ic = None
        best_ic_pad = None
        best_dist = float("inf")

        px, py = _pad_xy(pwr_pad)
        for ic in ics:
            for ic_pad in getattr(ic, "pads", None) or []:
                if getattr(ic_pad, "net_name", None) != pwr_net:
                    continue
                ix, iy = _pad_xy(ic_pad)
                dist = ((ix - px) ** 2 + (iy - py) ** 2) ** 0.5
                if dist <= max_search_dist_mm and dist < best_dist:
                    best_dist = dist
                    best_ic = ic
                    best_ic_pad = ic_pad

        if best_ic is not None and best_ic_pad is not None:
            ic_ref = _fp_ref(best_ic)
            ic_pid = _pad_id(best_ic_pad)
            rule_id = f"inferred_decoupling_{ref}_{ic_ref}_{ic_pid}"
            if rule_id in rejected_ids:
                continue
            status = "PROPOSED"
            if rule_manager is not None:
                existing = rule_manager._rules.get(rule_id)
                if existing is not None:
                    status = existing.approval_status
            cap_val = getattr(fp, "value", "") or ""
            cap_nf = _parse_capacitance_nf(cap_val)
            if cap_nf is not None and cap_nf <= 0.5:
                # RF/crystal/snubber pF-range capacitor, skip as power decoupling
                continue
            classification = "bulk_decoupling" if (cap_nf is not None and cap_nf > 2200.0) else "local_decoupling"
            confidence = 0.85 if classification == "local_decoupling" and best_dist <= 5.0 else 0.65 if classification == "local_decoupling" else 0.5
            evidence = [
                f"2-pad capacitor {ref} bridging {pwr_net} and {gnd_pad.net_name}",
                f"nearest IC power pin {ic_ref}.{ic_pid} at {round(best_dist, 2)} mm",
            ]
            if cap_nf is not None:
                evidence.append(f"value {cap_val} ({round(cap_nf, 2)} nF) -> {classification}")
            bix, biy = _pad_xy(best_ic_pad)
            results.append({
                "rule_id": rule_id,
                "cap_ref": ref,
                "cap_pad_id": _pad_id(pwr_pad),
                "cap_gnd_pad_id": _pad_id(gnd_pad),
                "cap_pos": {"x": px, "y": py},
                "ic_ref": ic_ref,
                "ic_pad_id": ic_pid,
                "ic_pos": {"x": bix, "y": biy},
                "power_net": pwr_net,
                "gnd_net": gnd_pad.net_name,
                "net_id": getattr(pwr_pad, "net_id", None),
                "distance_mm": round(best_dist, 3),
                "classification": classification,
                "confidence": confidence,
                "evidence": evidence,
                "source": "inferred",
                "status": status,
            })

    return results


def sync_unified_rules(board: Any, setup_cfg: Any, mgr: RuleManager) -> None:
    """Populate RuleManager with imported mandatory rules and inferred suggestions without overwriting user decisions."""
    def _add_if_absent(rule: EngineeringRule) -> None:
        if rule.rule_id not in mgr._rules:
            mgr.add_rule(rule)

    if setup_cfg is not None:
        _add_if_absent(EngineeringRule(
            rule_id="imported_clearance_global",
            category="clearance",
            description=f"Minimum clearance {setup_cfg.clearance_mm} mm",
            source_type="imported",
            threshold=setup_cfg.clearance_mm,
            unit="mm",
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
            scope="global",
        ))
        _add_if_absent(EngineeringRule(
            rule_id="imported_track_width_global",
            category="track_width",
            description=f"Default track width {setup_cfg.track_width_mm} mm",
            source_type="imported",
            threshold=setup_cfg.track_width_mm,
            unit="mm",
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
            scope="global",
        ))
        _add_if_absent(EngineeringRule(
            rule_id="imported_via_diameter_global",
            category="via_diameter",
            description=f"Default via diameter {setup_cfg.via_diameter_mm} mm",
            source_type="imported",
            threshold=setup_cfg.via_diameter_mm,
            unit="mm",
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
            scope="global",
        ))
        _add_if_absent(EngineeringRule(
            rule_id="imported_via_drill_global",
            category="via_drill",
            description=f"Default via drill {setup_cfg.via_drill_mm} mm",
            source_type="imported",
            threshold=setup_cfg.via_drill_mm,
            unit="mm",
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
            scope="global",
        ))

    for dp in resolve_differential_pairs(board, setup_cfg):
        is_cfg = dp["source"] == "configured"
        _add_if_absent(EngineeringRule(
            rule_id=f"{dp['source']}_diff_pair_{dp['name']}",
            category="diff_pair",
            description=f"Differential pair {dp['name']} ({dp['pos_net']} / {dp['neg_net']})",
            source_type="imported" if is_cfg else "inferred",
            target_nets=[dp["pos_net"], dp["neg_net"]],
            approval_status="APPROVED" if is_cfg else "PROPOSED",
            enforcement_status="MANDATORY" if is_cfg else "ADVISORY",
            scope="net_pair",
            metadata=dp,
        ))

    for dec in resolve_decoupling_pairs(board, setup_cfg, mgr):
        is_cfg = dec["source"] == "configured"
        _add_if_absent(EngineeringRule(
            rule_id=dec["rule_id"],
            category="decoupling",
            description=f"Decoupling {dec['cap_ref']} ({dec['power_net']}) -> {dec['ic_ref']}.{dec['ic_pad_id']} ({dec['distance_mm']} mm)",
            source_type="user" if is_cfg else "inferred",
            target_nets=[dec["power_net"]],
            threshold=dec["distance_mm"],
            unit="mm",
            approval_status="APPROVED" if is_cfg else "PROPOSED",
            enforcement_status="MANDATORY" if is_cfg else "ADVISORY",
            scope="component_pin",
            metadata=dec,
        ))
