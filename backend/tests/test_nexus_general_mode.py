"""Regression tests for NEXUS General Engineering Mode (no board_id) & Project-Aware Mode."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_nexus_chat_without_board_id_returns_200_or_503():
    r = client.post("/api/assistant/chat", json={"message": "hi"})
    # Must NOT return 400/422 "board_id is required"; returns 200 if LLM configured or 503 if AIError
    assert r.status_code in (200, 503)
    if r.status_code == 200:
        data = r.json()
        assert "reply" in data or "message" in data
