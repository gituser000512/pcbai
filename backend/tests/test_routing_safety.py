"""Regression tests for Phase 8 PCB routing geometry safety and short-circuit prevention."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pcb.connectivity import analyze_board_connectivity
from app.pcb.parser import BoardBoundary, DesignRules, Footprint, Net, PCBBoard, Pad, TrackSegment, Via
from app.pcb.routing.router import RouteConfig, route_board
from app.pcb.routing.validator import validate_route


def _make_board(layers=None) -> PCBBoard:
    if layers is None:
        layers = ["F.Cu", "B.Cu"]
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp=[],
        version="20230121",
        generator="test",
        layers=[{"name": l, "type": "signal"} for l in layers],
        boundary=BoardBoundary(min_x=0.0, min_y=0.0, max_x=50.0, max_y=50.0, width_mm=50.0, height_mm=50.0),
        nets={1: Net(code=1, name="NET1"), 2: Net(code=2, name="NET2")},
        footprints=[],
        tracks=[],
        vias=[],
        design_rules=DesignRules(),
    )


def _pad(pad_id, x, y, w, h, shape="rect", layers=None, net_code=1, net_name="NET1", angle=0.0) -> Pad:
    return Pad(
        pad_id=pad_id,
        x_mm=x,
        y_mm=y,
        width_mm=w,
        height_mm=h,
        shape=shape,
        pad_type="smd",
        drill_mm=0.0,
        layers=layers or ["F.Cu"],
        net_code=net_code,
        net_name=net_name,
    )


def _fp(ref: str, pads, x=10.0, y=10.0) -> Footprint:
    return Footprint(reference=ref, value="IC", library_id="lib", layer="F.Cu", x_mm=x, y_mm=y, rotation_deg=0.0, pads=pads)


def test_different_net_tracks_crossing_rejected():
    board = _make_board()
    board.tracks.append(TrackSegment(x1_mm=10.0, y1_mm=5.0, x2_mm=10.0, y2_mm=15.0, width_mm=0.25, layer="F.Cu", net_code=1))
    new_tr = [TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=15.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=2)]
    ok, err = validate_route(board, new_tr, [], net_code=2, clearance_mm=0.2)
    assert not ok
    assert "Short" in err or "Clearance" in err


def test_tracks_violating_clearance_without_crossing_rejected():
    board = _make_board()
    board.tracks.append(TrackSegment(x1_mm=10.0, y1_mm=10.0, x2_mm=20.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1))
    new_tr = [TrackSegment(x1_mm=10.0, y1_mm=10.35, x2_mm=20.0, y2_mm=10.35, width_mm=0.25, layer="F.Cu", net_code=2)]
    ok, err = validate_route(board, new_tr, [], net_code=2, clearance_mm=0.2)
    assert not ok
    assert "Clearance" in err


def test_track_too_close_to_rectangular_pad_rejected():
    board = _make_board()
    pad = _pad("1", 10.0, 10.0, 4.0, 1.0, shape="rect", layers=["F.Cu"], net_code=1, net_name="NET1")
    board.footprints.append(_fp("U1", [pad]))
    new_tr = [TrackSegment(x1_mm=12.20, y1_mm=5.0, x2_mm=12.20, y2_mm=15.0, width_mm=0.25, layer="F.Cu", net_code=2)]
    ok, _ = validate_route(board, new_tr, [], net_code=2, clearance_mm=0.2)
    assert not ok


def test_track_too_close_to_rotated_pad_rejected():
    board = _make_board()
    pad = _pad("1", 10.0, 10.0, 1.0, 4.0, shape="rect", layers=["F.Cu"], net_code=1, net_name="NET1")
    board.footprints.append(_fp("U1", [pad]))
    new_tr = [TrackSegment(x1_mm=5.0, y1_mm=12.20, x2_mm=15.0, y2_mm=12.20, width_mm=0.25, layer="F.Cu", net_code=2)]
    ok, _ = validate_route(board, new_tr, [], net_code=2, clearance_mm=0.2)
    assert not ok


def test_track_too_close_to_via_rejected():
    board = _make_board()
    board.vias.append(Via(x_mm=10.0, y_mm=10.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1))
    new_tr = [TrackSegment(x1_mm=5.0, y1_mm=10.50, x2_mm=15.0, y2_mm=10.50, width_mm=0.25, layer="B.Cu", net_code=2)]
    ok, _ = validate_route(board, new_tr, [], net_code=2, clearance_mm=0.2)
    assert not ok


def test_via_too_close_to_pad_rejected():
    board = _make_board()
    pad = _pad("1", 10.0, 10.0, 1.0, 1.0, shape="rect", layers=["F.Cu"], net_code=1, net_name="NET1")
    board.footprints.append(_fp("U1", [pad]))
    new_via = [Via(x_mm=10.85, y_mm=10.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=2)]
    ok, _ = validate_route(board, [], new_via, net_code=2, clearance_mm=0.2)
    assert not ok


def test_via_too_close_to_track_rejected():
    board = _make_board()
    board.tracks.append(TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=15.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1))
    new_via = [Via(x_mm=10.0, y_mm=10.50, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=2)]
    ok, _ = validate_route(board, [], new_via, net_code=2, clearance_mm=0.2)
    assert not ok


def test_different_net_copper_intersection_rejected():
    board = _make_board()
    pad = _pad("1", 10.0, 10.0, 1.0, 1.0, shape="circle", layers=["*.Cu"], net_code=1, net_name="NET1")
    board.footprints.append(_fp("U1", [pad]))
    new_tr = [TrackSegment(x1_mm=8.0, y1_mm=10.0, x2_mm=12.0, y2_mm=10.0, width_mm=0.25, layer="B.Cu", net_code=2)]
    ok, err = validate_route(board, new_tr, [], net_code=2, clearance_mm=0.2)
    assert not ok
    assert "Short" in err


def test_same_net_legal_connection_accepted():
    board = _make_board()
    pad1 = _pad("1", 10.0, 10.0, 1.0, 1.0, shape="circle", layers=["F.Cu"], net_code=1, net_name="NET1")
    board.footprints.append(_fp("U1", [pad1]))
    new_tr = [TrackSegment(x1_mm=10.0, y1_mm=10.0, x2_mm=15.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1)]
    ok, err = validate_route(board, new_tr, [], net_code=1, clearance_mm=0.2)
    assert ok, f"Expected same-net connection to be legal, got: {err}"


def test_multilayer_via_behavior():
    board = _make_board(layers=["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
    board.tracks.append(TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=15.0, y2_mm=10.0, width_mm=0.25, layer="In1.Cu", net_code=1))
    new_via = [Via(x_mm=10.0, y_mm=10.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=2)]
    ok, _ = validate_route(board, [], new_via, net_code=2, clearance_mm=0.2)
    assert not ok


def test_rejected_route_leaves_no_partial_geometry_and_preserves_connectivity():
    board = _make_board()
    p1 = _pad("1", 10.0, 10.0, 1.0, 1.0, shape="rect", layers=["F.Cu"], net_code=1, net_name="NET1")
    p2 = _pad("2", 20.0, 10.0, 1.0, 1.0, shape="rect", layers=["F.Cu"], net_code=1, net_name="NET1")
    blocker = _pad("1", 15.0, 25.0, 1.0, 50.0, shape="rect", layers=["F.Cu"], net_code=2, net_name="NET2")
    board.footprints.append(_fp("U1", [p1, p2]))
    board.footprints.append(_fp("U2", [blocker], x=15.0))

    conn_before = analyze_board_connectivity(board)
    res = route_board(board, RouteConfig(allowed_layers=["F.Cu"], selected_net_ids=[1]))
    assert res.tracks_generated == 0
    assert res.vias_generated == 0
    assert len(board.tracks) == 0
    assert len(board.vias) == 0
    conn_after = analyze_board_connectivity(board)
    assert conn_after["fully_connected_nets"] == conn_before["fully_connected_nets"]
    assert conn_after["incomplete_nets"] == conn_before["incomplete_nets"]
