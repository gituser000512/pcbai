"""Phase 3B integration tests: native-only mode, routing profiles, and FreeRouting isolation."""
from __future__ import annotations

import importlib.util
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.pcb.routing.models import RouteConfig

client = TestClient(app)

_SAMPLE_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (net 0 "")
  (net 1 "SIG1")
  (gr_rect (start 0 0) (end 30 20) (layer "Edge.Cuts") (width 0.1))
  (footprint "R_0603" (layer "F.Cu") (at 5 10)
    (pad "1" smd rect (at 0 0) (size 1.0 0.6) (layers "F.Cu") (net 1 "SIG1")))
  (footprint "R_0603" (layer "F.Cu") (at 15 10)
    (pad "1" smd rect (at 0 0) (size 1.0 0.6) (layers "F.Cu") (net 1 "SIG1")))
)"""


def test_routing_profiles():
    q = RouteConfig.from_profile("quick")
    b = RouteConfig.from_profile("balanced")
    qual = RouteConfig.from_profile("quality")
    assert q.max_time_seconds < b.max_time_seconds < qual.max_time_seconds
    assert q.max_work_budget < b.max_work_budget < qual.max_work_budget


def test_native_only_api_never_invokes_freerouting():
    try:
        spec1 = importlib.util.find_spec("backend.app.routing.engine")
    except ModuleNotFoundError:
        spec1 = None
    try:
        spec2 = importlib.util.find_spec("backend.app.routing.router_engine")
    except ModuleNotFoundError:
        spec2 = None
    assert spec1 is None
    assert spec2 is None

    up = client.post(
        "/api/pcb/upload",
        files={"file": ("test_native.kicad_pcb", _SAMPLE_PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert up.status_code == 200
    board_id = up.json()["board_id"]

    rt = client.post(f"/api/pcb/{board_id}/route", json={"strategy": "deterministic"})
    assert rt.status_code == 200
    data = rt.json()
    assert data["status"] in ("completed", "partially_completed")


def test_health_endpoint():
    res = client.get("/api/health")
    assert res.status_code == 200
