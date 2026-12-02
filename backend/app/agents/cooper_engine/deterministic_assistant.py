"""
Deterministic AI Engineering Assistant (NEXUS) Engine.

Provides authoritative, offline EDA analysis, anomaly explanation, and resolution
guidelines when cloud LLM providers are not configured.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from app.agents.cooper_engine.tool_executor import execute_tool
    from app.services.storage import StorageService
except ImportError:
    from backend.app.agents.cooper_engine.tool_executor import execute_tool
    from backend.app.services.storage import StorageService


def _extract_anomaly_rule(message: str) -> Optional[str]:
    """Extract rule identifier from message, e.g. (ROUTING_SIGNAL_PLANE_PROTECTED)."""
    match = re.search(r"\b(ROUTING_[A-Z0-9_]+)\b", message)
    if match:
        return match.group(1)
    return None


def _format_plane_protected_explanation(message: str) -> str:
    # Extract net name and layer name if available
    net_match = re.search(r"net\s+([A-Za-z0-9_\+\-\/]+)", message, re.IGNORECASE)
    net_name = net_match.group(1) if net_match else "GND"

    layer_match = re.search(r"layer\s+([A-Za-z0-9_\.]+)", message, re.IGNORECASE)
    layer_name = layer_match.group(1) if layer_match else "B.Cu"

    return (
        f"### 🛡️ Anomaly Resolution: Signal Plane Protection (`ROUTING_SIGNAL_PLANE_PROTECTED`)\n\n"
        f"**Severity:** `INFO` (Design Rule & Signal Integrity Preservation)\n"
        f"**Affected Net:** `{net_name}` | **Layer:** `{layer_name}`\n\n"
        f"#### 🔍 Engineering Assessment\n"
        f"The autorouter has identified an unbroken copper zone (pour) assigned to net `{net_name}` on layer `{layer_name}`. "
        f"During track synthesis, the router enforces strict **copper plane preservation**:\n\n"
        f"1. **Reference Plane Continuity**: Prevents arbitrary signal traces from cutting through the `{net_name}` copper pour. "
        f"Slicing reference planes creates copper peninsulas, high-impedance necks, and return-current loops.\n"
        f"2. **Impedance & EMI Shielding**: High-speed digital signals on adjacent layers rely on `{layer_name}` as an unbroken "
        f"image plane. Preserving the plane minimizes electromagnetic radiation (EMI) and cross-talk.\n"
        f"3. **Thermal Relief**: Component pads and ground vias connecting to `{net_name}` will connect directly with thermal "
        f"relief spokes without fragmenting the overall zone polygon.\n\n"
        f"#### 🛠️ Recommended Actions\n"
        f"- **No Action Required (Normal Operation)**: If layer `{layer_name}` is intended as a solid ground or power plane, "
        f"this protection is operating exactly as designed. The router will route signal tracks on other layers (such as `F.Cu`).\n"
        f"- **Signal Layer Segregation**: Keep high-speed and general logic signals on designated routing layers to leave the reference plane intact.\n"
        f"- **Intentional Signal Crossing**: If you require signal traces to cross this layer, consider splitting or modifying the zone boundary in your KiCad board setup."
    )


def _format_decoupling_explanation(message: str) -> str:
    # Pattern: [•\s*](net): (source pin) -> (target pin)
    # Example: "• +3V3: U1-5 -> C1-1"
    specific_match = re.search(r"(?:•\s*)?([+A-Za-z0-9_\-\/]+):\s*([A-Za-z0-9_\-]+)\s*->\s*([A-Za-z0-9_\-]+)", message)
    if specific_match and specific_match.group(2).lower() not in ("source pin", "pin"):
        net_name = specific_match.group(1)
        pin_details = f"`{specific_match.group(2)}` → `{specific_match.group(3)}`"
    else:
        # Fallback to finding all pin->pin pairs, ignoring header 'source pin -> target pin'
        pairs = re.findall(r"([A-Za-z0-9_\-]+)\s*->\s*([A-Za-z0-9_\-]+)", message)
        real_pairs = [p for p in pairs if p[0].lower() not in ("pin", "source", "source pin") and p[1].lower() not in ("target", "target pin")]
        if real_pairs:
            pin_details = f"`{real_pairs[-1][0]}` → `{real_pairs[-1][1]}`"
        else:
            pin_details = "IC power pin to capacitor terminal"
        net_match = re.search(r"\b(\+?3V3|VBUS|VCC|VDD|\+5V|\+12V)\b", message, re.IGNORECASE)
        net_name = net_match.group(1) if net_match else "Power Rail"

    return (
        f"### ⚡ Anomaly Resolution: Decoupling Capacitor Rule Skipped (`ROUTING_DECOUPLING_CAPACITOR_RULES`)\n\n"
        f"**Severity:** `WARNING` (High-Frequency Power Distribution Network Integrity)\n"
        f"**Affected Connection:** {pin_details} (Net: `{net_name}`)\n\n"
        f"#### 🔍 Engineering Assessment\n"
        f"Decoupling/bypass capacitors are critical for providing low-impedance transient current ($di/dt$) during digital IC switching. "
        f"The router skipped this direct decoupling rule because the connection channel between the IC pin and capacitor was obstructed "
        f"or could not be completed within the current track clearance limits.\n\n"
        f"**Electrical Impact:**\n"
        f"- Increased loop inductance (V_noise = L_loop * di/dt) on the power rail.\n"
        f"- Potential power rail sag, supply noise, or false digital resets during high-speed microcontroller clocking.\n\n"
        f"#### 🛠️ Recommended Actions\n"
        f"1. **Component Placement (Proximity)**: Relocate the decoupling capacitor physically closer to the IC power/GND pin pair (recommended spacing <= 2.0 mm). "
        f"Ensure traces do not detour around other components.\n"
        f"2. **Direct Ground Via Placement**: Place a dedicated ground via directly adjacent to the capacitor's ground SMD pad, "
        f"providing an immediate, low-inductance connection directly into the inner ground plane.\n"
        f"3. **Priority Routing**: Route power and decoupling capacitor connections first (Priority 1) before general low-speed logic traces."
    )


def _format_overlapping_pins_explanation(message: str) -> str:
    pins_match = re.search(r"Pins\s*\[(.*?)\]", message, re.IGNORECASE)
    pins_str = pins_match.group(1) if pins_match else "overlapping pads"

    net_match = re.search(r"net\s*'([^']+)'", message, re.IGNORECASE)
    net_name = net_match.group(1) if net_match else "GND"

    return (
        f"### 🔗 Anomaly Resolution: Equipotential Pin Merge (`ROUTING_OVERLAPPING_PINS_SAME_NET`)\n\n"
        f"**Severity:** `INFO` (EDA Geometry & Routing Optimization)\n"
        f"**Merged Pins:** `[{pins_str}]` | **Net:** `{net_name}`\n\n"
        f"#### 🔍 Engineering Assessment\n"
        f"The layout engine identified multiple copper pads that share overlapping physical geometry and are assigned to the same electrical net (`{net_name}`). "
        f"This is standard practice for:\n"
        f"- Shield mounting tabs on connectors (USB, RJ45, Barrel Jacks, e.g. `{pins_str}`).\n"
        f"- Multi-pad exposed thermal heat sink pads under power ICs (QFN/SOIC-EP).\n\n"
        f"**Router Optimization:**\n"
        f"Rather than generating redundant trace loops or flagging false clearance violations between intersecting pads of the same equipotential net, "
        f"the routing engine merges them into a **single unified terminal cluster**.\n\n"
        f"#### 🛠️ Recommended Actions\n"
        f"- **No Action Required**: This is completely normal and safe. Connections to net `{net_name}` will connect to the merged cluster without creating redundant copper loops."
    )


def _format_unconnected_airwire_explanation(message: str) -> str:
    net_match = re.search(r"Net\s+([A-Za-z0-9_\+\-\/]+)", message, re.IGNORECASE)
    net_name = net_match.group(1) if net_match else "unconnected net"

    return (
        f"### ⚠️ Anomaly Resolution: Unconnected Airwire (`ROUTING_UNCONNECTED_AIRWIRE`)\n\n"
        f"**Severity:** `WARNING` (Incomplete Electrical Connectivity)\n"
        f"**Affected Net:** `{net_name}`\n\n"
        f"#### 🔍 Engineering Assessment\n"
        f"The autorouting engine was unable to find a DRC-compliant path across the board's routing layers to complete connection for net `{net_name}`. "
        f"Common causes include:\n"
        f"- Dense routing channels around fine-pitch ICs blocking escape corridors.\n"
        f"- Restricted clearance rules or insufficient layer count for the net density.\n"
        f"- Obstruction by existing tracks or keepout zones.\n\n"
        f"#### 🛠️ Recommended Actions\n"
        f"1. **Inspect Ratsnest Airwires**: Select net `{net_name}` in the Net Inspector to highlight the exact unrouted pin pairs on the PCB canvas.\n"
        f"2. **Via Escapes**: Ensure fine-pitch ICs have via fanouts to transfer connections to bottom/inner copper layers.\n"
        f"3. **Clearance Rules**: Review **Docs & Rules** clearance settings to verify if minimum track clearance can be adapted to your PCB fabricator's capabilities."
    )


def _format_constraint_warning_explanation(message: str) -> str:
    return (
        f"### 📏 Anomaly Resolution: Routing Constraint Warning (`ROUTING_CONSTRAINT_WARNING`)\n\n"
        f"**Severity:** `WARNING` (Design Rule Boundary Condition)\n\n"
        f"#### 🔍 Engineering Assessment\n"
        f"The routing engine flagged a constraint conflict during track synthesis:\n"
        f"> *{message}*\n\n"
        f"The router adapts to layout constraints by applying safety margins around pads and keepouts. "
        f"When routing corridors become narrower than required track width + 2 × clearance, routing passes may be restricted.\n\n"
        f"#### 🛠️ Recommended Actions\n"
        f"1. Check the **Docs & Rules** tab for active track width and clearance definitions.\n"
        f"2. Check if component spacing in congested areas can be adjusted by 0.2–0.5 mm to open clean routing channels."
    )


def explain_anomaly_if_requested(message: str) -> Optional[str]:
    """Check if message is asking about an anomaly and return rich engineering analysis."""
    msg_lower = message.lower()
    rule = _extract_anomaly_rule(message)

    if not rule and not ("anomaly" in msg_lower or "explain" in msg_lower and "routing" in msg_lower):
        return None

    if rule == "ROUTING_SIGNAL_PLANE_PROTECTED" or "signal plane" in msg_lower and "protected" in msg_lower:
        return _format_plane_protected_explanation(message)
    if rule == "ROUTING_DECOUPLING_CAPACITOR_RULES" or "decoupling" in msg_lower:
        return _format_decoupling_explanation(message)
    if rule == "ROUTING_OVERLAPPING_PINS_SAME_NET" or "overlapping" in msg_lower:
        return _format_overlapping_pins_explanation(message)
    if rule == "ROUTING_UNCONNECTED_AIRWIRE" or "unconnected" in msg_lower or "airwire" in msg_lower:
        return _format_unconnected_airwire_explanation(message)
    if rule == "ROUTING_CONSTRAINT_WARNING" or "constraint" in msg_lower:
        return _format_constraint_warning_explanation(message)

    # Generic anomaly fallback
    rule_label = rule or "ROUTING_ANOMALY"
    return (
        f"### 🛠️ Anomaly Analysis ({rule_label})\n\n"
        f"**Query:** {message}\n\n"
        f"#### 🔍 Engineering Assessment\n"
        f"This condition was detected by the PCB design rule verification engine during layout and routing. "
        f"Electrical connections, clearances, and keepout polygons are strictly validated against verified geometry.\n\n"
        f"#### 🛠️ Recommended Actions\n"
        f"1. Inspect the highlighted elements on the board canvas.\n"
        f"2. Review clearance and routing rules in the **Docs & Rules** panel.\n"
        f"3. Run automated routing passes or adjust component placements to optimize channel clearance."
    )


def generate_deterministic_reply(
    board_id: Optional[str],
    message: str,
    solution_id: Optional[str] = None,
) -> Tuple[str, List[Dict[str, Any]], List[str]]:
    """
    Generate authoritative deterministic engineering response.
    Returns: (reply_text, executed_tools, execution_steps)
    """
    executed_tools: List[Dict[str, Any]] = []
    execution_steps: List[str] = []

    # 1. Anomaly explanation check
    anomaly_reply = explain_anomaly_if_requested(message)
    if anomaly_reply:
        execution_steps.append("Analyzed PCB anomaly rules & signal integrity constraints")
        return anomaly_reply, executed_tools, execution_steps

    msg_lower = message.lower()
    has_board = bool(board_id and board_id != "__general__")

    # 2. Board-specific queries
    if has_board:
        try:
            # Summary / dimensions / layers
            if any(w in msg_lower for w in ["summar", "overview", "info", "dimension", "layer", "pad"]):
                execution_steps.append("Executed get_board_summary")
                summary = execute_tool("get_board_summary", {}, board_id, solution_id)
                executed_tools.append({"tool": "get_board_summary", "result": summary})
                dims = summary.get("dimensions_mm", {})
                w_mm = dims.get("width", 0.0)
                h_mm = dims.get("height", 0.0)
                layers_str = ", ".join(summary.get("copper_layers", []))
                reply = (
                    f"### 📋 Board Overview ({summary.get('filename', board_id)})\n\n"
                    f"- **Dimensions**: {w_mm:.1f} × {h_mm:.1f} mm\n"
                    f"- **Copper Layers**: {layers_str} ({len(summary.get('copper_layers', []))} layers)\n"
                    f"- **Components & Pads**: {summary.get('footprint_count', 0)} footprints, {summary.get('pad_count', 0)} total pads\n"
                    f"- **Electrical Nets**: {summary.get('net_count', 0)} active nets\n"
                    f"- **Existing Routing**: {summary.get('track_count', 0)} tracks, {summary.get('via_count', 0)} vias\n"
                    f"- **Copper Zones**: {summary.get('zone_count', 0)} planes, {summary.get('keepout_zone_count', 0)} keepouts\n\n"
                    f"Click **Start Routing** on the top toolbar to synthesize DRC-clean tracks for all unrouted nets."
                )
                return reply, executed_tools, execution_steps

            # DRC / Connectivity / Airwires
            if any(w in msg_lower for w in ["drc", "connectivity", "airwire", "unconnected", "violation", "short", "check"]):
                execution_steps.append("Executed validate_pcb (unified geometric DRC + kicad-cli check)")
                val = execute_tool("validate_pcb", {}, board_id, solution_id)
                executed_tools.append({"tool": "validate_pcb", "result": val})
                conn_v = val.get("connectivity_validation", {})
                geom_v = val.get("geometric_drc", {})
                cli_v = val.get("kicad_drc_validation", {})
                cli_status = (
                    f"KiCad CLI ({cli_v.get('kicad_version')}): {cli_v.get('violation_count', 0)} violation(s)"
                    if isinstance(cli_v, dict) and cli_v.get("available")
                    else str(cli_v)
                )
                reply = (
                    f"### ⚡ Connectivity & DRC Validation Report\n\n"
                    f"- **Net Completion**: {geom_v.get('completion_percentage', 0.0)}% "
                    f"({conn_v.get('fully_connected_nets', 0)}/{conn_v.get('total_nets', 0)} nets complete, "
                    f"{geom_v.get('unconnected_count', 0)} airwires)\n"
                    f"- **Geometric DRC Violations**: {geom_v.get('total_violations', 0)} "
                    f"(Shorts: {geom_v.get('short_circuit_count', 0)}, "
                    f"Clearance: {geom_v.get('clearance_violation_count', 0)}, "
                    f"Rules: {geom_v.get('rule_violation_count', 0)})\n"
                    f"- **KiCad CLI DRC**: {cli_status}\n\n"
                    f"Fix Status: **Suggested** — review proposed Auto-Fix changes or click **Start Routing**."
                )
                return reply, executed_tools, execution_steps

            # Nets / Signals / GND / Power
            if any(w in msg_lower for w in ["net", "gnd", "power", "vcc", "3v3", "signal", "bus", "pin"]):
                # Check if specific net queried
                net_match = re.search(r"\b(GND|VCC|\+?3V3|VBUS|\/[A-Za-z0-9_]+)\b", message, re.IGNORECASE)
                if net_match:
                    target_query = net_match.group(1)
                    execution_steps.append(f"Executed inspect_net ({target_query})")
                    try:
                        net_res = execute_tool("inspect_net", {"net_query": target_query}, board_id, solution_id)
                        executed_tools.append({"tool": "inspect_net", "result": net_res})
                        status_str = "Fully Connected" if net_res.get("is_complete") else "Incomplete / Unrouted"
                        reply = (
                            f"### 🔍 Net Inspection: `{net_res.get('net_name', target_query)}`\n\n"
                            f"- **Status**: {status_str}\n"
                            f"- **Pad Count**: {net_res.get('pad_count', 0)} pads\n"
                            f"- **Tracks & Vias**: {net_res.get('track_count', 0)} tracks, {net_res.get('via_count', 0)} vias\n"
                            f"- **Zones**: {net_res.get('zone_count', 0)} copper pours ({net_res.get('filled_polygon_count', 0)} filled polygons)\n"
                            f"- **Connected Sub-islands**: {net_res.get('connected_components', 0)}\n"
                        )
                        return reply, executed_tools, execution_steps
                    except ValueError:
                        pass

                execution_steps.append("Executed analyze_connectivity for net breakdown")
                conn = execute_tool("analyze_connectivity", {}, board_id, solution_id)
                executed_tools.append({"tool": "analyze_connectivity", "result": conn})
                reply = (
                    f"### 🌐 Board Net Overview\n\n"
                    f"Found **{conn.get('total_nets', 0)} nets** across {conn.get('total_pads', 0)} pads.\n"
                    f"- **Fully Routed**: {conn.get('fully_connected_nets', 0)} nets\n"
                    f"- **Unrouted Airwires**: {conn.get('incomplete_nets', 0)} nets\n\n"
                    f"You can click any net in the **Objects** section or ask me to inspect specific nets like `GND` or `+3V3`."
                )
                return reply, executed_tools, execution_steps

            # Routing action / dispatch
            if any(w in msg_lower for w in ["route", "start routing", "autoroute", "solve"]):
                execution_steps.append("Generated routing dispatch guidance")
                reply = (
                    f"### 🚀 Autorouting Ready\n\n"
                    f"I can synthesize DRC-clean copper tracks across your board's layers using the **Native Routing Engine**.\n\n"
                    f"**Next Step:** Click the **▶ Start Routing** button in the top navigation bar to start automated routing. "
                    f"The engine will run multi-pass negotiation, update revisions, and evaluate signal integrity metrics."
                )
                return reply, executed_tools, execution_steps

        except ValueError as err:
            if "not found" in str(err).lower():
                raise err
            pass

    # 3. General PCB Engineering Mode (no board or general theory)
    execution_steps.append("Generated general PCB engineering advice")
    reply = (
        "### 🧠 NEXUS AI Engineering Assistant\n\n"
        "I am **NEXUS**, your offline-capable PCB EDA engineering assistant. I can inspect board geometry, "
        "verify net connectivity, evaluate copper planes, and analyze layout anomalies.\n\n"
        "**Available Actions:**\n"
        "- *'Summarize board'* — Inspect dimensions, layer stackup, footprint and pad counts.\n"
        "- *'Run DRC / check connectivity'* — Detect incomplete airwires and clearance issues.\n"
        "- *'Inspect GND net'* — View pad connections, copper pour status, and island continuity.\n"
        "- *'Explain and resolve anomaly: ...'* — Detailed signal integrity root-cause and resolution advice.\n"
        "- *'Start routing'* — Dispatch automated multi-layer track routing."
    )
    return reply, executed_tools, execution_steps
