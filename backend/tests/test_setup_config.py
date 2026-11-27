"""Automated tests for Phase 1 PCB Setup configuration, persistence, validation, and routing enforcement."""
from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board
from backend.app.services.storage import StorageService

client = TestClient(app)


def _load_sample_board(sample_name: str = "simple_routing_board.kicad_pcb") -> str:
    p = Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb")
    with p.open("rb") as f:
        resp = client.post("/api/pcb/upload", files={"file": ("unrouted.kicad_pcb", f, "application/octet-stream")})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return data.get("board_id") or data["board"]["id"]


def test_setup_init_persist_reset_and_isolation():
    b1 = _load_sample_board("simple_routing_board.kicad_pcb")
    b2 = _load_sample_board("simple_routing_board.kicad_pcb")

    r1 = client.get(f"/api/pcb/{b1}/setup")
    assert r1.status_code == 200
    s1 = r1.json()
    assert s1["board_id"] == b1
    assert s1["version"] == 1

    # Update b1
    upd = client.put(
        f"/api/pcb/{b1}/setup",
        json={
            "track_width_mm": 0.42,
            "clearance_mm": 0.25,
            "via_diameter_mm": 0.9,
            "via_drill_mm": 0.45,
            "edge_clearance_mm": 0.35,
            "allowed_layers": ["F.Cu", "B.Cu"],
            "routing_strategy": "deterministic",
            "max_passes": 15,
            "threads": 2,
            "expected_version": s1["version"],
        },
    )
    assert upd.status_code == 200, upd.text
    s1_updated = upd.json()
    assert s1_updated["track_width_mm"] == 0.42
    assert s1_updated["version"] == 2
    assert s1_updated["sources"]["track_width_mm"] == "user_override"

    # b2 remains untouched
    s2 = client.get(f"/api/pcb/{b2}/setup").json()
    assert s2["track_width_mm"] != 0.42

    # Concurrent update with stale version -> 409
    conflict = client.put(
        f"/api/pcb/{b1}/setup",
        json={
            "track_width_mm": 0.50,
            "clearance_mm": 0.25,
            "via_diameter_mm": 0.9,
            "via_drill_mm": 0.45,
            "edge_clearance_mm": 0.35,
            "allowed_layers": ["F.Cu", "B.Cu"],
            "routing_strategy": "deterministic",
            "max_passes": 15,
            "threads": 2,
            "expected_version": 1,
        },
    )
    assert conflict.status_code == 409

    # Reset restores imported/default values
    rst = client.post(f"/api/pcb/{b1}/setup/reset")
    assert rst.status_code == 200
    assert rst.json()["track_width_mm"] == s1["track_width_mm"]


def test_setup_validation_rejects_invalid_values():
    b1 = _load_sample_board("simple_routing_board.kicad_pcb")

    # Negative track width
    r_neg = client.put(f"/api/pcb/{b1}/setup", json={"track_width_mm": -0.1})
    assert r_neg.status_code == 422

    # via_drill >= via_diameter
    r_via = client.put(
        f"/api/pcb/{b1}/setup",
        json={"via_diameter_mm": 0.5, "via_drill_mm": 0.5},
    )
    assert r_via.status_code == 422

    # Empty allowed_layers
    r_layers = client.put(f"/api/pcb/{b1}/setup", json={"allowed_layers": []})
    assert r_layers.status_code == 422


def test_routing_enforces_setup_track_width_and_preserves_original():
    sample_path = Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb")
    orig_bytes = sample_path.read_bytes()
    txt = orig_bytes.decode("utf-8", errors="replace")
    board = PCBParser.from_string(txt, filename=sample_path.name)

    res = route_board(
        board,
        config=RouteConfig(
            trace_width_mm=0.35,
            via_size_mm=0.95,
            via_drill_mm=0.45,
            clearance_mm=0.22,
            max_time_seconds=15.0,
            max_routes=20,
        ),
        original_text=txt,
    )
    assert res.tracks_generated > 0
    assert res.output_kicad_pcb is not None
    routed_board = PCBParser.from_string(res.output_kicad_pcb, filename="routed.kicad_pcb")
    assert any(abs(t.width_mm - 0.35) < 1e-4 for t in routed_board.tracks)
    assert sample_path.read_bytes() == orig_bytes


def test_routing_enforces_allowed_layers_and_edge_clearance():
    from backend.app.pcb.parser import TrackSegment
    from backend.app.pcb.routing.validator import validate_route

    sample_path = Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb")
    txt = sample_path.read_text(encoding="utf-8", errors="replace")
    board = PCBParser.from_string(txt, filename=sample_path.name)

    # Single-layer restriction: F.Cu only -> no B.Cu tracks, no vias
    res = route_board(
        board,
        config=RouteConfig(
            allowed_layers=["F.Cu"],
            edge_clearance_mm=0.30,
            max_time_seconds=10.0,
            max_routes=10,
        ),
        original_text=txt,
    )
    assert res.vias_generated == 0
    if res.output_kicad_pcb:
        routed = PCBParser.from_string(res.output_kicad_pcb, filename="routed.kicad_pcb")
        new_tracks = routed.tracks[len(board.tracks):]
        assert all(t.layer == "F.Cu" for t in new_tracks)

    # Edge clearance validation: track at boundary min_x + 0.05 fails edge_clearance_mm=0.5
    if board.boundary and board.boundary.width > 0:
        bx = board.boundary.min_x + 0.05
        by1 = board.boundary.min_y + 2.0
        by2 = board.boundary.min_y + 4.0
        edge_track = [TrackSegment(x1_mm=bx, y1_mm=by1, x2_mm=bx, y2_mm=by2, width_mm=0.2, layer="F.Cu", net_code=1)]
        ok, _ = validate_route(board, edge_track, [], net_code=1, clearance_mm=0.1, edge_clearance_mm=0.5)
        assert not ok
