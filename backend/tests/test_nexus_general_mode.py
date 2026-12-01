"""Regression tests for NEXUS General Engineering Mode (no board_id) & deterministic fallback."""
from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.ai.base import ConfigurationError
from app.main import app


client = TestClient(app)


def test_nexus_chat_without_board_id_returns_200_or_503():
    r = client.post("/api/assistant/chat", json={"message": "hi"})
    # Must NOT return 400/422 "board_id is required"; returns 200 if LLM succeeds or 503 if upstream provider error
    assert r.status_code in (200, 503)
    if r.status_code == 200:
        data = r.json()
        assert "reply" in data or "message" in data


def test_nexus_chat_explains_signal_plane_protection():
    prompt = "Explain and resolve anomaly: Signal plane of net GND on layer B.Cu will be protected during routing. (ROUTING_SIGNAL_PLANE_PROTECTED)"
    with patch("app.ai.service.AIService.generate", side_effect=ConfigurationError("offline")):
        r = client.post("/api/assistant/chat", json={"message": prompt})
    assert r.status_code == 200
    data = r.json()
    reply = data.get("reply", "") or data.get("content", "")
    assert "ROUTING_SIGNAL_PLANE_PROTECTED" in reply
    assert "GND" in reply
    assert "B.Cu" in reply
    assert "Recommended Actions" in reply


def test_nexus_chat_explains_decoupling_rules():
    prompt = "Explain and resolve anomaly: Decoupling-capacitor rules were skipped because their associated connection could not be routed. Rules skipped (net: source pin -> target pin): • +3V3: U1-5 -> C1-1 (ROUTING_DECOUPLING_CAPACITOR_RULES)"
    with patch("app.ai.service.AIService.generate", side_effect=ConfigurationError("offline")):
        r = client.post("/api/assistant/chat", json={"message": prompt})
    assert r.status_code == 200
    data = r.json()
    reply = data.get("reply", "") or data.get("content", "")
    assert "ROUTING_DECOUPLING_CAPACITOR_RULES" in reply
    assert "U1-5" in reply
    assert "C1-1" in reply


def test_nexus_chat_explains_overlapping_pins():
    prompt = "Explain and resolve anomaly: Pins [J2-SH, J2-SH@1] are overlapping but kept in their net 'GND'. They will be considered as one single pin. (ROUTING_OVERLAPPING_PINS_SAME_NET)"
    with patch("app.ai.service.AIService.generate", side_effect=ConfigurationError("offline")):
        r = client.post("/api/assistant/chat", json={"message": prompt})
    assert r.status_code == 200
    data = r.json()
    reply = data.get("reply", "") or data.get("content", "")
    assert "ROUTING_OVERLAPPING_PINS_SAME_NET" in reply
    assert "J2-SH" in reply
    assert "GND" in reply
