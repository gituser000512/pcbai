"""Phase 9.1 regression tests: deterministic work budget, 4-layer stack, and net ordering."""
from __future__ import annotations

import sys
from pathlib import Path

from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pcb.parser import BoardBoundary, DesignRules, Footprint, Net, PCBBoard, Pad, TrackSegment, Via
from app.pcb.routing import router
from app.pcb.routing.pad_escape import EscapeCandidate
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


def test_congested_pad_precedes_shorter_open_connection():
    board = _make_board()
    board.footprints.append(_fp("U1", [
        _pad("1", 10.0, 10.0), _pad("2", 15.5, 10.0),
        _pad("3", 10.0, 20.0, 2, "NET2"), _pad("4", 15.0, 20.0, 2, "NET2"),
        _pad("5", 11.0, 10.0, 3, "BLOCKED"),
    ]))
    res = route_board(board, RouteConfig(max_routes=1))
    assert res.net_order_log[0]["net_name"] == "NET1"


def test_unroutable_mst_edge_recovers_with_another_component_endpoint(monkeypatch):
    board = _make_board()
    board.footprints.extend([
        _fp("U1", [_pad("1", 10.0, 10.0), _pad("2", 10.0, 20.0)]),
        _fp("U2", [_pad("1", 20.0, 10.0)]),
    ])
    board.tracks.append(TrackSegment(
        x1_mm=10.0, y1_mm=10.0, x2_mm=10.0, y2_mm=20.0,
        width_mm=0.25, layer="F.Cu", net_code=1, uuid="existing",
    ))
    real_pathfinder = router.find_path

    def block_shortest_edge(grid, start_x, start_y, start_layers, end_x, end_y, end_layers, **kwargs):
        if start_y == end_y == 10.0:
            return None
        return real_pathfinder(grid, start_x, start_y, start_layers, end_x, end_y, end_layers, **kwargs)

    monkeypatch.setattr(router, "find_path", block_shortest_edge)
    monkeypatch.setattr(router, "generate_escape_candidates", lambda *args, **kwargs: [])
    res = route_board(board, RouteConfig(enable_ripup=False))
    assert res.nets_still_incomplete == 0
    assert [(attempt.from_pad, attempt.success) for attempt in res.attempts] == [("1", False), ("2", True)]


def test_ripup_ranks_crossing_segment_and_via_ahead_of_nearby_endpoints():
    crossing = TrackSegment(5, 0, 5, 10, 0.25, "F.Cu", 1, "crossing")
    nearby = TrackSegment(4, 6, 6, 6, 0.25, "F.Cu", 2, "nearby")
    via = Via(x_mm=3, y_mm=5, size_mm=0.8, drill_mm=0.4, layers=["F.Cu", "B.Cu"], net_code=3, uuid="via")
    corridor = LineString([(2, 5), (8, 5)])
    assert router._rank_ripup_nets([crossing, nearby], [via], {1, 2, 3}, [corridor]) == [3, 1, 2]
    assert router._rank_ripup_nets([crossing, nearby], [via], {1, 2}, [corridor], {2: 1}) == [2, 1]


def test_pad_escape_via_survives_commit(monkeypatch):
    board = _make_board()
    board.footprints.append(_fp("U1", [
        _pad("1", 10.0, 10.0), _pad("2", 20.0, 10.0, layers=["B.Cu"]),
    ]))
    breakout = TrackSegment(10.0, 10.0, 11.0, 10.0, 0.25, "F.Cu", 1, "breakout")
    via = Via(x_mm=11.0, y_mm=10.0, size_mm=0.8, drill_mm=0.4, layers=["F.Cu", "B.Cu"], net_code=1, uuid="via")
    real_pathfinder = router.find_path

    def require_escape(grid, start_x, start_y, start_layers, *args, **kwargs):
        if start_layers == ["F.Cu"]:
            return None
        return real_pathfinder(grid, start_x, start_y, start_layers, *args, **kwargs)

    def escapes(board, grid, pad, net_code, **kwargs):
        assert kwargs["via_dia_mm"] == 0.8
        assert kwargs["via_drill_mm"] == 0.4
        if pad.pad_id == "1":
            return [EscapeCandidate("B.Cu", 11.0, 10.0, [breakout], 1.0, [via])]
        return [EscapeCandidate("B.Cu", 20.0, 10.0, [], 0.0)]

    monkeypatch.setattr(router, "find_path", require_escape)
    monkeypatch.setattr(router, "generate_escape_candidates", escapes)
    res = route_board(board, RouteConfig(enable_ripup=False, via_size_mm=0.8, via_drill_mm=0.4))
    assert res.nets_still_incomplete == 0
    assert res.vias_generated == 1


def test_duplicate_pad_numbers_route_distinct_positions_and_layers():
    board = _make_board()
    board.footprints.extend([
        _fp("U1", [_pad("1", 10.0, 10.0)]),
        _fp("J1", [
            _pad("2", 15.0, 10.0),
            _pad("2", 15.0, 10.0, layers=["B.Cu"]),
            _pad("2", 20.0, 10.0),
        ]),
    ])
    res = route_board(board, RouteConfig(enable_ripup=False))
    assert len(res.connectivity_before["missing_connection_candidates"]) == 3
    assert "_from_pad_key" not in res.connectivity_before["missing_connection_candidates"][0]
    assert res.nets_still_incomplete == 0
    assert res.routes_succeeded == 3


def test_negotiated_pass_keeps_ripup_budget_and_reuses_base_grid(monkeypatch):
    board = _make_board()
    board.footprints.append(_fp("U1", [
        _pad("1", 10.0, 10.0), _pad("2", 20.0, 10.0),
        _pad("3", 15.0, 4.0, 2, "NET2"), _pad("4", 15.0, 16.0, 2, "NET2"),
    ]))
    real_pathfinder = router.find_path

    def block_second_net_while_first_occupies_corridor(grid, *args, **kwargs):
        gx, gy = grid.to_grid(15.0, 10.0)
        if kwargs["net_code"] == 2 and not grid.is_passable(grid.layer_to_idx["F.Cu"], gx, gy, 2):
            return None
        return real_pathfinder(grid, *args, **kwargs)

    monkeypatch.setattr(router, "find_path", block_second_net_while_first_occupies_corridor)
    monkeypatch.setattr(router, "generate_escape_candidates", lambda *args, **kwargs: [])
    res = route_board(board, RouteConfig(max_ripups=2, pathfinder_max_passes=2))
    assert res.nets_still_incomplete == 0
    assert res.ripup_transaction_count == 0
    assert res.grid_rebuild_count == 1


def test_route_result_exposes_bounded_execution_telemetry():
    board = _make_board()
    board.footprints.append(_fp("U1", [_pad("1", 10.0, 10.0), _pad("2", 20.0, 10.0)]))
    res = route_board(board, RouteConfig(max_time_seconds=5, max_work_budget=100_000))
    assert res.telemetry["routing_duration_seconds"] >= 0.0
    assert res.telemetry["grid_construction_seconds"] >= 0.0
    assert res.telemetry["pathfinding_calls"] >= 1
    assert res.telemetry["astar_expanded_nodes"] == res.work_used
    assert res.telemetry["remaining_budget"]["work"] == 100_000 - res.work_used
    assert res.telemetry["termination_reason"] == res.termination_reason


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
