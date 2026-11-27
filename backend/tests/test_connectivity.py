"""
Automated unit and regression tests for the deterministic PCB connectivity engine.
"""
from pathlib import Path
import pytest

from backend.app.pcb.parser import (
    PCBBoard,
    BoardBoundary,
    DesignRules,
    Footprint,
    Pad,
    TrackSegment,
    Via,
    Net,
    PCBParser,
)
from backend.app.pcb.connectivity import analyze_board_connectivity


def _pad(pad_id, x, y, w=1.0, h=1.0, shape="rect", pad_type="smd", layers=None, net_code=1, net_name="NET1"):
    return Pad(
        pad_id=pad_id,
        net_code=net_code,
        net_name=net_name,
        pad_type=pad_type,
        shape=shape,
        x_mm=x,
        y_mm=y,
        width_mm=w,
        height_mm=h,
        drill_mm=0.8 if pad_type == "thru_hole" else 0.0,
        layers=layers or ["F.Cu"],
    )


def _fp(ref, pads, rot=0.0):
    return Footprint(
        reference=ref,
        value="VAL",
        library_id="LIB",
        layer="F.Cu",
        x_mm=0.0,
        y_mm=0.0,
        rotation_deg=rot,
        pads=pads,
    )


def _tr(x1, y1, x2, y2, w=0.25, layer="F.Cu", net_code=1):
    return TrackSegment(x1_mm=x1, y1_mm=y1, x2_mm=x2, y2_mm=y2, width_mm=w, layer=layer, net_code=net_code)


def _via(x, y, size=0.8, drill=0.4, layers=None, net_code=1):
    return Via(x_mm=x, y_mm=y, size_mm=size, drill_mm=drill, layers=layers or ["F.Cu", "B.Cu"], net_code=net_code)


def _make_board(footprints=None, tracks=None, vias=None, copper_layers=None) -> PCBBoard:
    lyrs = [{"name": l, "type": "signal"} for l in (copper_layers or ["F.Cu", "B.Cu"])]
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp=[],
        version="20240108",
        generator="pcbnew",
        layers=lyrs,
        boundary=BoardBoundary(0.0, 0.0, 100.0, 100.0, 100.0, 100.0),
        nets={1: Net(1, "NET1"), 2: Net(2, "NET2")},
        footprints=footprints or [],
        tracks=tracks or [],
        vias=vias or [],
        design_rules=DesignRules(),
    )


def test_1_two_pads_connected_by_track():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0)])
    fp2 = _fp("R2", [_pad("1", 10.0, 0.0)])
    res = analyze_board_connectivity(_make_board([fp1, fp2], [_tr(0.0, 0.0, 10.0, 0.0)]))
    assert res["fully_connected_nets"] == 1
    assert res["incomplete_nets"] == 0


def test_2_two_pads_separated_by_unrouted_gap():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0)])
    fp2 = _fp("R2", [_pad("1", 10.0, 0.0)])
    res = analyze_board_connectivity(_make_board([fp1, fp2], []))
    assert res["fully_connected_nets"] == 0
    assert res["incomplete_nets"] == 1
    assert res["missing_connection_candidates"][0]["distance_mm"] == 10.0


def test_3_two_tracks_connected_through_via():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0, layers=["F.Cu"])])
    fp2 = _fp("R2", [_pad("1", 10.0, 0.0, layers=["B.Cu"])])
    t1 = _tr(0.0, 0.0, 5.0, 0.0, layer="F.Cu")
    t2 = _tr(5.0, 0.0, 10.0, 0.0, layer="B.Cu")
    v = _via(5.0, 0.0, layers=["F.Cu", "B.Cu"])
    res = analyze_board_connectivity(_make_board([fp1, fp2], [t1, t2], [v]))
    assert res["fully_connected_nets"] == 1


def test_4_two_tracks_crossing_different_layers_without_via():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0, layers=["F.Cu"])])
    fp2 = _fp("R2", [_pad("1", 5.0, 5.0, layers=["B.Cu"])])
    t1 = _tr(0.0, 0.0, 10.0, 0.0, layer="F.Cu")
    t2 = _tr(5.0, -5.0, 5.0, 5.0, layer="B.Cu")
    res = analyze_board_connectivity(_make_board([fp1, fp2], [t1, t2], []))
    assert res["incomplete_nets"] == 1


