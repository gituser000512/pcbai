"""Regression tests for full-board validation, project rules geometry, and Trackball DRC."""
from __future__ import annotations

from pathlib import Path

from backend.app.pcb.drc import DRCEngine
from backend.app.pcb.parser import (
    BoardBoundary,
    DesignRules,
    Footprint,
    Net,
    PCBBoard,
    Pad,
    TrackSegment,
    PCBParser,
)
from backend.app.pcb.routing.router import RouteConfig, route_board
from backend.app.pcb.routing.validator import validate_board_copper


def _make_two_net_board(trace_width: float = 0.25, clearance: float = 0.2) -> PCBBoard:
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp=[],
        version="20230101",
        generator="test",
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        boundary=BoardBoundary(min_x=0.0, min_y=0.0, max_x=20.0, max_y=20.0, width_mm=20.0, height_mm=20.0),
        design_rules=DesignRules(trace_width_mm=trace_width, clearance_mm=clearance),
        nets={
            1: Net(code=1, name="N1", pad_count=2),
            2: Net(code=2, name="N2", pad_count=2),
        },
        tracks=[],
        vias=[],
        footprints=[
            Footprint(
                reference="U1",
                value="TEST",
                library_id="Test:Part",
                x_mm=5.0,
                y_mm=10.0,
                rotation_deg=0.0,
                layer="F.Cu",
                pads=[
                    Pad(pad_id="1", x_mm=5.0, y_mm=8.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", drill_mm=0.0, layers=["F.Cu"], net_code=1, net_name="N1", footprint_ref="U1"),
                    Pad(pad_id="2", x_mm=5.0, y_mm=12.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", drill_mm=0.0, layers=["F.Cu"], net_code=2, net_name="N2", footprint_ref="U1"),
                ],
            ),
            Footprint(
                reference="U2",
                value="TEST",
                library_id="Test:Part",
                x_mm=15.0,
                y_mm=10.0,
                rotation_deg=0.0,
                layer="F.Cu",
                pads=[
                    Pad(pad_id="1", x_mm=15.0, y_mm=8.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", drill_mm=0.0, layers=["F.Cu"], net_code=1, net_name="N1", footprint_ref="U2"),
                    Pad(pad_id="2", x_mm=15.0, y_mm=12.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", drill_mm=0.0, layers=["F.Cu"], net_code=2, net_name="N2", footprint_ref="U2"),
                ],
            ),
        ],
    )


def test_full_board_validation_rejects_invalid_copper() -> None:
    board = _make_two_net_board()
    # Add a track on net 1 that shorts directly through net 2's pad at (5.0, 12.0)
    board.tracks.append(
        TrackSegment(x1_mm=5.0, y1_mm=8.0, x2_mm=5.0, y2_mm=12.0, width_mm=0.25, layer="F.Cu", net_code=1)
    )
    ok, errors = validate_board_copper(board)
    assert not ok
    assert len(errors) >= 1
    assert any("Short circuit" in e or "Clearance violation" in e for e in errors)


def test_imported_project_rules_affect_generated_geometry() -> None:
    board = _make_two_net_board(trace_width=0.38, clearance=0.25)
    result = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert result.routes_succeeded >= 1
    assert result.tracks_generated >= 1


def test_trackball_drc_no_new_violations() -> None:
    tb_path = (
        Path(__file__).resolve().parents[2]
        / "sample_boards"
        / "lambdakb__trackball-lt6c__lt6c-pcb"
        / "unrouted.kicad_pcb"
    )
    raw_text = tb_path.read_text(encoding="utf-8", errors="replace")
    board_before = PCBParser.from_string(raw_text, filename=tb_path.name)
    report_before = DRCEngine.check_board(board_before)

    result = route_board(
        board_before,
        RouteConfig(max_routes=20, max_time_seconds=10.0),
        original_text=raw_text,
    )
    assert result.routes_succeeded > 0
    assert result.output_kicad_pcb is not None

    board_after = PCBParser.from_string(result.output_kicad_pcb, filename="routed.kicad_pcb")
    report_after = DRCEngine.check_board(board_after)

    assert report_after.unconnected_count < report_before.unconnected_count
    assert report_after.short_circuit_count <= report_before.short_circuit_count
    assert report_after.clearance_violation_count <= report_before.clearance_violation_count
