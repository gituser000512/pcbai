"""Tests for DRCEngine.check_board covering clearance, shorts, board-edge, and unconnected nets."""
from __future__ import annotations

from pathlib import Path

from backend.app.pcb.drc import DRCEngine
from backend.app.pcb.parser import (
    BoardBoundary,
    DesignRules,
    Footprint,
    Net,
    PCBBoard,
    PCBParser,
    Pad,
    TrackSegment,
)


def _make_board(
    *,
    pads: list[Pad] | None = None,
    tracks: list[TrackSegment] | None = None,
    nets: dict[int, Net] | None = None,
    clearance_mm: float = 0.2,
    trace_width_mm: float = 0.2,
) -> PCBBoard:
    boundary = BoardBoundary(
        min_x=0.0,
        min_y=0.0,
        max_x=20.0,
        max_y=20.0,
        width_mm=20.0,
        height_mm=20.0,
        shapes=[{"type": "gr_rect", "start": {"x": 0.0, "y": 0.0}, "end": {"x": 20.0, "y": 20.0}}],
    )
    return PCBBoard(
        filename="synthetic.kicad_pcb",
        raw_sexp=[],
        version="20230101",
        generator="test",
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        nets=nets or {},
        footprints=[Footprint(reference="U1", value="IC", library_id="test", x_mm=10.0, y_mm=10.0, rotation_deg=0.0, layer="F.Cu", pads=pads or [])],
        pads=pads or [],
        tracks=tracks or [],
        vias=[],
        boundary=boundary,
        design_rules=DesignRules(clearance_mm=clearance_mm, trace_width_mm=trace_width_mm),
    )


def test_track_to_track_clearance_violation() -> None:
    nets = {
        1: Net(code=1, name="NET1", pad_count=0),
        2: Net(code=2, name="NET2", pad_count=0),
    }
    # Two parallel 0.2mm-wide tracks at y=5.0 and y=5.3 -> edge-to-edge distance = 0.1mm < 0.2mm
    tracks = [
        TrackSegment(net_code=1, layer="F.Cu", x1_mm=2.0, y1_mm=5.0, x2_mm=8.0, y2_mm=5.0, width_mm=0.2),
        TrackSegment(net_code=2, layer="F.Cu", x1_mm=2.0, y1_mm=5.3, x2_mm=8.0, y2_mm=5.3, width_mm=0.2),
    ]
    board = _make_board(nets=nets, tracks=tracks, clearance_mm=0.2)
    report = DRCEngine.check_board(board)

    assert report.clearance_violation_count >= 1
    assert any(v.rule_type == "clearance" and v.severity == "error" for v in report.violations)


def test_electrical_short_violation() -> None:
    nets = {
        1: Net(code=1, name="NET1", pad_count=0),
        2: Net(code=2, name="NET2", pad_count=0),
    }
    # Two crossing tracks on different nets on F.Cu
    tracks = [
        TrackSegment(net_code=1, layer="F.Cu", x1_mm=2.0, y1_mm=5.0, x2_mm=8.0, y2_mm=5.0, width_mm=0.2),
        TrackSegment(net_code=2, layer="F.Cu", x1_mm=5.0, y1_mm=2.0, x2_mm=5.0, y2_mm=8.0, width_mm=0.2),
    ]
    board = _make_board(nets=nets, tracks=tracks, clearance_mm=0.2)
    report = DRCEngine.check_board(board)

    assert report.short_circuit_count >= 1
    assert any(v.rule_type == "short" and v.severity == "error" for v in report.violations)


def test_npth_drill_is_a_physical_clearance_obstacle() -> None:
    npth = Pad(
        footprint_ref="J1", pad_id="1", x_mm=5.0, y_mm=5.0,
        width_mm=1.2, height_mm=1.2, pad_type="np_thru_hole", shape="circle",
        drill_mm=0.8, layers=["*.Cu"], net_code=0, net_name="",
    )
    track = TrackSegment(
        net_code=1, layer="F.Cu", x1_mm=4.0, y1_mm=5.0,
        x2_mm=6.0, y2_mm=5.0, width_mm=0.2,
    )
    board = _make_board(
        pads=[npth], tracks=[track],
        nets={1: Net(code=1, name="SIGNAL", pad_count=0)},
        clearance_mm=0.2,
    )
    report = DRCEngine.check_board(board)

    assert any("NPTH hole" in v.description for v in report.violations)


def test_board_edge_out_of_bounds_violation() -> None:
    pads = [
        Pad(
            footprint_ref="U1",
            pad_id="1",
            x_mm=25.0,
            y_mm=10.0,
            width_mm=1.0,
            height_mm=1.0,
            pad_type="smd",
            shape="rect",
            drill_mm=0.0,
            layers=["F.Cu"],
            net_code=1,
            net_name="NET1",
        )
    ]
    nets = {1: Net(code=1, name="NET1", pad_count=1)}
    board = _make_board(pads=pads, nets=nets)
    report = DRCEngine.check_board(board)

    assert any(v.rule_type == "out_of_bounds" and v.severity == "warning" for v in report.violations)


def test_unconnected_nets_synthetic_and_sample_boards() -> None:
    pads = [
        Pad(
            footprint_ref="U1",
            pad_id="1",
            x_mm=4.0,
            y_mm=10.0,
            width_mm=1.0,
            height_mm=1.0,
            pad_type="smd",
            shape="rect",
            drill_mm=0.0,
            layers=["F.Cu"],
            net_code=1,
            net_name="SIG",
        ),
        Pad(
            footprint_ref="U1",
            pad_id="2",
            x_mm=12.0,
            y_mm=10.0,
            width_mm=1.0,
            height_mm=1.0,
            pad_type="smd",
            shape="rect",
            drill_mm=0.0,
            layers=["F.Cu"],
            net_code=1,
            net_name="SIG",
        ),
    ]
    nets = {1: Net(code=1, name="SIG", pad_count=2)}
    board = _make_board(pads=pads, nets=nets)
    report = DRCEngine.check_board(board)

    assert report.unconnected_count == 1
    assert any(v.rule_type == "unconnected" and v.severity == "error" for v in report.violations)

    trackball_path = Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb")
    trackball_report = DRCEngine.check_board(PCBParser.from_file(str(trackball_path)))
    assert trackball_report.unconnected_count == 49
    assert trackball_report.error_count == 49

    eurosynth_path = next(Path("sample_boards").glob("*Eurosynth*/unrouted.kicad_pcb"))
    eurosynth_report = DRCEngine.check_board(PCBParser.from_file(str(eurosynth_path)))
    assert eurosynth_report.unconnected_count == 94
    assert eurosynth_report.error_count == 94