def test_5_different_nets_touching_geometrically_never_merge():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0, net_code=1, net_name="NET1")])
    fp2 = _fp("R2", [_pad("1", 0.0, 0.0, net_code=2, net_name="NET2")])
    t1 = _tr(0.0, 0.0, 5.0, 0.0, net_code=1)
    t2 = _tr(0.0, 0.0, 5.0, 0.0, net_code=2)
    res = analyze_board_connectivity(_make_board([fp1, fp2], [t1, t2]))
    assert res["total_nets"] == 2
    assert res["fully_connected_nets"] == 2


def test_6_smd_pad_connectivity():
    fp1 = _fp("U1", [_pad("1", 2.0, 2.0, w=0.6, h=1.2)])
    fp2 = _fp("U2", [_pad("1", 6.0, 2.0, w=0.6, h=1.2)])
    res = analyze_board_connectivity(_make_board([fp1, fp2], [_tr(2.2, 2.5, 5.8, 2.5, w=0.2)]))
    assert res["fully_connected_nets"] == 1


def test_7_thru_hole_pad_connectivity_across_layers():
    fp1 = _fp("J1", [_pad("1", 0.0, 0.0, w=1.6, h=1.6, shape="circle", pad_type="thru_hole", layers=["*.Cu"])])
    fp2 = _fp("J2", [_pad("1", 10.0, 0.0, w=1.6, h=1.6, shape="circle", pad_type="thru_hole", layers=["*.Cu"])])
    res = analyze_board_connectivity(_make_board([fp1, fp2], [_tr(0.0, 0.0, 10.0, 0.0, w=0.3, layer="B.Cu")]))
    assert res["fully_connected_nets"] == 1


def test_8_rotated_footprint_pad_connectivity():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0, w=2.0, h=0.5)], rot=90.0)
    fp2 = _fp("R2", [_pad("1", 0.0, 5.0)])
    res = analyze_board_connectivity(_make_board([fp1, fp2], [_tr(0.0, 0.9, 0.0, 5.0, w=0.2)]))
    assert res["fully_connected_nets"] == 1


def test_9_multiple_disconnected_groups_on_one_net():
    fp1 = _fp("R1", [_pad("1", 0.0, 0.0)])
    fp2 = _fp("R2", [_pad("1", 5.0, 0.0)])
    fp3 = _fp("R3", [_pad("1", 10.0, 0.0)])
    res = analyze_board_connectivity(_make_board([fp1, fp2, fp3], []))
    assert res["incomplete_nets"] == 1
    assert res["nets"][0]["connected_components"] == 3
    assert len(res["missing_connection_candidates"]) == 2


def test_10_four_layer_connectivity():
    fp1 = _fp("U1", [_pad("1", 0.0, 0.0, layers=["F.Cu"])])
    fp2 = _fp("U2", [_pad("1", 10.0, 0.0, layers=["B.Cu"])])
    t1 = _tr(0.0, 0.0, 4.0, 0.0, layer="F.Cu")
    v1 = _via(4.0, 0.0, layers=["F.Cu", "In1.Cu"])
    t2 = _tr(4.0, 0.0, 7.0, 0.0, layer="In1.Cu")
    v2 = _via(7.0, 0.0, layers=["In1.Cu", "B.Cu"])
    t3 = _tr(7.0, 0.0, 10.0, 0.0, layer="B.Cu")
    board = _make_board([fp1, fp2], [t1, t2, t3], [v1, v2], copper_layers=["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
    res = analyze_board_connectivity(board)
    assert res["fully_connected_nets"] == 1


@pytest.mark.parametrize(
    "sample_name",
    [
        "simple_routing_board.kicad_pcb",
        "crossover_board.kicad_pcb",
        "sample_drc_violation.kicad_pcb",
    ],
)
def test_sample_boards_connectivity_regression(sample_name):
    sample_path = Path("data/samples") / sample_name
    assert sample_path.is_file()
    board = PCBParser.from_file(sample_path)
    res = analyze_board_connectivity(board)
    assert res["total_nets"] >= 1
    assert res["total_pads"] >= 2
    assert res["fully_connected_nets"] + res["incomplete_nets"] == res["total_nets"]
