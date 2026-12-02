"""Tool schemas for Cooper AI Engineering Assistant."""
from __future__ import annotations

from typing import List

try:
    from app.ai.base import AITool
except ImportError:
    from backend.app.ai.base import AITool


COOPER_TOOLS: List[AITool] = [
    AITool(
        name="get_board_summary",
        description="Get actual board dimensions, copper layers, footprint count, pad count, net count, track count, via count, and zone count.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="analyze_connectivity",
        description="Run deterministic connectivity analysis on the board (or active solution) and return fully connected nets, incomplete nets, and missing connection candidates.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="inspect_net",
        description="Inspect a specific net by net ID or net name (e.g. 'GND', 'VCC'), including pads, tracks, vias, copper zones, and disconnected components.",
        parameters={
            "type": "object",
            "properties": {
                "net_query": {"type": "string", "description": "Net ID (integer as string) or net name (e.g. 'GND')."}
            },
            "required": ["net_query"],
        },
    ),
    AITool(
        name="get_routing_history",
        description="List saved routing solutions and revisions for the current board.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="explain_routing_failures",
        description="Inspect actual routing failure reasons and validation errors for the current board.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="validate_pcb",
        description="Run connectivity and geometric validation on the current board or active solution.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="compare_revisions",
        description="Compare the original PCB against a routed solution.",
        parameters={
            "type": "object",
            "properties": {
                "solution_id": {"type": "string", "description": "Solution ID to compare against the original board."}
            },
            "required": ["solution_id"],
        },
    ),
    AITool(
        name="route_pcb",
        description="Run the deterministic copper router to connect missing nets and save a new PCB solution. Write action requiring user approval.",
        parameters={
            "type": "object",
            "properties": {
                "max_routes": {"type": "integer", "description": "Maximum number of connections to route (default 30)."},
                "selected_net_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Optional list of net IDs to route.",
                },
            },
            "required": [],
        },
    ),
    AITool(
        name="search_documents",
        description="Search uploaded engineering documents (datasheets, app notes, guides) for this project. Returns page-numbered snippets.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (e.g., 'clearance', 'decoupling', 'TC375')."}
            },
            "required": ["query"],
        },
    ),
    AITool(
        name="get_component_mappings",
        description="Get component-to-document mappings and identified device profiles for the current PCB.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="list_engineering_rules",
        description="List extracted, imported, and user-defined engineering rules and any detected conflicts.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="identify_devices_and_validate",
        description="Run generic multi-vendor device profile identification and Level 4 validation (returns PASS/FAIL/WARNING/NOT_EVALUATED).",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="inspect_schematic",
        description="Inspect companion .kicad_sch schematic and correlate symbols and nets to the PCB.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="preview_autofix",
        description="Preview deterministic auto-fix proposals (airwires, under-width tracks, redundant vias) without modifying files.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
    AITool(
        name="autofix_pcb",
        description="Apply approved deterministic auto-fixes (route missing nets, widen tracks, prune redundant vias) and verify DRC. Write action requiring user approval.",
        parameters={"type": "object", "properties": {}, "required": []},
    ),
]
