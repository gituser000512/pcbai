"""Unified PCB Issue Analyzer and Auto-Fix vs Manual-Fix Engine.

Classifies DRC, connectivity, and placement issues into:
- Auto-fixable (one-click automated repair & .kicad_pcb regeneration)
- Manual-required (actionable step-by-step engineering guidance with coordinates)
"""
from __future__ import annotations

import copy
import math
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

try:
    from app.pcb.drc import DRCEngine, run_unified_drc
    from app.pcb.parser import PCBBoard, PCBParser, TrackSegment, Via
    from app.pcb.routing.cleanup import merge_collinear_tracks, remove_redundant_vias
    from app.pcb.routing.kicad_writer import (
        append_routes_to_kicad_pcb,
        prune_vias_from_kicad_pcb,
        widen_underwidth_segments,
    )
    from app.pcb.routing.models import RouteConfig
    from app.pcb.routing.multi_seed import run_multi_seed_optimization
    from app.pcb.routing.validator import validate_route
except ImportError:
    from backend.app.pcb.drc import DRCEngine, run_unified_drc
    from backend.app.pcb.parser import PCBBoard, PCBParser, TrackSegment, Via
    from backend.app.pcb.routing.cleanup import merge_collinear_tracks, remove_redundant_vias
    from backend.app.pcb.routing.kicad_writer import (
        append_routes_to_kicad_pcb,
        prune_vias_from_kicad_pcb,
        widen_underwidth_segments,
    )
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

        # 4. Decoupling capacitor proximity check (> 6.5 mm from active IC power pad) -> Manual placement guidance
        _power_net_re = re.compile(r"(VCC|VDD|VBUS|VIN|VBAT|VSYS|AVDD|DVDD|IOVDD|PWR|\+?\d+V\d*)", re.IGNORECASE)
        _gnd_net_re = re.compile(r"^(GND|VSS|0V|AGND|DGND|PGND)", re.IGNORECASE)
        ic_fps = [fp for fp in board.footprints if fp.reference.startswith(("U", "IC")) and len(fp.pads) >= 6]
        cap_fps = [fp for fp in board.footprints if fp.reference.startswith("C") and len(fp.pads) <= 3]
        for cap in cap_fps:
            cap_pwr_pads = [
                p for p in cap.pads
                if p.net_name and not _gnd_net_re.match(p.net_name.strip()) and _power_net_re.search(p.net_name)
            ]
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
    """Applies safe, deterministic automated repairs in isolated working copies with rollback."""

    @staticmethod
    def _build_preview_proposals(
        board: PCBBoard,
        before_report: Any,
        cfg: RouteConfig,
    ) -> List[Dict[str, Any]]:
        proposals: List[Dict[str, Any]] = []
        if before_report.unconnected_count > 0:
            proposals.append({
                "action_type": "route_unconnected_nets",
                "title": f"Route {before_report.unconnected_count} Unconnected Airwire(s)",
                "affected_count": before_report.unconnected_count,
                "expected_effect": "Run parallel multi-seed PathFinder optimization and select safest DRC-compliant revision.",
                "validation": "Verify unconnected_count decreases with 0 new shorts or DRC regressions.",
            })
        underwidth_tracks = [
            t for t in board.tracks if t.width_mm < board.design_rules.trace_width_mm - 1e-4
        ]
        if underwidth_tracks:
            min_actual = min(t.width_mm for t in underwidth_tracks)
            proposals.append({
                "action_type": "widen_underwidth_tracks",
                "title": f"Widen {len(underwidth_tracks)} Under-Width Track Segment(s)",
                "affected_count": len(underwidth_tracks),
                "measured_min_mm": round(min_actual, 4),
                "required_min_mm": round(board.design_rules.trace_width_mm, 4),
                "locations": [
                    {"layer": t.layer, "x1": t.x1_mm, "y1": t.y1_mm, "width_mm": t.width_mm}
                    for t in underwidth_tracks[:10]
                ],
                "expected_effect": f"Update segment width to >= {board.design_rules.trace_width_mm:.3f} mm to clear MIN_WIDTH violations.",
                "validation": "Re-run DRCEngine; rollback automatically if widening causes clearance or short violations.",
            })
        kept_vias = remove_redundant_vias(list(board.vias), list(board.tracks), board)
        kept_ids = {id(v) for v in kept_vias}
        redundant_vias = [v for v in board.vias if id(v) not in kept_ids]
        if redundant_vias:
            proposals.append({
                "action_type": "prune_redundant_vias",
                "title": f"Remove {len(redundant_vias)} Redundant Via(s)",
                "affected_count": len(redundant_vias),
                "locations": [
                    {"x": v.x_mm, "y": v.y_mm, "net_code": v.net_code}
                    for v in redundant_vias[:10]
                ],
                "expected_effect": "Remove vias not bridging distinct copper layers while preserving full connectivity.",
                "validation": "Re-parse .kicad_pcb and verify zero connectivity or DRC regression; rollback on failure.",
            })
        return proposals

    @staticmethod
    def apply_auto_fixes(
        board: PCBBoard,
        original_text: str,
        base_cfg: Optional[RouteConfig] = None,
        preview: bool = False,
        approved: bool = True,
    ) -> Dict[str, Any]:
        cfg = base_cfg or RouteConfig(
            trace_width_mm=board.design_rules.trace_width_mm,
            clearance_mm=board.design_rules.clearance_mm,
            via_size_mm=board.design_rules.via_dia_mm,
            via_drill_mm=board.design_rules.via_drill_mm,
        )

        before_report = DRCEngine.check_board(board)
        proposals = AutoFixEngine._build_preview_proposals(board, before_report, cfg)
        if preview or not approved:
            pre_issues = PCBIssueAnalyzer.analyze(board)
            return {
                "status": "preview" if preview else "approval_required",
                "fixed": False,
                "updated_kicad_pcb": original_text,
                "proposed_modifications": proposals,
                "actions_taken": [],
                "rolled_back_actions": [],
                "before_metrics": {
                    "completion_percentage": before_report.completion_percentage,
                    "unconnected_count": before_report.unconnected_count,
                    "drc_violation_count": before_report.total_violations,
                    "via_count": len(board.vias),
                },
                "after_metrics": {
                    "completion_percentage": before_report.completion_percentage,
                    "unconnected_count": before_report.unconnected_count,
                    "drc_violation_count": before_report.total_violations,
                    "total_wire_length_mm": round(board.total_track_length_mm, 2),
                    "via_count": len(board.vias),
                },
                "remaining_issues": pre_issues["issues"],
                "winner_strategy": "preview",
                "failed_attempts": [],
            }

        work_board = copy.deepcopy(board)
        actions_taken: List[str] = []
        rolled_back_actions: List[str] = []
        updated_text = original_text

        # Step 1: Resolve all unconnected airwires via parallel Multi-Seed Revision Optimizer
        winner_cand = None
        if before_report.unconnected_count > 0:
            ms_res = run_multi_seed_optimization(work_board, base_cfg=cfg, original_text=updated_text)
            winner_cand = ms_res.winner
            if winner_cand and winner_cand.result.output_kicad_pcb:
                cand_text = winner_cand.result.output_kicad_pcb
                cand_board = PCBParser.from_string(cand_text, filename=board.filename)
                cand_drc = DRCEngine.check_board(cand_board)
                if cand_drc.short_circuit_count <= before_report.short_circuit_count:
                    updated_text = cand_text
                    work_board = cand_board
                    actions_taken.append(
                        f"Auto-routed {winner_cand.result.routes_succeeded} missing connections using '{winner_cand.strategy_name}' strategy "
                        f"({winner_cand.result.tracks_generated} tracks, {winner_cand.result.vias_generated} vias)."
                    )
                else:
                    rolled_back_actions.append("Rolled back auto-routing due to new short-circuit violation.")
            elif ms_res.status == "NO_SAFE_REVISION_AVAILABLE":
                rolled_back_actions.append(
                    f"Routing candidates rejected by safety gate: {ms_res.no_safe_revision_reason}"
                )

        # Step 2: Repair MIN_WIDTH tracks with DRC verification & rollback
        min_req_width = float(work_board.design_rules.trace_width_mm)
        under_width = [t for t in work_board.tracks if t.width_mm < min_req_width - 1e-4]
        if under_width:
            pre_widen_drc = DRCEngine.check_board(work_board)
            widened_text, widen_cnt = widen_underwidth_segments(updated_text, min_req_width, min_req_width)
            if widen_cnt > 0:
                widened_board = PCBParser.from_string(widened_text, filename=board.filename)
                widened_board.design_rules = copy.deepcopy(work_board.design_rules)
                post_widen_drc = DRCEngine.check_board(widened_board)
                if (
                    post_widen_drc.short_circuit_count <= pre_widen_drc.short_circuit_count
                    and post_widen_drc.clearance_violation_count <= pre_widen_drc.clearance_violation_count
                    and post_widen_drc.unconnected_count <= pre_widen_drc.unconnected_count
                ):
                    updated_text = widened_text
                    work_board = widened_board
                    actions_taken.append(
                        f"Widened {widen_cnt} under-width track segment(s) to {min_req_width:.3f} mm."
                    )
                else:
                    rolled_back_actions.append(
                        f"Rolled back widening {widen_cnt} track(s): widening caused clearance/short violation."
                    )

        # Step 3: Remove redundant vias safely with connectivity/DRC check & rollback
        kept_vias = remove_redundant_vias(list(work_board.vias), list(work_board.tracks), work_board)
        kept_ids = {id(v) for v in kept_vias}
        redundant_vias = [v for v in work_board.vias if id(v) not in kept_ids]
        if redundant_vias:
            pre_via_drc = DRCEngine.check_board(work_board)
            pruned_text, pruned_cnt = prune_vias_from_kicad_pcb(updated_text, redundant_vias)
            if pruned_cnt > 0:
                pruned_board = PCBParser.from_string(pruned_text, filename=board.filename)
                pruned_board.design_rules = copy.deepcopy(work_board.design_rules)
                post_via_drc = DRCEngine.check_board(pruned_board)
                if (
                    post_via_drc.unconnected_count <= pre_via_drc.unconnected_count
                    and post_via_drc.short_circuit_count <= pre_via_drc.short_circuit_count
                    and post_via_drc.total_violations <= pre_via_drc.total_violations
                ):
                    updated_text = pruned_text
                    work_board = pruned_board
                    actions_taken.append(f"Removed {pruned_cnt} redundant via(s) safely.")
                else:
                    rolled_back_actions.append(
                        f"Rolled back removal of {pruned_cnt} via(s) due to connectivity/DRC check."
                    )

        # Step 4: Check final DRC & gather remaining manual issues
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
            "status": "completed",
            "fixed": updated_text != original_text,
            "updated_kicad_pcb": updated_text,
            "proposed_modifications": proposals,
            "actions_taken": actions_taken,
            "rolled_back_actions": rolled_back_actions,
            "before_metrics": {
                "completion_percentage": before_report.completion_percentage,
                "unconnected_count": before_report.unconnected_count,
                "drc_violation_count": before_report.total_violations,
                "via_count": len(board.vias),
            },
            "after_metrics": {
                "completion_percentage": after_report.completion_percentage,
                "unconnected_count": after_report.unconnected_count,
                "drc_violation_count": after_report.total_violations,
                "total_wire_length_mm": round(work_board.total_track_length_mm, 2),
                "via_count": len(work_board.vias),
            },
            "remaining_issues": post_issues["issues"],
            "winner_strategy": winner_cand.strategy_name if winner_cand else "auto_fix",
            "failed_attempts": failed_attempts,
        }
