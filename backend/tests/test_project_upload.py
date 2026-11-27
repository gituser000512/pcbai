"""Tests for multi-file KiCad project upload, rule extraction, and native routing."""
from __future__ import annotations

import json
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)

_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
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

_PRO = json.dumps({
    "board": {
        "design_settings": {
            "rules": {
                "min_track_width": 0.3,
                "min_clearance": 0.25,
                "min_via_diameter": 0.7,
                "min_via_drill": 0.35,
            }
        }
    }
})

_SCH = """(kicad_sch (version 20230121) (generator eeschema)
  (symbol (lib_id "Device:R") (at 10 10 0))
  (label "SIG1" (at 20 10 0))
)"""


def test_quick_upload_pcb_only():
    res = client.post(
        "/api/pcb/upload-project",
        data={"board_name": "QuickBoard", "mode": "quick"},
        files={"pcb_file": ("quick.kicad_pcb", _PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["board_name"] == "QuickBoard"
    assert data["mode"] == "quick"


def test_project_upload_requires_kicad_pro():
    res = client.post(
        "/api/pcb/upload-project",
        data={"board_name": "ProjBoard", "mode": "project"},
        files={"pcb_file": ("proj.kicad_pcb", _PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert res.status_code == 400


def test_project_upload_with_pro_and_sch():
    res = client.post(
        "/api/pcb/upload-project",
        data={"board_name": "FullProj", "mode": "project"},
        files={
            "pcb_file": ("full.kicad_pcb", _PCB.encode("utf-8"), "application/octet-stream"),
            "pro_file": ("full.kicad_pro", _PRO.encode("utf-8"), "application/json"),
            "sch_file": ("full.kicad_sch", _SCH.encode("utf-8"), "application/octet-stream"),
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["board_name"] == "FullProj"
    assert data["schematic_summary"]["symbol_count"] == 1
    assert data["schematic_summary"]["label_count"] == 1

    # Verify .kicad_pro rules were persisted to BoardSetupConfig
    setup_res = client.get(f"/api/pcb/{data['board_id']}/setup")
    assert setup_res.status_code == 200
    setup = setup_res.json()
    assert setup["track_width_mm"] == 0.3
    assert setup["clearance_mm"] == 0.25
    assert setup["via_diameter_mm"] == 0.7
    assert setup["via_drill_mm"] == 0.35


def test_project_upload_rejects_invalid_sch_extension():
    res = client.post(
        "/api/pcb/upload-project",
        data={"board_name": "BadSch", "mode": "project"},
        files={
            "pcb_file": ("bad.kicad_pcb", _PCB.encode("utf-8"), "application/octet-stream"),
            "pro_file": ("bad.kicad_pro", _PRO.encode("utf-8"), "application/json"),
            "sch_file": ("bad.txt", b"not a schematic", "text/plain"),
        },
    )
    assert res.status_code == 400
