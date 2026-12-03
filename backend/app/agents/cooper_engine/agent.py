"""Cooper AI Engineering Assistant orchestrator."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

try:
    from app.ai.base import AIMessage, AIRequest, ConfigurationError
    from app.ai.service import AIService
except ImportError:
    from backend.app.ai.base import AIMessage, AIRequest, ConfigurationError
    from backend.app.ai.service import AIService

from .deterministic_assistant import generate_deterministic_reply

from .memory import ConversationStore, ConversationTurn
from .permissions import ApprovalManager, READ_ONLY_TOOLS, WRITE_TOOLS
from .system_prompt import COOPER_SYSTEM_PROMPT
from .tool_executor import execute_tool
from .tool_registry import COOPER_TOOLS


class CooperOrchestrator:
    """Tool-calling AI engineering agent backed by AIService."""

    def __init__(
        self,
        ai_service: Optional[AIService] = None,
        max_iterations: int = 5,
    ) -> None:
        self.ai_service = ai_service or AIService()
        self.max_iterations = max_iterations
        self.conversations = ConversationStore()
        self.approvals = ApprovalManager()

    def handle_chat(
        self,
        board_id: Optional[str],
        message: str,
        conversation_id: Optional[str] = None,
        solution_id: Optional[str] = None,
        approve_action_id: Optional[str] = None,
        reject_action_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        effective_board_id = board_id or "__general__"
        is_general_mode = not bool(board_id)
        conv = self.conversations.get_or_create(effective_board_id, conversation_id, solution_id)

        # Handle explicit write-action approval
        if approve_action_id:
            act = self.approvals.approve_and_consume(approve_action_id)
            result = execute_tool(act.tool_name, act.arguments, act.board_id, conv.solution_id)
            if result.get("solution_id"):
                conv.solution_id = result["solution_id"]
            if act.tool_name == "autofix_pcb":
                reply = (
                    f"Approved and executed `{act.tool_name}` (status: **{result.get('fix_lifecycle_status', 'Validated')}**): "
                    f"fixed={result.get('fixed', False)}, actions: {'; '.join(result.get('actions_taken', [])) or 'None'} "
                    f"(solution `{result.get('solution_id')}`)."
                )
            else:
                reply = (
                    f"Approved and executed `{act.tool_name}`: "
                    f"routed {result.get('routes_succeeded', 0)}/{result.get('routes_attempted', 0)} connections, "
                    f"generated {result.get('tracks_generated', 0)} tracks and {result.get('vias_generated', 0)} vias "
                    f"(solution `{result.get('solution_id')}`)."
                )
            self.conversations.append_turn(
                conv,
                ConversationTurn(role="assistant", content=reply, tool_results=[{"tool": act.tool_name, "result": result}]),
            )
            return {
                "conversation_id": conv.conversation_id,
                "board_id": conv.board_id,
                "solution_id": conv.solution_id,
                "status": "completed",
                "reply": reply,
                "content": reply,
                "tool_results": [{"tool": act.tool_name, "result": result}],
                "pending_approval": None,
                "execution_steps": ["Approval verified", f"Executed {act.tool_name}", "Reporting results"],
            }

        # Handle explicit write-action rejection
        if reject_action_id:
            act = self.approvals.reject(reject_action_id)
            reply = f"Action `{act.tool_name}` ({act.action_id}) was rejected. No changes were made to the board."
            self.conversations.append_turn(conv, ConversationTurn(role="assistant", content=reply))
            return {
                "conversation_id": conv.conversation_id,
                "board_id": conv.board_id,
                "solution_id": conv.solution_id,
                "status": "rejected",
                "reply": reply,
                "content": reply,
                "tool_results": [],
                "pending_approval": None,
                "execution_steps": ["Action rejected"],
            }

        self.conversations.append_turn(conv, ConversationTurn(role="user", content=message))

        messages: List[AIMessage] = [
            AIMessage(role="system", content=COOPER_SYSTEM_PROMPT),
        ]
        for t in conv.turns[-8:]:
            messages.append(AIMessage(role=t.role if t.role in ("user", "assistant") else "user", content=t.content))

        executed_tools: List[Dict[str, Any]] = []
        execution_steps: List[str] = []

        for _ in range(self.max_iterations):
            try:
                resp = self.ai_service.generate(
                    AIRequest(
                        messages=messages,
                        max_tokens=1500,
                        tools=[] if is_general_mode else COOPER_TOOLS,
                    )
                )
            except ConfigurationError:
                reply, fallback_tools, fallback_steps = generate_deterministic_reply(
                    board_id=board_id,
                    message=message,
                    solution_id=conv.solution_id,
                )
                self.conversations.append_turn(
                    conv,
                    ConversationTurn(role="assistant", content=reply, tool_results=fallback_tools),
                )
                return {
                    "conversation_id": conv.conversation_id,
                    "board_id": conv.board_id,
                    "solution_id": conv.solution_id,
                    "status": "completed",
                    "reply": reply,
                    "content": reply,
                    "tool_results": fallback_tools,
                    "pending_approval": None,
                    "provider": "deterministic",
                    "model": "nexus-eda-engine",
                    "actual_capability": True,
                    "execution_steps": fallback_steps or ["Deterministic EDA Analysis"],
                }

            if not resp.tool_calls:
                final_reply = (resp.content or "").strip()
                if not final_reply and executed_tools:
                    summaries = [f"{tr.get('tool', 'tool')}: {tr.get('result', '')}" for tr in executed_tools]
                    final_reply = "Analysis complete. Executed tools: " + "; ".join(summaries)
                elif not final_reply:
                    final_reply = "Analysis complete."
                self.conversations.append_turn(
                    conv,
                    ConversationTurn(role="assistant", content=final_reply, tool_results=executed_tools),
                )
                return {
                    "conversation_id": conv.conversation_id,
                    "board_id": conv.board_id,
                    "solution_id": conv.solution_id,
                    "status": "completed",
                    "reply": final_reply,
                    "content": final_reply,
                    "tool_results": executed_tools,
                    "pending_approval": None,
                    "provider": resp.provider,
                    "model": resp.model,
                    "actual_capability": True,
                    "execution_steps": execution_steps or ["Answered directly"],
                }

            for tc in resp.tool_calls:
                if tc.name in WRITE_TOOLS:
                    pending = self.approvals.create(conv.conversation_id, conv.board_id, tc.name, tc.arguments)
                    reply = (
                        f"I am ready to run `{tc.name}` on board `{conv.board_id}`. "
                        f"This will create a new PCB solution without modifying your original file. "
                        f"Please approve action `{pending.action_id}` to proceed."
                    )
                    self.conversations.append_turn(conv, ConversationTurn(role="assistant", content=reply))
                    return {
                        "conversation_id": conv.conversation_id,
                        "board_id": conv.board_id,
                        "solution_id": conv.solution_id,
                        "status": "approval_required",
                        "reply": reply,
                        "content": reply,
                        "tool_results": executed_tools,
                        "pending_approval": {
                            "action_id": pending.action_id,
                            "tool_name": pending.tool_name,
                            "arguments": pending.arguments,
                        },
                        "provider": resp.provider,
                        "model": resp.model,
                        "execution_steps": execution_steps + [f"Requesting approval for {tc.name}"],
                    }

                if tc.name not in READ_ONLY_TOOLS:
                    raise ValueError(f"Unauthorized tool '{tc.name}'.")

                execution_steps.append(f"Executed {tc.name}")
                tool_out = execute_tool(tc.name, tc.arguments, conv.board_id, conv.solution_id)
                executed_tools.append({"tool": tc.name, "arguments": tc.arguments, "result": tool_out})
                messages.append(
                    AIMessage(
                        role="user",
                        content=f"Tool `{tc.name}` returned:\n{json.dumps(tool_out)}",
                    )
                )

        return {
            "conversation_id": conv.conversation_id,
            "board_id": conv.board_id,
            "solution_id": conv.solution_id,
            "status": "max_iterations_reached",
            "reply": "Reached maximum tool-call iterations. Please refine your request.",
            "tool_results": executed_tools,
            "pending_approval": None,
            "execution_steps": execution_steps,
        }

    def handle_deterministic_fallback(
        self,
        board_id: Optional[str],
        message: str,
        conversation_id: Optional[str] = None,
        solution_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Direct deterministic handler when cloud AI provider fails or is unconfigured."""
        effective_board_id = board_id or "__general__"
        conv = self.conversations.get_or_create(effective_board_id, conversation_id, solution_id)
        reply, fallback_tools, fallback_steps = generate_deterministic_reply(
            board_id=board_id,
            message=message,
            solution_id=conv.solution_id,
        )
        self.conversations.append_turn(
            conv,
            ConversationTurn(role="assistant", content=reply, tool_results=fallback_tools),
        )
        return {
            "conversation_id": conv.conversation_id,
            "board_id": conv.board_id,
            "solution_id": conv.solution_id,
            "status": "completed",
            "reply": reply,
            "content": reply,
            "tool_results": fallback_tools,
            "pending_approval": None,
            "provider": "deterministic",
            "model": "nexus-eda-engine",
            "execution_steps": fallback_steps or ["Deterministic EDA Analysis"],
        }
