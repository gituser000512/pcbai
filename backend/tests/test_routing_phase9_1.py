"""Phase 9.1 regression tests: deterministic work budget, 4-layer stack, and net ordering."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pcb.parser import BoardBoundary, DesignRules, Footprint, Net, PCBBoard, Pad
from app.pcb.routing.router import RouteConfig, route_board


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


def _pad(pad_id, x, y, net_code=1, net_name="NET1", layers=None) -> Pad:
    return Pad(
        pad_id=pad_id,
        x_mm=x,
        y_mm=y,
        width_mm=1.0,
        height_mm=1.0,
        shape="rect",
        pad_type="smd",
        drill_mm=0.0,
        layers=layers or ["F.Cu"],
        net_code=net_code,
        net_name=net_name,
    )


def _fp(ref: str, pads, x=10.0, y=10.0) -> Footprint:
    return Footprint(reference=ref, value="IC", library_id="lib", layer="F.Cu", x_mm=x, y_mm=y, rotation_deg=0.0, pads=pads)


def test_deterministic_work_budget_exhaustion():
    board = _make_board()
    board.footprints.append(_fp("U1", [_pad("1", 5.0, 5.0, 1, "NET1"), _pad("2", 45.0, 45.0, 1, "NET1")]))
    res = route_board(board, RouteConfig(max_work_budget=10))
    assert res.termination_reason == "work_budget_exhausted"
    assert res.work_used >= 10


def test_repeated_runs_identical_decisions_and_work():
    board = _make_board()
    board.footprints.append(_fp("U1", [_pad("1", 10.0, 10.0, 1, "NET1"), _pad("2", 20.0, 10.0, 1, "NET1")]))
    r1 = route_board(board, RouteConfig())
    r2 = route_board(board, RouteConfig())
    assert r1.work_used == r2.work_used
    assert r1.tracks_generated == r2.tracks_generated
    assert r1.vias_generated == r2.vias_generated
    assert r1.termination_reason == r2.termination_reason


def test_four_layer_board_uses_inner_layers():
    board = _make_board(layers=["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
    # Pad on In1.Cu only reachable if In1.Cu is in effective layers
    board.footprints.append(_fp("U1", [
        _pad("1", 10.0, 10.0, 1, "NET1", layers=["In1.Cu"]),
        _pad("2", 20.0, 10.0, 1, "NET1", layers=["In1.Cu"]),
    ]))
    res = route_board(board, RouteConfig())
    assert res.routes_succeeded == 1
    assert res.nets_completed == 1


def test_deterministic_net_ordering_shortest_first():
    board = _make_board()
    # NET1: 20mm apart; NET2: 5mm apart -> NET2 should be routed first
    board.footprints.append(_fp("U1", [
        _pad("1", 10.0, 10.0, 1, "NET1"),
        _pad("2", 30.0, 10.0, 1, "NET1"),
        _pad("3", 10.0, 20.0, 2, "NET2"),
        _pad("4", 15.0, 20.0, 2, "NET2"),
    ]))
    res = route_board(board, RouteConfig())
    assert len(res.net_order_log) >= 2
    assert res.net_order_log[0]["net_name"] == "NET2"
    assert res.net_order_log[1]["net_name"] == "NET1"


def test_trackball_routes_under_deterministic_budget():
    from app.pcb.parser import PCBParser
    tb_path = Path(__file__).resolve().parents[2] / "sample_boards" / "lambdakb__trackball-lt6c__lt6c-pcb" / "unrouted.kicad_pcb"
    board = PCBParser.from_file(str(tb_path))
    res = route_board(board, RouteConfig())
    assert res.tracks_generated > 0
    assert res.nets_completed > res.connectivity_before["fully_connected_nets"]
    assert res.termination_reason == "completed"


def test_duplicate_pad_numbers_and_zero_geometry_do_not_stall():
    board = _make_board()
    # U1 has two physical pads both named "14" on NET1, plus a real route on NET2
    board.footprints.append(_fp("U1", [
        _pad("14", 10.0, 10.0, 1, "NET1"),
        _pad("14", 10.58, 10.0, 1, "NET1"),
        _pad("1", 10.0, 20.0, 2, "NET2"),
        _pad("2", 20.0, 20.0, 2, "NET2"),
    ]))
    res = route_board(board, RouteConfig())
    assert res.tracks_generated > 0
    assert res.termination_reason == "completed"
