from backend.app.pcb.parser import PCBParser, TrackSegment, Via
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.validator import validate_route


def test_rotated_custom_pad_copper_blocks_tracks_and_vias_outside_anchor():
    board = PCBParser.from_string("""
        (kicad_pcb (version 20240108)
          (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
          (net 1 "ROUTED") (net 2 "PAD")
          (gr_rect (start 0 0) (end 20 20) (stroke (width 0.05) (type default))
                   (fill none) (layer "Edge.Cuts"))
          (footprint "custom" (layer "F.Cu") (at 10 10 90)
            (property "Reference" "U1")
            (pad "1" smd custom (at 0 0 90) (size 0.08 0.08)
              (layers "F.Cu") (net 2 "PAD") (options (anchor rect))
              (primitives (gr_poly (pts (xy 0 -0.3) (xy 2 -0.3) (xy 2 0.3) (xy 0 0.3))
                                    (width 0) (fill yes))))))
    """)
    grid = RoutingGrid.from_board(board)
    gx, gy = grid.to_grid(10.0, 8.5)
    assert not grid.is_passable(grid.layer_to_idx["F.Cu"], gx, gy, 1)
    track = TrackSegment(
        x1_mm=9.0, y1_mm=8.5, x2_mm=11.0, y2_mm=8.5,
        width_mm=0.25, layer="F.Cu", net_code=1, uuid="track",
    )
    via = Via(x_mm=10.0, y_mm=8.5, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1, uuid="via")
    assert validate_route(board, [track], [], 1) == (False, "Short circuit against pad U1.1")
    assert validate_route(board, [], [via], 1) == (False, "Short circuit against pad U1.1")
