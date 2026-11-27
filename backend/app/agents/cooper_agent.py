"""
Cooper-inspired AI PCB Engineering Assistant.
Provides natural-language routing guidance, board context awareness, structured tool calling,
and deterministic fallback workflows (ANALYZE -> PLAN -> EXECUTE -> EVALUATE -> REFINE -> REPORT).
"""
from __future__ import annotations
import json
import os
import re
import time
from typing import Dict, Any, List, Optional
from pydantic import BaseModel

from backend.app.services.pcb_service import pcb_service
from backend.app.pcb.parser import KiCadPCB
from backend.app.analysis.board_analyzer import analyze_board
from backend.app.evaluation.drc_engine import run_design_rule_check


class ToolCall(BaseModel):
    tool_name: str
    arguments: Dict[str, Any]
    result: Any


class AgentResponse(BaseModel):
    message: str
    phase: str  # ANALYZE, PLAN, EXECUTE, EVALUATE, REFINE, REPORT
    tool_calls: List[ToolCall] = []
    recommended_action: Optional[str] = None
    engine_mode: str = "Deterministic Engineering Engine (No External Cloud/LLM dependency)"


class CooperAgent:
    """
    Cooper AI Agent Orchestrator.
    Executes grounded tool calling and natural language reasoning on KiCad PCBs.
    """

    def __init__(self):
        # Tools registry mapping tool name to callable
        self.tools = {
            "get_board_summary": self.get_board_summary,
            "inspect_nets": self.inspect_nets,
            "inspect_components": self.inspect_components,
            "inspect_constraints": self.inspect_constraints,
            "run_drc": self.run_drc,
            "start_routing": self.start_routing,
            "evaluate_solution": self.evaluate_solution,
            "compare_solutions": self.compare_solutions,
        }

    # --- Tool Implementations ---

    def get_board_summary(self, board_id: str) -> Dict[str, Any]:
        """Tool: Extract board dimensions, layer stack, component and net counts."""
        analysis = pcb_service.get_board_analysis(board_id)
        d = analysis["analysis"]["dimensions"]
        c = analysis["analysis"]["components"]
        n = analysis["analysis"]["nets"]
        l = analysis["analysis"]["layers"]
        return {
            "board_id": board_id,
            "dimensions_mm": f"{d['width_mm']} x {d['height_mm']}",
            "area_mm2": d["area_mm2"],
            "copper_layers": l["copper_layers"],
            "component_count": c["total_count"],
            "net_count": n["total_count"],
            "routable_nets": n["routable_net_count"],
            "unconnected_connections": len(analysis["analysis"]["unconnected_connections"]),
            "initial_drc_errors": analysis["drc_summary"]["errors"]
        }

    def inspect_nets(self, board_id: str, net_name: Optional[str] = None) -> List[Dict[str, Any]]:
        """Tool: Inspect routable nets, pin counts, and rat's nest distances."""
        analysis = pcb_service.get_board_analysis(board_id)
        nets = analysis["analysis"]["nets"]["items"]
        if net_name:
            filtered = [n for n in nets if n["name"].lower() == net_name.lower()]
            return filtered if filtered else [f"Net '{net_name}' not found."]
        return nets[:15]

    def inspect_components(self, board_id: str, reference: Optional[str] = None) -> List[Dict[str, Any]]:
        """Tool: Inspect footprints, placements, SMD/THT package types."""
        analysis = pcb_service.get_board_analysis(board_id)
        comps = analysis["analysis"]["components"]["items"]
        if reference:
            filtered = [c for c in comps if c["reference"].lower() == reference.lower()]
            return filtered if filtered else [f"Component '{reference}' not found."]
        return comps[:20]

    def inspect_constraints(self, board_id: str) -> Dict[str, Any]:
        """Tool: Inspect design rules, clearance, track width, via diameter."""
        orig_file = pcb_service.get_board_path(board_id)
        if not orig_file:
            return {"error": "Board not found"}
        board = KiCadPCB.load(str(orig_file))
        rules = getattr(board, "design_rules", None)
        return {
            "clearance_mm": getattr(rules, "clearance_mm", 0.2),
            "trace_width_mm": getattr(rules, "trace_width_mm", 0.25),
            "via_dia_mm": getattr(rules, "via_dia_mm", 0.6),
            "via_drill_mm": getattr(rules, "via_drill_mm", 0.3),
            "default_net_classes": list(getattr(rules, "net_classes", {}).keys())
        }

    def run_drc(self, board_id: str) -> Dict[str, Any]:
        """Tool: Execute KiCad design rule checking and return categorized violations."""
        analysis = pcb_service.get_board_analysis(board_id)
        return {
            "board_id": board_id,
            "summary": analysis["drc_summary"],
            "violations_sample": analysis["drc_violations"][:10]
        }

    def start_routing(self, board_id: str, strategy: str = "default") -> Dict[str, Any]:
        """Tool: Trigger the automated routing engine for the specified board."""
        job = pcb_service.start_routing_job(board_id, strategy=strategy)
        return {
            "status": "QUEUED",
            "job_id": job["id"],
            "board_id": board_id,
            "message": "Routing job submitted successfully to background worker."
        }

    def evaluate_solution(self, board_id: str, solution_id: Optional[str] = None) -> Dict[str, Any]:
        """Tool: Evaluates solution completion, wire length, vias, and DRC violations."""
        sols = pcb_service.get_solutions(board_id)
        if not sols:
            return {"message": "No solutions have been generated yet for this board. Run start_routing first."}

        target = sols[0]
        if solution_id:
            match = [s for s in sols if s["id"] == solution_id]
            if match:
                target = match[0]

        return target

    def compare_solutions(self, board_id: str) -> Dict[str, Any]:
        """Tool: Compares original unrouted baseline with generated routed solutions."""
        orig_analysis = pcb_service.get_board_analysis(board_id)
        sols = pcb_service.get_solutions(board_id)

        if not sols:
            return {
                "baseline": {
                    "unconnected": orig_analysis["analysis"]["nets"]["total_connections_needed"],
                    "routed_length_mm": orig_analysis["analysis"]["existing_routing"]["total_length_mm"],
                    "vias": orig_analysis["analysis"]["existing_routing"]["via_count"]
                },
                "solution_count": 0,
                "message": "No routed solutions generated yet."
            }

        best = sols[0]
        return {
            "baseline": {
                "unconnected": orig_analysis["analysis"]["nets"]["total_connections_needed"],
                "wire_length_mm": orig_analysis["analysis"]["existing_routing"]["total_length_mm"],
                "vias": orig_analysis["analysis"]["existing_routing"]["via_count"],
                "drc_violations": orig_analysis["drc_summary"]["total"]
            },
            "best_solution": best,
            "improvement": {
                "completion": f"{best['metrics']['completion_percentage']}%",
                "unconnected_resolved": best["improvements"]["unconnected_resolved"],
                "additional_wire_mm": best["improvements"]["wire_length_delta_mm"],
                "vias_added": best["metrics"]["via_count"]
            }
        }

    # --- Agent Reasoning & Chat Execution ---

    def chat(self, board_id: str, user_message: str) -> AgentResponse:
        """
        Processes a user query with context-aware tool invocation and deterministic reasoning.
        """
        msg = user_message.lower()
        tool_calls: List[ToolCall] = []

        # Step 1: Detect intent and choose orchestrator phase
        if any(w in msg for w in ["route", "start routing", "autoroute", "connect", "run router"]):
            phase = "EXECUTE"
            t1 = self.tools["get_board_summary"](board_id)
            tool_calls.append(ToolCall(tool_name="get_board_summary", arguments={"board_id": board_id}, result=t1))

            t2 = self.tools["start_routing"](board_id)
            tool_calls.append(ToolCall(tool_name="start_routing", arguments={"board_id": board_id}, result=t2))

            reply = (
                f"### Cooper AI Routing Dispatcher\n\n"
                f"**Board Context**: {t1['dimensions_mm']} mm, {t1['component_count']} components, {t1['net_count']} nets.\n"
                f"- **Unconnected Nets**: {t1['unconnected_connections']} connections requiring routing.\n"
                f"- **Action Taken**: Successfully launched PCBai multi-layer PathFinder routing job (`{t2['job_id']}`).\n\n"
                f"You can monitor live progress in the **Routing Workspace** tab."
            )
            return AgentResponse(
                message=reply,
                phase=phase,
                tool_calls=tool_calls,
                recommended_action=f"Navigate to Routing Workspace (Job {t2['job_id']})"
            )

        elif any(w in msg for w in ["drc", "rule", "violation", "clearance", "short"]):
            phase = "EVALUATE"
            drc_res = self.tools["run_drc"](board_id)
            tool_calls.append(ToolCall(tool_name="run_drc", arguments={"board_id": board_id}, result=drc_res))

            summary = drc_res["summary"]
            reply = (
                f"### Cooper AI Design Rule Check Report\n\n"
                f"**DRC Summary**:\n"
                f"- **Total Violations**: {summary['total']}\n"
                f"- **Unconnected Net Violations**: {summary['unconnected']}\n"
                f"- **Clearance Conflicts**: {summary['clearance']}\n"
                f"- **Short Circuits**: {summary['shorts']}\n\n"
            )
            if summary["unconnected"] > 0:
                reply += f"> [!NOTE]\n> The board currently has {summary['unconnected']} unconnected connections. Triggering routing will resolve these rat's nest lines."

            return AgentResponse(
                message=reply,
                phase=phase,
                tool_calls=tool_calls,
                recommended_action="Start Routing" if summary["unconnected"] > 0 else "Ready for fabrication review"
            )

        elif any(w in msg for w in ["compare", "solution", "improvement", "before", "after", "result"]):
            phase = "REPORT"
            comp = self.tools["compare_solutions"](board_id)
            tool_calls.append(ToolCall(tool_name="compare_solutions", arguments={"board_id": board_id}, result=comp))

            if comp.get("solution_count", 1) == 0:
                reply = (
                    "### Cooper Solution Analysis\n\n"
                    "No routing solutions have been generated yet for this board.\n"
                    "Would you like me to start the router on this board now?"
                )
                rec = "Run start_routing"
            else:
                imp = comp["improvement"]
                best = comp["best_solution"]
                reply = (
                    f"### Cooper Before/After Optimization Comparison\n\n"
                    f"**Best Candidate**: `{best['id']}` ({best['engine']})\n\n"
                    f"| Metric | Original Baseline | Optimized Board | Delta |\n"
                    f"| :--- | :--- | :--- | :--- |\n"
                    f"| **Completion** | 0.0% | **{imp['completion']}** | +{imp['completion']} |\n"
                    f"| **Unconnected Pins** | {comp['baseline']['unconnected']} | **{best['metrics']['unconnected_count']}** | -{imp['unconnected_resolved']} |\n"
                    f"| **Wire Length** | {comp['baseline']['wire_length_mm']} mm | **{best['metrics']['total_wire_length_mm']} mm** | +{imp['additional_wire_mm']} mm |\n"
                    f"| **Via Count** | {comp['baseline']['vias']} | **{best['metrics']['via_count']}** | +{imp['vias_added']} |\n"
                    f"| **DRC Violations** | {comp['baseline']['drc_violations']} | **{best['metrics']['drc_violation_count']}** | Validated |\n\n"
                    f"> [!TIP]\n> You can download the completed KiCad PCB via the **Solutions** tab or inspect the visual diff."
                )
                rec = f"Download Solution {best['id']}"

            return AgentResponse(
                message=reply,
                phase=phase,
                tool_calls=tool_calls,
                recommended_action=rec
            )

        elif any(w in msg for w in ["net", "nets", "pin", "pins", "connectivity"]):
            phase = "ANALYZE"
            nets = self.tools["inspect_nets"](board_id)
            tool_calls.append(ToolCall(tool_name="inspect_nets", arguments={"board_id": board_id}, result=nets))

            reply = (
                f"### Cooper Net Connectivity Inspection\n\n"
                f"Inspected the top multi-terminal nets for board `{board_id}`:\n\n"
                f"| Net ID | Net Name | Pin Count | Rat's Nest Length | Status |\n"
                f"| :--- | :--- | :--- | :--- | :--- |\n"
            )
            for n in nets[:8]:
                reply += f"| {n['id']} | **{n['name']}** | {n['pin_count']} | {n['ratsnest_length_mm']} mm | `{n['status']}` |\n"

            return AgentResponse(
                message=reply,
                phase=phase,
                tool_calls=tool_calls,
                recommended_action="Inspect DRC or Start Routing"
            )

        else:
            # Default ANALYZE & PLAN summary
            phase = "ANALYZE"
            summary = self.tools["get_board_summary"](board_id)
            tool_calls.append(ToolCall(tool_name="get_board_summary", arguments={"board_id": board_id}, result=summary))

            constraints = self.tools["inspect_constraints"](board_id)
            tool_calls.append(ToolCall(tool_name="inspect_constraints", arguments={"board_id": board_id}, result=constraints))

            reply = (
                f"### Cooper Engineering Assistant\n\n"
                f"I have inspected board `{board_id}`:\n"
                f"- **Dimensions**: {summary['dimensions_mm']} mm ({summary['area_mm2']} mm²)\n"
                f"- **Stackup**: {len(summary['copper_layers'])} copper layers ({', '.join(summary['copper_layers'])})\n"
                f"- **Components**: {summary['component_count']} footprints\n"
                f"- **Nets**: {summary['net_count']} nets ({summary['routable_nets']} routable, {summary['unconnected_connections']} unrouted pins)\n"
                f"- **Design Rules**: Trace width {constraints['trace_width_mm']} mm, Clearance {constraints['clearance_mm']} mm, Via drill {constraints['via_drill_mm']} mm\n\n"
                f"**Recommended Engineering Plan**:\n"
                f"1. **ANALYZE**: Validate clearance and keepouts.\n"
                f"2. **EXECUTE**: Route {summary['unconnected_connections']} rat's nest connections using multi-layer PathFinder.\n"
                f"3. **EVALUATE**: Run KiCad DRC to verify zero short-circuits.\n"
                f"4. **REPORT**: Deliver optimized `.kicad_pcb` candidate for download."
            )
            return AgentResponse(
                message=reply,
                phase="PLAN",
                tool_calls=tool_calls,
                recommended_action="Click 'Start Routing' to proceed"
            )


cooper_agent = CooperAgent()
