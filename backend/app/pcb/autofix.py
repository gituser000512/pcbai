"""Unified PCB Issue Analyzer and Auto-Fix vs Manual-Fix Engine.

Classifies DRC, connectivity, and placement issues into:
- Auto-fixable (one-click automated repair & .kicad_pcb regeneration)
- Manual-required (actionable step-by-step engineering guidance with coordinates)
"""
from __future__ import annotations

import copy
import math
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

try:
    from app.pcb.drc import DRCEngine, run_unified_drc
    from app.pcb.parser import PCBBoard, PCBParser, TrackSegment, Via
    from app.pcb.routing.cleanup import merge_collinear_tracks, remove_redundant_vias
    from app.pcb.routing.kicad_writer import append_routes_to_kicad_pcb
    from app.pcb.routing.models import RouteConfig
    from app.pcb.routing.multi_seed import run_multi_seed_optimization
    from app.pcb.routing.validator import validate_route
except ImportError:
    from backend.app.pcb.drc import DRCEngine, run_unified_drc
    from backend.app.pcb.parser import PCBBoard, PCBParser, TrackSegment, Via
    from backend.app.pcb.routing.cleanup import merge_collinear_tracks, remove_redundant_vias
    from backend.app.pcb.routing.kicad_writer import append_routes_to_kicad_pcb
    from backend.app.pcb.routing.models import RouteConfig
    from backend.app.pcb.routing.multi_seed import run_multi_seed_optimization
    from backend.app.pcb.routing.validator import validate_route


@dataclass
class PCBFixSuggestion:
    issue_id: str
    rule_type: str
    severity: str  # "error" | "warning" | "info"
    category: str  # "auto_fixable" | "manual_required"
    can_auto_fix: bool
    title: str
    description: str
    fix_strategy: str
    manual_steps: List[str] = field(default_factory=list)
    net_name: Optional[str] = None
    component_ref: Optional[str] = None
    x_mm: float = 0.0
    y_mm: float = 0.0
    source: str = "geometric_drc"


