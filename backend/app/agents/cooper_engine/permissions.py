"""Action permissions, write-approval workflow, and audit logging for Cooper."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

READ_ONLY_TOOLS = {
    "get_board_summary",
    "analyze_connectivity",
    "inspect_net",
    "get_routing_history",
    "explain_routing_failures",
    "validate_pcb",
    "compare_revisions",
    "get_component_mappings",
    "search_documents",
    "list_engineering_rules",
    "identify_devices_and_validate",
    "inspect_schematic",
    "preview_autofix",
}

WRITE_TOOLS = {"route_pcb", "autofix_pcb"}


@dataclass
class PendingApproval:
    action_id: str
    conversation_id: str
    board_id: str
    tool_name: str
    arguments: Dict[str, Any]
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 600.0)
    status: str = "pending"  # pending, approved, rejected, executed, expired


class ApprovalManager:
    """In-memory store for write-action approvals and audit trail."""

    def __init__(self) -> None:
        self._pending: Dict[str, PendingApproval] = {}
        self.audit_log: List[Dict[str, Any]] = []

    def create(
        self,
        conversation_id: str,
        board_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        ttl_seconds: float = 600.0,
    ) -> PendingApproval:
        now = time.time()
        action = PendingApproval(
            action_id=f"act_{uuid.uuid4().hex[:10]}",
            conversation_id=conversation_id,
            board_id=board_id,
            tool_name=tool_name,
            arguments=arguments,
            created_at=now,
            expires_at=now + ttl_seconds,
        )
        self._pending[action.action_id] = action
        return action

    def get(self, action_id: str) -> Optional[PendingApproval]:
        act = self._pending.get(action_id)
        if act and act.status == "pending" and time.time() > act.expires_at:
            act.status = "expired"
        return act

    def approve_and_consume(self, action_id: str) -> PendingApproval:
        act = self.get(action_id)
        if act is None:
            raise ValueError(f"Approval action '{action_id}' not found.")
        if act.status == "expired":
            raise ValueError(f"Approval action '{action_id}' has expired.")
        if act.status != "pending":
            raise ValueError(f"Approval action '{action_id}' already {act.status}.")
        act.status = "executed"
        self.audit_log.append(
            {
                "action_id": act.action_id,
                "board_id": act.board_id,
                "tool_name": act.tool_name,
                "arguments": act.arguments,
                "status": "executed",
                "timestamp": time.time(),
            }
        )
        return act

    def reject(self, action_id: str) -> PendingApproval:
        act = self.get(action_id)
        if act is None:
            raise ValueError(f"Approval action '{action_id}' not found.")
        if act.status != "pending":
            raise ValueError(f"Approval action '{action_id}' already {act.status}.")
        act.status = "rejected"
        self.audit_log.append(
            {
                "action_id": act.action_id,
                "board_id": act.board_id,
                "tool_name": act.tool_name,
                "arguments": act.arguments,
                "status": "rejected",
                "timestamp": time.time(),
            }
        )
        return act
