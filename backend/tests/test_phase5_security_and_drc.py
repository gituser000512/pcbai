"""Phase 5 security, concurrency, and full-board validation tests."""
from __future__ import annotations

import concurrent.futures
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.pcb.connectivity import analyze_board_connectivity
from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board
from backend.app.pcb.routing.validator import validate_route

client = TestClient(app)

_VALID_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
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


def test_malformed_pcb_upload_rejected():
    res = client.post(
        "/api/pcb/upload",
        files={"file": ("bad.kicad_pcb", b"not a valid kicad pcb", "application/octet-stream")},
    )
    assert res.status_code in (400, 422, 500)


def test_path_traversal_board_id_rejected():
    res = client.get("/api/pcb/%2e%2e%2f%2e%2e%2fetc%2fpasswd/geometry")
    assert res.status_code in (400, 404, 422)


def test_concurrent_routing_requests_isolated():
    def _run_one(idx: int) -> int:
        up = client.post(
            "/api/pcb/upload",
            files={"file": (f"conc_{idx}.kicad_pcb", _VALID_PCB.encode("utf-8"), "application/octet-stream")},
        )
        assert up.status_code == 200
        bid = up.json()["board_id"]
        rt = client.post(f"/api/pcb/{bid}/route", json={"strategy": "deterministic"})
        assert rt.status_code == 200
        return rt.json()["routes_succeeded"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(_run_one, range(3)))
    assert all(r >= 1 for r in results)


def test_full_board_export_and_connectivity_consistency():
    from pathlib import Path
    raw = Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb").read_text(encoding="utf-8", errors="replace")
    b = PCBParser.from_string(raw)
    res = route_board(b, RouteConfig.from_profile("quick"), original_text=raw)
    assert res.routes_succeeded >= 1
    assert res.output_kicad_pcb is not None
    reparsed = PCBParser.from_string(res.output_kicad_pcb)
    conn = analyze_board_connectivity(reparsed)
    assert conn["incomplete_nets"] == res.nets_still_incomplete
