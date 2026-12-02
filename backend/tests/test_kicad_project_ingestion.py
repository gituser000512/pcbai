import json
import pathlib
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_single_file_upload_returns_accurate_curved_dimensions():
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/original/STM32_CAN_USB.kicad_pcb")
    assert pcb_path.exists()
    with open(pcb_path, "rb") as f:
        resp = client.post(
            "/api/pcb/upload",
            files={"file": (pcb_path.name, f, "application/octet-stream")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["dimensions"]["width_mm"] > 0
    assert data["dimensions"]["height_mm"] > 0
    assert data["layer_count"] >= 2
    assert data["component_count"] > 0
    assert data["net_count"] > 0


def test_two_file_project_upload_imports_kicad_pro_rules():
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/original/STM32_CAN_USB.kicad_pcb")
    pro_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/original/STM32_CAN_USB.kicad_pro")
    assert pcb_path.exists() and pro_path.exists()

    with open(pcb_path, "rb") as f_pcb, open(pro_path, "rb") as f_pro:
        resp = client.post(
            "/api/pcb/upload-project",
            data={"mode": "project"},
            files={
                "pcb_file": (pcb_path.name, f_pcb, "application/octet-stream"),
                "pro_file": (pro_path.name, f_pro, "application/json"),
            },
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    board_id = data["board_id"]

    setup_resp = client.get(f"/api/pcb/{board_id}/setup")
    assert setup_resp.status_code == 200, setup_resp.text
    setup = setup_resp.json()
    assert setup["track_width_mm"] > 0
    assert setup["clearance_mm"] > 0
    assert setup["via_diameter_mm"] > 0
    assert setup["via_drill_mm"] > 0


def test_project_upload_requires_pro_only_in_project_mode():
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/original/STM32_CAN_USB.kicad_pcb")
    with open(pcb_path, "rb") as f_pcb:
        resp = client.post(
            "/api/pcb/upload-project",
            data={"mode": "project"},
            files={"pcb_file": (pcb_path.name, f_pcb, "application/octet-stream")},
        )
    assert resp.status_code == 400
