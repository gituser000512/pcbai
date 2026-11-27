"""Regression tests for board-edge (Edge.Cuts) clearance in routing grid and validator."""
from __future__ import annotations

from backend.app.pcb.parser import BoardBoundary, PCBBoard, TrackSegment, Via
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.validator import validate_route


def _make_board(min_x: float = 0.0, min_y: float = 0.0, max_x: float = 10.0, max_y: float = 10.0) -> PCBBoard:
    shapes = [
        {"type": "gr_rect", "start": {"x": min_x, "y": min_y}, "end": {"x": max_x, "y": max_y}},
    ]
    boundary = BoardBoundary(
        min_x=min_x,
        min_y=min_y,
        max_x=max_x,
        max_y=max_y,
        width_mm=max_x - min_x,
        height_mm=max_y - min_y,
        shapes=shapes,
    )
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp=[],
        version="20230101",
        generator="test",
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        nets={},
        footprints=[],
        tracks=[],
        vias=[],
        boundary=boundary,
        design_rules={},
    )


def test_routing_grid_blocks_cells_within_edge_clearance() -> None:
    board = _make_board(0.0, 0.0, 10.0, 10.0)
    edge_clearance_mm = 0.5
    trace_width_mm = 0.25
    grid = RoutingGrid.from_board(
        board,
        res_mm=0.25,
        clearance_mm=0.2,
        trace_width_mm=trace_width_mm,
        edge_clearance_mm=edge_clearance_mm,
    )

    # Cell at (0.25, 5.0) is 0.25mm from left edge (< 0.5 + 0.125 = 0.625mm) -> blocked
    gx_near, gy_near = grid.to_grid(0.25, 5.0)
    assert not grid.is_passable(0, gx_near, gy_near, net_code=1)
    assert not grid.is_passable(1, gx_near, gy_near, net_code=1)

    # Cell at (0.5, 5.0) is 0.5mm from left edge (< 0.625mm) -> blocked
    gx_mid, gy_mid = grid.to_grid(0.5, 5.0)
    assert not grid.is_passable(0, gx_mid, gy_mid, net_code=1)

    # Cell at (1.0, 5.0) is 1.0mm from left edge (> 0.625mm) -> passable
    gx_far, gy_far = grid.to_grid(1.0, 5.0)
    assert grid.is_passable(0, gx_far, gy_far, net_code=1)
    assert grid.is_passable(1, gx_far, gy_far, net_code=1)


def test_validate_route_enforces_edge_clearance_for_tracks_and_vias() -> None:
    board = _make_board(0.0, 0.0, 10.0, 10.0)
    edge_clearance_mm = 0.5

    # Track at x=0.3 with width=0.2 -> edge of copper is at 0.2mm from Edge.Cuts (< 0.5mm)
    bad_track = TrackSegment(
        net_code=1,
        layer="F.Cu",
        x1_mm=0.3,
        y1_mm=2.0,
        x2_mm=0.3,
        y2_mm=8.0,
        width_mm=0.2,
    )
    ok, msg = validate_route(board, [bad_track], [], net_code=1, edge_clearance_mm=edge_clearance_mm)
    assert not ok
    assert "clearance" in msg.lower()

    # Track at x=1.0 with width=0.2 -> edge of copper is at 0.9mm from Edge.Cuts (>= 0.5mm)
    good_track = TrackSegment(
        net_code=1,
        layer="F.Cu",
        x1_mm=1.0,
        y1_mm=2.0,
        x2_mm=1.0,
        y2_mm=8.0,
        width_mm=0.2,
    )
    ok, msg = validate_route(board, [good_track], [], net_code=1, edge_clearance_mm=edge_clearance_mm)
    assert ok, msg

    # Via at x=0.5 with size=0.6 -> edge of copper is at 0.2mm from Edge.Cuts (< 0.5mm)
    bad_via = Via(net_code=1, x_mm=0.5, y_mm=5.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"])
    ok, msg = validate_route(board, [], [bad_via], net_code=1, edge_clearance_mm=edge_clearance_mm)
    assert not ok
    assert "clearance" in msg.lower()

    # Via at x=1.0 with size=0.6 -> edge of copper is at 0.7mm from Edge.Cuts (>= 0.5mm)
    good_via = Via(net_code=1, x_mm=1.0, y_mm=5.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"])
    ok, msg = validate_route(board, [], [good_via], net_code=1, edge_clearance_mm=edge_clearance_mm)
    assert ok, msg
