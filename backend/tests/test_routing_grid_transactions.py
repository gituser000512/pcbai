from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.pathfinder import find_path


def test_polygon_marks_boundary_cells_as_blocked():
    grid = RoutingGrid(0, 0, 10, 10, res_mm=1.0, layers=["F.Cu"])
    grid.mark_polygon(0, [(2, 2), (4, 2), (4, 4), (2, 4)], -1)

    # The cell centers at these coordinates lie on the keepout boundary and
    # must not remain routable.
    assert grid.cells[0][2][3] == -1
    assert grid.cells[0][3][2] == -1


def test_occupancy_snapshot_restore_preserves_overlapping_cells_and_holes():
    grid = RoutingGrid(0, 0, 10, 10, res_mm=1.0, layers=["F.Cu", "B.Cu"])
    grid.mark_segment(0, 2, 2, 6, 2, 0.4, 1)
    grid.mark_segment(0, 4, 2, 8, 2, 0.4, 2)
    grid.mark_hole(5, 5, 0.3)
    before = grid.occupancy_snapshot()

    grid.mark_segment(0, 1, 8, 9, 8, 0.4, 3)
    grid.mark_hole(7, 7, 0.3)
    grid.restore_occupancy(before)

    assert grid.cells == before["cells"]
    assert grid.hole_positions == before["hole_positions"]
    assert grid.via_hole_blocked == before["via_hole_blocked"]


def test_snapshot_matches_unmodified_complete_grid_projection():
    a = RoutingGrid(0, 0, 10, 10, res_mm=1.0, layers=["F.Cu", "B.Cu"])
    b = RoutingGrid(0, 0, 10, 10, res_mm=1.0, layers=["F.Cu", "B.Cu"])
    for grid in (a, b):
        grid.mark_segment(0, 2, 2, 6, 2, 0.4, 1)
        grid.mark_segment(0, 4, 2, 8, 2, 0.4, 2)
        grid.mark_hole(5, 5, 0.3)
    snap = a.occupancy_snapshot()
    a.mark_segment(0, 1, 8, 9, 8, 0.4, 3)
    a.restore_occupancy(snap)
    assert a.cells == b.cells
    assert a.via_hole_blocked == b.via_hole_blocked


def test_large_drill_reservation_tracks_occupancy_rollback():
    grid = RoutingGrid(0, 0, 10, 10, res_mm=0.1)
    assert grid.can_place_via(56, 50, 1, 0, 1, via_drill_mm=0.8)
    original = grid.occupancy_snapshot()
    grid.mark_hole(5, 5, 0.4)
    assert grid.can_place_via(57, 50, 1, 0, 1, via_drill_mm=0.4)
    assert not grid.can_place_via(57, 50, 1, 0, 1, via_drill_mm=0.8)
    grid.restore_occupancy(original)
    assert grid.can_place_via(57, 50, 1, 0, 1, via_drill_mm=0.8)


def test_through_via_cannot_cross_blocked_intermediate_copper():
    grid = RoutingGrid(0, 0, 10, 10, layers=["F.Cu", "In1.Cu", "B.Cu"])
    grid.mark_circle(1, 5, 5, 0.6, 2)
    gx, gy = grid.to_grid(5, 5)
    assert grid.is_passable(0, gx, gy, 1)
    assert grid.is_passable(2, gx, gy, 1)
    assert not grid.can_place_via(gx, gy, 1, 0, 2)


def test_blocked_goal_skips_unreachable_search():
    grid = RoutingGrid(0, 0, 10, 10)
    grid.mark_circle(0, 5, 5, 1.0, 2)
    stats = {}
    assert find_path(grid, 1, 1, ["F.Cu"], 5, 5, ["F.Cu"], 1, stats=stats) is None
    assert stats["expansions"] == 0
