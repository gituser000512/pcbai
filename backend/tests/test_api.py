"""
Integration tests for the PCBai FastAPI application.

Tests the full REST API surface:
- Health check
- Sample board listing and loading
- PCB analysis
- Routing job lifecycle
- Solution download
- AI Agent chat
"""
import time
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app

client = TestClient(app)


def test_root():
    """GET /api/health should return JSON with status=online."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"


def test_pcb_samples_and_load():
    # 1. List samples — returns either {"samples": [...]} or a list directly
    resp = client.get("/api/pcb/samples")
    assert resp.status_code == 200
    raw = resp.json()
    samples = raw["samples"] if isinstance(raw, dict) else raw
    assert isinstance(samples, list), f"Expected list of samples, got {type(samples)}"
    assert len(samples) > 0

    sample_name = samples[0]["name"]

    # 2. Load sample via POST /api/pcb/samples/{name}/load
    resp = client.post(f"/api/pcb/samples/{sample_name}/load")
    assert resp.status_code == 200, f"Load failed: {resp.text}"
    board_data = resp.json()["board"]
    board_id = board_data["id"]
    assert board_id.startswith("pcb_"), f"Unexpected board_id: {board_id}"

    # 3. Analyze
    resp = client.post(f"/api/pcb/{board_id}/analyze")
    assert resp.status_code == 200, f"Analyze failed: {resp.text}"
    analysis = resp.json()
    assert "analysis" in analysis or "board_id" in analysis, f"Missing analysis keys: {analysis.keys()}"
    assert "drc_summary" in analysis or "unconnected_count" in analysis, (
        f"Missing DRC keys: {analysis.keys()}"
    )

    # 4. Geometry
    resp = client.get(f"/api/pcb/{board_id}/geometry")
    assert resp.status_code == 200, f"Geometry failed: {resp.text}"
    geo = resp.json()
    assert "boundary" in geo, f"Missing boundary: {geo.keys()}"
    assert "pads" in geo or "footprints" in geo, f"Missing pad/footprint data: {geo.keys()}"

    # 5. Route
    resp = client.post(f"/api/pcb/{board_id}/route")
    assert resp.status_code == 200, f"Route failed: {resp.text}"
    job = resp.json().get("job") or resp.json()
    job_id = job.get("id") or job.get("job_id") or job.get("solution_id") or job.get("board_id")
    assert job_id, f"No job_id in route response: {resp.json()}"
    if job.get("status") in ("completed", "partially_completed"):
        return

    # Wait for routing worker to complete (up to 30s)
    max_wait = 60
    status = "QUEUED"
    for _ in range(max_wait):
        time.sleep(0.5)
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200, f"Job status failed: {resp.text}"
        job_info = resp.json()
        status = job_info.get("status") or job_info.get("state", "UNKNOWN")
        if status in ("COMPLETED", "FAILED"):
            break

    assert status == "COMPLETED", f"Expected job to complete, got {status}"

    # 6. Check logs
    resp = client.get(f"/api/jobs/{job_id}/logs")
    assert resp.status_code == 200, f"Logs failed: {resp.text}"
    logs_data = resp.json()
    logs = logs_data.get("logs") or logs_data.get("entries") or []
    assert len(logs) > 0, "Expected non-empty logs"

    # 7. Check solutions
    resp = client.get(f"/api/pcb/{board_id}/solutions")
    assert resp.status_code == 200, f"Solutions failed: {resp.text}"
    sols_data = resp.json()
    sols = sols_data if isinstance(sols_data, list) else sols_data.get("solutions", [])
    assert len(sols) > 0, "Expected at least one solution"
    sol_id = sols[0].get("id") or sols[0].get("solution_id")
    assert sol_id, f"No solution id: {sols[0]}"

    # 8. Download solution
    resp = client.get(f"/api/solutions/{sol_id}/download")
    assert resp.status_code == 200, f"Download failed: {resp.text}"
    assert len(resp.content) > 0
    assert b"kicad_pcb" in resp.content

    # 9. Cooper AI Agent chat — route is /api/assistant/chat (mocked AIService)
    from unittest.mock import patch
    from app.ai.base import AIResponse

    with patch(
        "app.ai.service.AIService.generate",
        return_value=AIResponse(content="DRC and board summary verified.", provider="openai", model="gpt-4o"),
    ):
        resp = client.post(
            "/api/assistant/chat",
            json={"board_id": board_id, "message": "Can you check DRC and give me a summary?"},
        )
    assert resp.status_code == 200, f"Chat failed: {resp.text}"
    chat_resp = resp.json()
    # Accept "content", "message", or "response" key — the assistant uses "content"
    msg = chat_resp.get("content") or chat_resp.get("message") or chat_resp.get("response") or ""
    assert len(msg) > 0, f"Empty chat response: {chat_resp}"


def test_assistant_chat_unavailable_provider_returns_503():
    from unittest.mock import patch
    from app.ai.base import ProviderError

    with patch("app.ai.service.AIService.generate", side_effect=ProviderError("ollama", "model not found", 404)):
        resp = client.post(
            "/api/assistant/chat",
            json={"board_id": "pcb_any", "message": "Hello"},
        )
    assert resp.status_code == 503
    assert "ollama" in resp.json()["detail"].lower()
