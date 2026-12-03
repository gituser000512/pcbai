"""Automated tests for Step 1 (PathFinder H/V, KiCad DRC parser, Auto-Fix) and Step 2 (Multi-Seed Optimizer)."""
from __future__ import annotations

import pathlib
import shutil
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.main import app
from app.pcb.autofix import AutoFixEngine, PCBIssueAnalyzer
from app.pcb.drc import parse_kicad_cli_drc_json
from app.pcb.parser import PCBParser
from app.pcb.routing.grid import RoutingGrid
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.multi_seed import run_multi_seed_optimization
from app.pcb.routing.pathfinder import find_path
from app.services.storage import StorageService

client = TestClient(app)


def test_pathfinder_hv_layer_bias():
    grid = RoutingGrid(0.0, 0.0, 20.0, 20.0, res_mm=1.0, layers=["F.Cu", "B.Cu"])
    bias = {0: "horizontal", 1: "vertical"}
    # Vertical move on B.Cu (layer 1) should be cheaper than vertical move on F.Cu (layer 0) when starting on B.Cu
    path = find_path(
        grid, 5.0, 2.0, ["F.Cu", "B.Cu"], 5.0, 15.0, ["F.Cu", "B.Cu"],
        net_code=1, via_cost=10.0, turn_cost=0.5, layer_dir_bias=bias, non_preferred_dir_penalty=2.0,
    )
    assert path is not None
    assert all(step[0] == 1 for step in path), "Vertical trace should stay on vertical-biased B.Cu"


def test_parse_kicad_cli_drc_json():
    sample_json = {
        "violations": [
            {
                "type": "clearance",
                "severity": "error",
                "description": "Clearance violation (netclass 'Default' clearance 0.2000 mm; actual 0.1450 mm)",
                "items": [
                    {"description": "Track [GND] on F.Cu", "net": "GND", "layer": "F.Cu", "pos": {"x": 100.5, "y": 55.25}},
                    {"description": "Pad 1 [+3V3] of U1", "net": "+3V3", "layer": "F.Cu", "pos": {"x": 100.7, "y": 55.25}},
                ],
            }
        ],
        "unconnected_items": [
            {
                "net": "/RESET",
                "items": [
                    {"description": "Pad 5 of J1", "net": "/RESET", "pos": {"x": 10.0, "y": 20.0}},
                    {"description": "Pad 10 of U1", "net": "/RESET", "pos": {"x": 14.0, "y": 23.0}},
                ],
            }
        ],
        "schematic_parity": [],
    }
    parsed = parse_kicad_cli_drc_json(sample_json)
    assert parsed["violation_count"] == 1
    assert parsed["violations"][0]["rule_type"] == "clearance"
    assert parsed["violations"][0]["net_a"] == "GND"
    assert parsed["violations"][0]["net_b"] == "+3V3"
    assert parsed["unconnected_count"] == 1
    assert parsed["unconnected_items"][0]["length_mm"] == 5.0


def test_multi_seed_optimization_on_stm32():
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/unrouted/STM32_CAN_USB_unrouted.kicad_pcb")
    text = pcb_path.read_text(encoding="utf-8")
    board = PCBParser.from_string(text, filename=pcb_path.name)

    res = run_multi_seed_optimization(board, base_cfg=RouteConfig(), original_text=text, per_strategy_timeout_seconds=15.0)
    assert res.strategies_run == 5
    assert res.status == "OK"
    assert res.winner is not None
    assert res.winner.is_winner is True
    assert res.winner.is_safe is True
    assert res.winner.new_shorts_count == 0
    assert res.winner.completion_percentage == 100.0
    assert res.winner.unconnected_count == 0
    assert res.winner.drc_report.short_circuit_count == 0


def test_issues_autofix_and_download_workflow(tmp_path, monkeypatch):
    pcb_path = pathlib.Path("data/validation_dataset/STM32F103_CAN/unrouted/STM32_CAN_USB_unrouted.kicad_pcb")
    board_dir = tmp_path / "stm32_autofix"
    board_dir.mkdir(parents=True, exist_ok=True)
    dst = board_dir / "STM32_CAN_USB_unrouted.kicad_pcb"
    shutil.copy2(pcb_path, dst)

    def _mock_job_dir(jid: str) -> pathlib.Path:
        d = tmp_path / "jobs" / jid
        d.mkdir(parents=True, exist_ok=True)
        return d

    monkeypatch.setattr(StorageService, "UPLOADS_DIR", tmp_path)
    monkeypatch.setattr(StorageService, "get_board_path", staticmethod(lambda bid: dst if bid == "stm32_autofix" else None))
    monkeypatch.setattr(StorageService, "get_job_dir", staticmethod(_mock_job_dir))

    # 1. Inspect issues before fixing
    r_issues = client.get("/api/pcb/stm32_autofix/issues")
    assert r_issues.status_code == 200
    issues_data = r_issues.json()
    assert issues_data["summary"]["unconnected_count"] == 10
    assert issues_data["summary"]["auto_fixable_count"] >= 1

    # 2. Apply Auto-Fix -> should route missing airwires & produce downloadable .kicad_pcb
    r_fix = client.post("/api/pcb/stm32_autofix/autofix", json={})
    assert r_fix.status_code == 200
    fix_data = r_fix.json()
    assert fix_data["fixed"] is True
    assert fix_data["after_metrics"]["completion_percentage"] == 100.0
    assert fix_data["after_metrics"]["unconnected_count"] == 0
    assert fix_data["solution_id"].startswith("sol_")

    # 3. Download updated .kicad_pcb
    r_dl = client.get(fix_data["download_url"])
    assert r_dl.status_code == 200
    assert b"(kicad_pcb" in r_dl.content

    # 4. Route with multi_seed strategy via API -> returns multi-seed revisions
    r_route = client.post("/api/pcb/stm32_autofix/route", json={"strategy": "multi_seed", "multi_seed": True})
    assert r_route.status_code == 200
    route_data = r_route.json()
    assert route_data["nets_still_incomplete"] == 0
    assert len(route_data["revisions"]) >= 1
    assert any(rv["is_winner"] for rv in route_data["revisions"])
