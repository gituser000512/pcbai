"""
Comprehensive Unit & Integration Test Suite for PCBai MVP.
"""
from __future__ import annotations

from pathlib import Path
import pytest
from starlette.testclient import TestClient

from app.agents.cooper import CooperAgent, CooperTools
from app.evaluation.comparator import BoardComparator
from app.jobs.manager import JobManager
from app.main import app
from app.pcb.drc import DRCEngine
from app.pcb.dsn_exporter import DSNExporter
from app.pcb.parser import PCBParser
from app.pcb.ses_importer import SESImporter
from app.routing.engine import RoutingEngine
from app.services.storage import StorageService

SAMPLE_PCB = Path("backend/data/samples/simple_routing_board.kicad_pcb")


def test_pcb_parser():
    assert SAMPLE_PCB.is_file(), "Sample board fixture must exist"
    board = PCBParser.from_file(SAMPLE_PCB)
    assert board.filename == "simple_routing_board.kicad_pcb"
    assert len(board.footprints) == 6
    assert len(board.pads) == 6
    assert len(board.nets) >= 4
    assert board.boundary.width_mm == 50.0
    assert board.boundary.height_mm == 30.0
    assert board.unrouted_net_count == 3


def test_dsn_export_and_freerouting(tmp_path):
    board = PCBParser.from_file(SAMPLE_PCB)
    dsn_path = tmp_path / "test_export.dsn"
    DSNExporter.export(board, dsn_path)
    assert dsn_path.is_file()
    assert dsn_path.stat().st_size > 500

    # Execute RoutingEngine
    job_dir = tmp_path / "job_run"
    res = RoutingEngine.run_routing(
        board=board,
        board_file_path=SAMPLE_PCB,
        job_dir=job_dir,
        max_passes=5,
        threads=2,
        strategy="Greedy",
    )
    assert res["success"] is True
    assert Path(res["output_pcb_path"]).is_file()
    assert Path(res["ses_path"]).is_file()

    # Verify routed board
    routed_b = PCBParser.from_file(res["output_pcb_path"])
    assert len(routed_b.tracks) > 0
    assert routed_b.total_track_length_mm > 50.0

    # Verify DRC
    drc = DRCEngine.check_board(routed_b)
    assert drc.completion_percentage == 100.0
    assert drc.unconnected_count == 0


def test_board_comparator(tmp_path):
    board = PCBParser.from_file(SAMPLE_PCB)
    job_dir = tmp_path / "job_comp"
    res = RoutingEngine.run_routing(board, SAMPLE_PCB, job_dir, max_passes=5)
    routed_board = PCBParser.from_file(res["output_pcb_path"])

    comp = BoardComparator.compare(board, routed_board)
    assert comp.completion_delta == 100.0
    assert comp.unconnected_delta == -3
    assert comp.overall_status == "OPTIMAL"


def test_cooper_tools():
    # Load sample into storage
    StorageService.init_dirs()
    meta = StorageService.save_upload("simple_routing_board.kicad_pcb", SAMPLE_PCB.read_bytes())
    bid = meta["board_id"]

    summary = CooperTools.get_board_summary(bid)
    assert summary["component_count"] == 6
    assert summary["unrouted_net_count"] == 3

    nets = CooperTools.inspect_nets(bid)
    assert nets["total_matching_nets"] >= 3

    drc = CooperTools.run_drc(bid)
    assert drc["unconnected_count"] == 3


def test_api_endpoints():
    client = TestClient(app)

    # Health
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "online"

    # Samples — route now returns a list directly
    r = client.get("/api/pcb/samples")
    assert r.status_code == 200
    samples_data = r.json()
    # Accept either list or {"samples": [...]} dict for compatibility
    sample_list = samples_data["samples"] if isinstance(samples_data, dict) else samples_data
    assert len(sample_list) > 0

    # Load sample
    r = client.post("/api/pcb/load_sample/simple_routing_board")
    assert r.status_code == 200
    bid = r.json()["board_id"]

    # Analyze
    r = client.post(f"/api/pcb/{bid}/analyze")
    assert r.status_code == 200
    data = r.json()
    assert data["component_count"] == 6
    assert data["unconnected_count"] == 3

    # Geometry
    r = client.get(f"/api/pcb/{bid}/geometry")
    assert r.status_code == 200
    geom = r.json()
    assert len(geom["pads"]) == 6
    assert len(geom["airwires"]) == 3

    # Cooper chat
    from unittest.mock import patch
    from app.ai.base import AIResponse

    with patch(
        "app.ai.service.AIService.generate",
        return_value=AIResponse(content="Components: 2, Nets: 2.", provider="openai", model="gpt-4o"),
    ):
        r = client.post("/api/assistant/chat", json={"board_id": bid, "message": "Summarize this board"})
    assert r.status_code == 200
    chat_res = r.json()
    assert "Components" in chat_res["content"]
