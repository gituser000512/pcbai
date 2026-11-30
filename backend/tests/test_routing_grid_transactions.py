from backend.app.pcb.routing.grid import RoutingGrid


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
