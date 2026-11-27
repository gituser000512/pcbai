import math
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.pcb.setup_config import BoardSetupConfig
from backend.app.services.storage import StorageService

client = TestClient(app)

SAMPLE_KICAD_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
  (general (thickness 1.6))
  (layers
    (0 "F.Cu" signal)
    (31 "B.Cu" signal)
    (44 "Edge.Cuts" user)
  )
  (net 0 "")
  (net 1 "VCC")
  (net 2 "GND")
  (net_class "Default" "This is the default net class."
    (clearance 0.35)
    (trace_width 0.4)
    (via_dia 0.8)
    (via_drill 0.4)
  )
  (gr_rect (start 0 0) (end 50 40) (layer "Edge.Cuts") (width 0.1))
)
"""


def _upload_sample(name: str = "test_board.kicad_pcb") -> str:
    res = client.post(
        "/api/pcb/upload",
        files={"file": (name, SAMPLE_KICAD_PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert res.status_code == 200, res.text
    return res.json()["board_id"]


def test_setup_initializes_from_imported_pcb_and_persists():
    board_id = _upload_sample("board_a.kicad_pcb")
    try:
        r1 = client.get(f"/api/pcb/{board_id}/setup")
        assert r1.status_code == 200
        data = r1.json()
        assert data["track_width_mm"] == 0.4
        assert data["clearance_mm"] == 0.35
        assert data["via_diameter_mm"] == 0.8
        assert data["via_drill_mm"] == 0.4
        assert data["sources"]["track_width_mm"] == "imported"
        assert data["sources"]["edge_clearance_mm"] == "default"
        assert "unsupported_constraints" in data

        # Modify and save
        r2 = client.put(
            f"/api/pcb/{board_id}/setup",
            json={
                "expected_version": data["version"],
                "track_width_mm": 0.5,
                "clearance_mm": 0.25,
                "via_diameter_mm": 0.7,
                "via_drill_mm": 0.35,
                "edge_clearance_mm": 0.6,
                "routing_strategy": "high_effort",
                "max_passes": 25,
                "threads": 8,
            },
        )
        assert r2.status_code == 200
        updated = r2.json()
        assert updated["version"] == data["version"] + 1
        assert updated["track_width_mm"] == 0.5
        assert updated["sources"]["track_width_mm"] == "user_override"

        # Survives reload
        r3 = client.get(f"/api/pcb/{board_id}/setup")
        assert r3.status_code == 200
        assert r3.json()["track_width_mm"] == 0.5

        # Original PCB file is untouched
        board_path = StorageService.get_board_path(board_id)
        assert board_path.read_text(encoding="utf-8") == SAMPLE_KICAD_PCB
    finally:
        b_dir = StorageService.get_board_dir(board_id)
        if b_dir and b_dir.exists():
            shutil.rmtree(b_dir, ignore_errors=True)


def test_independent_configs_and_optimistic_concurrency():
    b1 = _upload_sample("b1.kicad_pcb")
    b2 = _upload_sample("b2.kicad_pcb")
    try:
        s1 = client.get(f"/api/pcb/{b1}/setup").json()
        s2 = client.get(f"/api/pcb/{b2}/setup").json()

        r1 = client.put(
            f"/api/pcb/{b1}/setup",
            json={
                "expected_version": s1["version"],
                "track_width_mm": 0.6,
                "clearance_mm": 0.3,
                "via_diameter_mm": 0.8,
                "via_drill_mm": 0.4,
                "edge_clearance_mm": 0.5,
                "routing_strategy": "default",
                "max_passes": 10,
                "threads": 4,
            },
        )
        assert r1.status_code == 200

        # b2 remains unchanged
        assert client.get(f"/api/pcb/{b2}/setup").json()["track_width_mm"] == s2["track_width_mm"]

        # Stale version on b1 is rejected with 409
        r_conflict = client.put(
            f"/api/pcb/{b1}/setup",
            json={
                "expected_version": s1["version"],
                "track_width_mm": 0.7,
                "clearance_mm": 0.3,
                "via_diameter_mm": 0.8,
                "via_drill_mm": 0.4,
                "edge_clearance_mm": 0.5,
                "routing_strategy": "default",
                "max_passes": 10,
                "threads": 4,
            },
        )
        assert r_conflict.status_code == 409
    finally:
        for bid in (b1, b2):
            b_dir = StorageService.get_board_dir(bid)
            if b_dir and b_dir.exists():
                shutil.rmtree(b_dir, ignore_errors=True)


def test_validation_rejects_invalid_and_non_finite_values():
    with pytest.raises(ValueError):
        BoardSetupConfig(board_id="x", track_width_mm=-0.1)
    with pytest.raises(ValueError):
        BoardSetupConfig(board_id="x", clearance_mm=float("nan"))
    with pytest.raises(ValueError):
        BoardSetupConfig(board_id="x", via_diameter_mm=0.3, via_drill_mm=0.3)
