"""Automated tests for Cooper AI PCB Engineering Agent."""
from __future__ import annotations

import pathlib
import shutil
import sys
import time
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.agents.cooper_engine.agent import CooperOrchestrator
from app.ai.base import AIResponse, AIToolCall
from app.services.storage import StorageService


@pytest.fixture
def trackball_board_id(tmp_path, monkeypatch):
    src = pathlib.Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb")
    board_dir = tmp_path / "trackball_test"
    board_dir.mkdir(parents=True, exist_ok=True)
    dst = board_dir / "unrouted.kicad_pcb"
    shutil.copy2(src, dst)
    monkeypatch.setattr(StorageService, "get_board_path", staticmethod(lambda bid: dst if bid == "trackball_test" else None))
    return "trackball_test"


def test_cooper_board_summary_and_connectivity_on_trackball(trackball_board_id):
    mock_ai = MagicMock()
    mock_ai.generate.side_effect = [
        AIResponse(
            content="",
            provider="openai",
            model="gpt-4o",
            tool_calls=[AIToolCall(id="1", name="get_board_summary", arguments={})],
        ),
        AIResponse(
            content="Trackball board has 28 nets and 0 tracks.",
            provider="openai",
            model="gpt-4o",
        ),
    ]
    cooper = CooperOrchestrator(ai_service=mock_ai)
    res = cooper.handle_chat(board_id=trackball_board_id, message="Tell me about this PCB.")
    assert res["status"] == "completed"
    assert len(res["tool_results"]) == 1
    summary = res["tool_results"][0]["result"]
    assert summary["net_count"] == 28
    assert summary["track_count"] == 0


def test_cooper_inspect_net_gnd(trackball_board_id):
    mock_ai = MagicMock()
    mock_ai.generate.side_effect = [
        AIResponse(
            content="",
            provider="anthropic",
            model="claude-3-7-sonnet",
            tool_calls=[AIToolCall(id="1", name="inspect_net", arguments={"net_query": "GND"})],
        ),
        AIResponse(content="GND has 14 pads and 1 zone.", provider="anthropic", model="claude-3-7-sonnet"),
    ]
    cooper = CooperOrchestrator(ai_service=mock_ai)
    res = cooper.handle_chat(board_id=trackball_board_id, message="Inspect GND.")
    assert res["status"] == "completed"
    gnd = res["tool_results"][0]["result"]
    assert gnd["net_name"] == "GND"
    assert gnd["pad_count"] == 14
    assert gnd["zone_count"] == 1


def test_cooper_write_approval_executes_router_and_audits(trackball_board_id):
    mock_ai = MagicMock()
    mock_ai.generate.return_value = AIResponse(
        content="",
        provider="openai",
        model="gpt-4o",
        tool_calls=[AIToolCall(id="1", name="route_pcb", arguments={"max_routes": 10})],
    )
    cooper = CooperOrchestrator(ai_service=mock_ai)
    res1 = cooper.handle_chat(board_id=trackball_board_id, message="Route the missing connections.")
    assert res1["status"] == "approval_required"
    action_id = res1["pending_approval"]["action_id"]

    res2 = cooper.handle_chat(
        board_id=trackball_board_id,
        message="",
        conversation_id=res1["conversation_id"],
        approve_action_id=action_id,
    )
    assert res2["status"] == "completed"
    assert res2["solution_id"] is not None
    assert res2["tool_results"][0]["result"]["routes_succeeded"] >= 1
    assert len(cooper.approvals.audit_log) == 1
    assert cooper.approvals.audit_log[0]["status"] == "executed"

    # Duplicate approval must fail
    with pytest.raises(ValueError, match="already executed"):
        cooper.handle_chat(
            board_id=trackball_board_id,
            message="",
            conversation_id=res1["conversation_id"],
            approve_action_id=action_id,
        )


def test_cooper_write_rejection(trackball_board_id):
    mock_ai = MagicMock()
    mock_ai.generate.return_value = AIResponse(
        content="",
        provider="openai",
        model="gpt-4o",
        tool_calls=[AIToolCall(id="1", name="route_pcb", arguments={})],
    )
    cooper = CooperOrchestrator(ai_service=mock_ai)
    res1 = cooper.handle_chat(board_id=trackball_board_id, message="Route it.")
    action_id = res1["pending_approval"]["action_id"]
    res2 = cooper.handle_chat(
        board_id=trackball_board_id,
        message="",
        conversation_id=res1["conversation_id"],
        reject_action_id=action_id,
    )
    assert res2["status"] == "rejected"
    assert cooper.approvals.audit_log[-1]["status"] == "rejected"


def test_cooper_loop_limit(trackball_board_id):
    mock_ai = MagicMock()
    mock_ai.generate.return_value = AIResponse(
        content="",
        provider="openai",
        model="gpt-4o",
        tool_calls=[AIToolCall(id="1", name="get_board_summary", arguments={})],
    )
    cooper = CooperOrchestrator(ai_service=mock_ai, max_iterations=2)
    res = cooper.handle_chat(board_id=trackball_board_id, message="Loop forever.")
    assert res["status"] == "max_iterations_reached"


def test_cooper_invalid_board_id():
    mock_ai = MagicMock()
    mock_ai.generate.return_value = AIResponse(
        content="",
        provider="openai",
        model="gpt-4o",
        tool_calls=[AIToolCall(id="1", name="get_board_summary", arguments={})],
    )
    cooper = CooperOrchestrator(ai_service=mock_ai)
    with pytest.raises(ValueError, match="not found"):
        cooper.handle_chat(board_id="nonexistent_board", message="Analyze.")
