"""Bounded conversation memory for Cooper."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ConversationTurn:
    role: str
    content: str
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    tool_results: List[Dict[str, Any]] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)


@dataclass
class Conversation:
    conversation_id: str
    board_id: str
    solution_id: Optional[str] = None
    turns: List[ConversationTurn] = field(default_factory=list)


class ConversationStore:
    def __init__(self, max_turns: int = 20) -> None:
        self._conversations: Dict[str, Conversation] = {}
        self.max_turns = max_turns

    def get_or_create(
        self,
        board_id: str,
        conversation_id: Optional[str] = None,
        solution_id: Optional[str] = None,
    ) -> Conversation:
        if conversation_id and conversation_id in self._conversations:
            conv = self._conversations[conversation_id]
            conv.board_id = board_id
            if solution_id is not None:
                conv.solution_id = solution_id
            return conv
        cid = conversation_id or f"conv_{uuid.uuid4().hex[:10]}"
        conv = Conversation(conversation_id=cid, board_id=board_id, solution_id=solution_id)
        self._conversations[cid] = conv
        return conv

    def append_turn(self, conv: Conversation, turn: ConversationTurn) -> None:
        conv.turns.append(turn)
        if len(conv.turns) > self.max_turns:
            conv.turns = conv.turns[-self.max_turns :]
