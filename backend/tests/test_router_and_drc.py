import os
import pytest
from backend.app.pcb.parser import KiCadPCB
from backend.app.pcb.writer import write_kicad_pcb_with_routes
from backend.app.analysis.board_analyzer import analyze_board
from backend.app.evaluation.drc_engine import run_design_rule_check
from backend.app.routing.router_engine import execute_pcb_routing


def test_board_analysis():
    board = KiCadPCB.load("data/samples/simple_routing_board.kicad_pcb")
    analysis = analyze_board(board)

    assert analysis["dimensions"]["width_mm"] == 50.0
    assert analysis["dimensions"]["height_mm"] == 30.0
    assert analysis["components"]["total_count"] >= 6
    assert analysis["nets"]["total_count"] >= 3
    assert len(analysis["unconnected_connections"]) >= 3


def test_drc_before_and_after_routing(tmp_path):
    board = KiCadPCB.load("data/samples/simple_routing_board.kicad_pcb")

    # Initial DRC should flag unconnected nets
    initial_violations = run_design_rule_check(board)
    unconnected = [v for v in initial_violations if v.error_type == "unconnected"]
    assert len(unconnected) >= 3, "Expected unconnected violations before routing"

    # Run actual routing engine
    tracks, vias, metrics, logs = execute_pcb_routing(board, grid_resolution_mm=0.5)

    assert len(tracks) > 0, "Router should generate track segments"
    assert metrics.completion_percentage == 100.0, "Simple board should achieve 100% routing"
    assert metrics.unconnected_count == 0

    # Write to a copy of the KiCad PCB file
    routed_pcb_path = str(tmp_path / "simple_routed.kicad_pcb")
    write_kicad_pcb_with_routes(
        "data/samples/simple_routing_board.kicad_pcb",
        routed_pcb_path,
        tracks,
        vias
    )
    assert os.path.exists(routed_pcb_path)

    # Reload generated PCB and run DRC again
    routed_board = KiCadPCB.load(routed_pcb_path)
    post_violations = run_design_rule_check(routed_board)

    # Unconnected nets must now be 0!
    post_unconnected = [v for v in post_violations if v.error_type == "unconnected"]
    assert len(post_unconnected) == 0, "All nets should now be connected"

    # There should be no short circuits
    shorts = [v for v in post_violations if v.error_type == "short"]
    assert len(shorts) == 0, "No short circuits should be introduced by the router"


def test_drc_on_violation_fixture():
    violation_file = "data/samples/sample_drc_violation.kicad_pcb"
    board = KiCadPCB.load(violation_file)
    violations = run_design_rule_check(board)

    # Verify that DRC engine correctly identifies violations
    assert len(violations) > 0
    types = set(v.error_type for v in violations)
    assert "unconnected" in types or "clearance" in types or "track_width" in types
