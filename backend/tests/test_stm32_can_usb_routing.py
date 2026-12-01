"""Regression tests for STM32_CAN_USB full routing and failure-reason reporting."""
from __future__ import annotations

import pathlib
import shutil
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.main import app
from app.pcb.drc import DRCEngine
from app.pcb.parser import PCBParser
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.router import route_board
from app.services.storage import StorageService

client = TestClient(app)


def test_stm32_can_usb_routes_100_percent():
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/unrouted/STM32_CAN_USB_unrouted.kicad_pcb")
    assert pcb_path.is_file(), f"Validation board missing: {pcb_path}"
    text = pcb_path.read_text(encoding="utf-8")
    board = PCBParser.from_string(text, filename=pcb_path.name)

    drc_before = DRCEngine.check_board(board)
    res = route_board(board, RouteConfig(), original_text=text)

    assert res.routes_failed == 0, f"Unexpected failed routes: {[a for a in res.attempts if not a.success]}"
    assert res.routes_succeeded == 9
    assert res.connectivity_after["incomplete_nets"] == 0
    assert res.output_kicad_pcb is not None

    routed_board = PCBParser.from_string(res.output_kicad_pcb, filename="routed.kicad_pcb")
    drc_after = DRCEngine.check_board(routed_board)
    assert drc_after.unconnected_count == 0
    assert drc_after.completion_percentage == 100.0
    assert drc_after.short_circuit_count == 0
    assert drc_after.clearance_violation_count <= drc_before.clearance_violation_count


def test_route_endpoint_exposes_failed_attempts_reasons(tmp_path, monkeypatch):
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/unrouted/STM32_CAN_USB_unrouted.kicad_pcb")
    board_dir = tmp_path / "stm32_fcu_only"
    board_dir.mkdir(parents=True, exist_ok=True)
    dst = board_dir / "STM32_CAN_USB_unrouted.kicad_pcb"
    shutil.copy2(pcb_path, dst)
    monkeypatch.setattr(
        StorageService,
        "get_board_path",
        staticmethod(lambda bid: dst if bid == "stm32_fcu_only" else None),
    )
    def _mock_job_dir(jid: str) -> pathlib.Path:
        d = tmp_path / "jobs" / jid
        d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr(
        StorageService,
        "get_job_dir",
        staticmethod(_mock_job_dir),
    )
    (tmp_path / "jobs").mkdir(parents=True, exist_ok=True)

    # Restrict to single-layer F.Cu so crossed nets cannot complete without vias
    resp = client.post(
        "/api/pcb/stm32_fcu_only/route",
        json={"allowed_layers": ["F.Cu"], "strategy": "balanced"},
    )
    assert resp.status_code == 200
    data = resp.json()
    if data["routes_failed"] > 0:
        assert len(data["failed_attempts"]) == data["routes_failed"]
        for fa in data["failed_attempts"]:
            assert fa["net_name"]
            assert fa["from_ref"] and fa["to_ref"]
            assert fa["reason"]