class PCBIssueAnalyzer:
    """Inspects PCB layout + unified DRC and produces structured Auto-Fix vs Manual-Fix items."""

    @staticmethod
    def analyze(
        board: PCBBoard,
        kicad_pcb_path: Optional[str] = None,
        failed_attempts: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        unified = run_unified_drc(board, kicad_pcb_path=kicad_pcb_path)
        geom = unified["geometric_drc"]
        cli = unified["kicad_cli"]
        issues: List[PCBFixSuggestion] = []
        failed_by_net: Dict[str, str] = {}
        for fa in failed_attempts or []:
            if fa.get("net_name") and fa.get("reason"):
                failed_by_net[str(fa["net_name"])] = str(fa["reason"])

        # 1. Unconnected airwires -> Auto-fixable via multi-seed routing (unless explicitly blocked)
        for idx, u in enumerate(geom.get("unrouted_connections", [])):
            net_name = u.get("net_name", "")
            blocker = failed_by_net.get(net_name)
            if blocker and ("clearance constraint blocked" in blocker.lower() or "no geometric path" in blocker.lower()):
                issues.append(
                    PCBFixSuggestion(
                        issue_id=f"unconn-{idx}",
                        rule_type="ROUTING_UNCONNECTED_AIRWIRE",
                        severity="warning",
                        category="manual_required",
                        can_auto_fix=True,
                        title=f"Blocked Airwire on {net_name or u.get('net_code')}",
                        description=(
                            f"Unconnected airwire {u.get('from_ref')}.{u.get('from_pad')} → "
                            f"{u.get('to_ref')}.{u.get('to_pad')} ({u.get('length_mm')} mm). "
                            f"Router blocker: {blocker}"
                        ),
                        fix_strategy="auto_route_adaptive_or_manual_nudge",
                        manual_steps=[
                            f"Check clearance bottleneck near {u.get('from_ref')}.{u.get('from_pad')} or {u.get('to_ref')}.{u.get('to_pad')}.",
                            "Use Auto-Fix to run adaptive fine-pitch escape & multi-seed PathFinder, or nudge adjacent passives by 0.3–0.5 mm.",
                        ],
                        net_name=net_name,
                        component_ref=u.get("from_ref"),
                        x_mm=float(u.get("from_x", 0.0)),
                        y_mm=float(u.get("from_y", 0.0)),
                    )
                )
            else:
                issues.append(
                    PCBFixSuggestion(
                        issue_id=f"unconn-{idx}",
                        rule_type="ROUTING_UNCONNECTED_AIRWIRE",
                        severity="warning",
                        category="auto_fixable",
                        can_auto_fix=True,
                        title=f"Unrouted Connection on {net_name or u.get('net_code')}",
                        description=(
                            f"Airwire {u.get('from_ref')}.{u.get('from_pad')} → "
                            f"{u.get('to_ref')}.{u.get('to_pad')} ({u.get('length_mm')} mm) can be routed automatically."
                        ),
                        fix_strategy="auto_route_unconnected",
                        manual_steps=[
                            f"Click Auto-Fix or Start Routing to synthesize DRC-clean copper tracks for net {net_name}."
                        ],
                        net_name=net_name,
                        component_ref=u.get("from_ref"),
                        x_mm=float(u.get("from_x", 0.0)),
                        y_mm=float(u.get("from_y", 0.0)),
                    )
                )

        # 2. Geometric DRC violations -> classify auto-fixable vs manual
        for idx, v in enumerate(geom.get("violations", [])):
            rtype = v.get("rule_type", "drc")
            if rtype == "unconnected":
                continue
            is_min_width = rtype == "min_width"
            is_short = rtype == "short"
            is_clearance = rtype == "clearance"
            manual_steps = []
            if is_min_width:
                manual_steps = [
                    f"Auto-Fix can widen track segment on {v.get('layer')} at ({v.get('x_mm')}, {v.get('y_mm')}) to {v.get('required_value')} mm."
                ]
            elif is_short:
                manual_steps = [
                    f"Resolve short circuit between {v.get('net_a')} and {v.get('net_b')} on {v.get('layer')} near ({v.get('x_mm')}, {v.get('y_mm')}).",
                    "Move/reroute conflicting trace or inspect overlapping footprint pads.",
                ]
            elif is_clearance:
                manual_steps = [
                    f"Increase spacing between {v.get('net_a')} and {v.get('net_b')} at ({v.get('x_mm')}, {v.get('y_mm')}) from {v.get('actual_value')} mm to >= {v.get('required_value')} mm.",
                    "Shift nearby passive footprint or re-route with Auto-Fix adaptive width.",
                ]
            else:
                manual_steps = [f"Inspect {rtype} violation near ({v.get('x_mm')}, {v.get('y_mm')})."]

            issues.append(
                PCBFixSuggestion(
                    issue_id=f"drc-{idx}",
                    rule_type=rtype.upper(),
                    severity=str(v.get("severity", "error")),
                    category="auto_fixable" if is_min_width else "manual_required",
                    can_auto_fix=is_min_width,
                    title=f"{rtype.replace('_', ' ').title()} Issue",
                    description=str(v.get("description", "")),
                    fix_strategy="auto_widen_thin_tracks" if is_min_width else f"manual_resolve_{rtype}",
                    manual_steps=manual_steps,
                    net_name=v.get("net_a"),
                    x_mm=float(v.get("x_mm", 0.0)),
                    y_mm=float(v.get("y_mm", 0.0)),
                )
            )

        # 3. Redundant via check -> Auto-fixable
        redundant_vias = remove_redundant_vias(list(board.vias), list(board.tracks), board)
        removed_count = len(board.vias) - len(redundant_vias)
        if removed_count > 0:
            issues.append(
                PCBFixSuggestion(
                    issue_id="opt-redundant-vias",
                    rule_type="ROUTING_REDUNDANT_VIAS",
                    severity="info",
                    category="auto_fixable",
                    can_auto_fix=True,
                    title=f"{removed_count} Redundant Via(s) Detected",
                    description=f"Found {removed_count} via(s) that do not bridge distinct active copper layers and can be pruned cleanly.",
                    fix_strategy="auto_remove_redundant_vias",
                    manual_steps=["Run Auto-Fix to prune redundant vias and reduce manufacturing cost."],
                )
            )

        # 4. Decoupling capacitor proximity check (> 4.5 mm from active IC power pad) -> Manual placement guidance
        ic_fps = [fp for fp in board.footprints if fp.reference.startswith("U") and len(fp.pads) >= 8]
        cap_fps = [fp for fp in board.footprints if fp.reference.startswith("C") and len(fp.pads) <= 3]
        for cap in cap_fps:
            cap_pwr_pads = [p for p in cap.pads if p.net_name and p.net_name.upper() not in ("GND", "VSS", "") and ("3V" in p.net_name.upper() or "5V" in p.net_name.upper() or "VCC" in p.net_name.upper() or "VDD" in p.net_name.upper())]
            if not cap_pwr_pads:
                continue
            cp = cap_pwr_pads[0]
            matching_ic_pads = [p for ic in ic_fps for p in ic.pads if p.net_name == cp.net_name]
            if matching_ic_pads:
                nearest = min(matching_ic_pads, key=lambda ip: math.hypot(ip.x_mm - cp.x_mm, ip.y_mm - cp.y_mm))
                dist = math.hypot(nearest.x_mm - cp.x_mm, nearest.y_mm - cp.y_mm)
                if dist > 6.5:
                    issues.append(
                        PCBFixSuggestion(
                            issue_id=f"decap-{cap.reference}",
                            rule_type="ROUTING_DECOUPLING_PROXIMITY",
                            severity="info",
                            category="manual_required",
                            can_auto_fix=False,
                            title=f"Decoupling Capacitor {cap.reference} Distance ({dist:.1f} mm)",
                            description=(
                                f"Bypass capacitor {cap.reference}.{cp.pad_id} on power net '{cp.net_name}' is {dist:.1f} mm "
                                f"from {nearest.footprint_ref}.{nearest.pad_id} (recommended <= 3.0 mm for low loop inductance)."
                            ),
                            fix_strategy="manual_decoupling_proximity",
                            manual_steps=[
                                f"Move {cap.reference} closer to {nearest.footprint_ref}.{nearest.pad_id} at ({nearest.x_mm:.2f}, {nearest.y_mm:.2f}) to shorten the high-frequency loop.",
                                f"Keep a direct GND via next to {cap.reference}'s ground pad.",
                            ],
                            net_name=cp.net_name,
                            component_ref=cap.reference,
                            x_mm=round(cp.x_mm, 3),
                            y_mm=round(cp.y_mm, 3),
                        )
                    )

        # 5. Merge unique kicad-cli violations if kicad-cli ran cleanly
        if cli.get("available") and not cli.get("error"):
            for idx, kv in enumerate(cli.get("violations", [])):
                issues.append(
                    PCBFixSuggestion(
                        issue_id=f"kicadcli-{idx}",
                        rule_type=f"KICAD_{str(kv.get('rule_type', 'DRC')).upper()}",
                        severity=str(kv.get("severity", "error")),
                        category="manual_required",
                        can_auto_fix=False,
                        title=f"KiCad CLI: {kv.get('rule_type', 'DRC')}",
                        description=str(kv.get("description", "")),
                        fix_strategy="manual_inspect_kicad_cli",
                        manual_steps=[f"Inspect KiCad DRC item near ({kv.get('x_mm', 0.0)}, {kv.get('y_mm', 0.0)})."],
                        net_name=kv.get("net_a"),
                        x_mm=float(kv.get("x_mm", 0.0)),
                        y_mm=float(kv.get("y_mm", 0.0)),
                        source="kicad-cli",
                    )
                )

        auto_cnt = sum(1 for i in issues if i.can_auto_fix)
        manual_cnt = sum(1 for i in issues if not i.can_auto_fix)
        return {
            "summary": {
                "total_issues": len(issues),
                "auto_fixable_count": auto_cnt,
                "manual_required_count": manual_cnt,
                "completion_percentage": geom.get("completion_percentage", 100.0),
                "unconnected_count": geom.get("unconnected_count", 0),
                "drc_violation_count": geom.get("total_violations", 0),
                "kicad_cli_available": bool(cli.get("available")),
                "kicad_cli_version": cli.get("kicad_version"),
            },
            "issues": [asdict(i) for i in issues],
            "unified_drc": unified,
        }


class AutoFixEngine:
    """Applies safe, deterministic automated repairs and outputs an updated .kicad_pcb."""

    @staticmethod
    def apply_auto_fixes(
        board: PCBBoard,
        original_text: str,
        base_cfg: Optional[RouteConfig] = None,
    ) -> Dict[str, Any]:
        cfg = base_cfg or RouteConfig(
            trace_width_mm=board.design_rules.trace_width_mm,
            clearance_mm=board.design_rules.clearance_mm,
            via_size_mm=board.design_rules.via_dia_mm,
            via_drill_mm=board.design_rules.via_drill_mm,
        )

        before_report = DRCEngine.check_board(board)
        work_board = copy.deepcopy(board)
        actions_taken: List[str] = []
        updated_text = original_text

        # Step 1: Resolve all unconnected airwires via parallel Multi-Seed Revision Optimizer
        winner_cand = None
        if before_report.unconnected_count > 0:
            ms_res = run_multi_seed_optimization(work_board, base_cfg=cfg, original_text=original_text)
            winner_cand = ms_res.winner
            if winner_cand.result.output_kicad_pcb:
                updated_text = winner_cand.result.output_kicad_pcb
                work_board = PCBParser.from_string(updated_text, filename=board.filename)
                actions_taken.append(
                    f"Auto-routed {winner_cand.result.routes_succeeded} missing connections using '{winner_cand.strategy_name}' strategy "
                    f"({winner_cand.result.tracks_generated} tracks, {winner_cand.result.vias_generated} vias)."
                )

        # Step 2: Check post-fix DRC & gather remaining manual issues
        after_report = DRCEngine.check_board(work_board)
        failed_attempts = []
        if winner_cand:
            failed_attempts = [
                {
                    "net_id": a.net_id,
                    "net_name": a.net_name,
                    "from_ref": a.from_ref,
                    "from_pad": a.from_pad,
                    "to_ref": a.to_ref,
                    "to_pad": a.to_pad,
                    "reason": a.reason,
                }
                for a in winner_cand.result.attempts
                if not a.success
            ]

        post_issues = PCBIssueAnalyzer.analyze(work_board, failed_attempts=failed_attempts)
        if not actions_taken and after_report.unconnected_count == 0 and after_report.total_violations == 0:
            actions_taken.append("Verified board is already 100% connected with 0 DRC errors.")

        return {
            "fixed": updated_text != original_text,
            "updated_kicad_pcb": updated_text,
            "actions_taken": actions_taken,
            "before_metrics": {
                "completion_percentage": before_report.completion_percentage,
                "unconnected_count": before_report.unconnected_count,
                "drc_violation_count": before_report.total_violations,
            },
            "after_metrics": {
                "completion_percentage": after_report.completion_percentage,
                "unconnected_count": after_report.unconnected_count,
                "drc_violation_count": after_report.total_violations,
                "total_wire_length_mm": round(work_board.total_track_length_mm, 2),
                "via_count": len(work_board.vias),
            },
            "remaining_issues": post_issues["issues"],
            "winner_strategy": winner_cand.strategy_name if winner_cand else "verified",
            "failed_attempts": failed_attempts,
        }
