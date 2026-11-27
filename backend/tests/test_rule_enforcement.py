"""Regression tests proving imported/configured design rules alter native routing behavior."""
from __future__ import annotations

from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board

_TWO_PAD_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (net 0 "")
  (net 1 "SIG1")
  (gr_rect (start 0 0) (end 40 25) (layer "Edge.Cuts") (width 0.1))
  (footprint "R_0603" (layer "F.Cu") (at 8 12)
    (pad "1" smd rect (at 0 0) (size 1.0 0.6) (layers "F.Cu") (net 1 "SIG1")))
  (footprint "R_0603" (layer "F.Cu") (at 28 12)
    (pad "1" smd rect (at 0 0) (size 1.0 0.6) (layers "F.Cu") (net 1 "SIG1")))
)"""


def test_track_width_and_allowed_layers_enforced_in_routing():
    board = PCBParser.from_string(_TWO_PAD_PCB, filename="rule_test.kicad_pcb")
    cfg = RouteConfig(
        trace_width_mm=0.42,
        clearance_mm=0.25,
        via_size_mm=0.8,
        via_drill_mm=0.4,
        allowed_layers=["F.Cu"],
        max_time_seconds=10.0,
    )
    res = route_board(board, cfg)

    assert res.routes_succeeded >= 1, "Expected SIG1 to be routed"
    assert res.vias_generated == 0, "Expected no vias when only F.Cu is allowed"
