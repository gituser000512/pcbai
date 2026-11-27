"""Regression tests for Trackball U1 pad drill offset and U3/board Edge.Cuts clearance."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pcb.parser import PCBParser, TrackSegment
from app.pcb.routing.validator import validate_route


def test_pad_drill_offset_shifts_copper_center():
    """KiCad (drill (offset dx dy)) shifts pad copper center; validator must enforce clearance."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "/MOSI")
      (net 2 "+3.3V")
      (footprint "U" (layer "F.Cu")
        (at 148.25 67.1)
        (property "Reference" "U1")
        (pad "11" smd roundrect (at 8.2 7.62) (size 2.4 1.6) (drill (offset 0.4 0)) (layers "F.Cu") (net 1 "/MOSI"))
      )
    )"""
    board = PCBParser.from_string(sexp)
    pad = board.footprints[0].pads[0]
    # Copper center is 148.25 + 8.2 + 0.4 = 156.85; right edge is 156.85 + 1.2 = 158.05
    assert abs(pad.x_mm - 156.85) < 1e-3
    # Track at x=158.25 with width 0.25 has left edge 158.125 -> 0.075mm clearance (< 0.2mm)
    tr = TrackSegment(x1_mm=158.25, y1_mm=73.6, x2_mm=158.25, y2_mm=74.6, width_mm=0.25, layer="F.Cu", net_code=2)
    ok, err = validate_route(board, [tr], [], net_code=2, clearance_mm=0.2)
    assert not ok
    assert "U1.11" in err


def test_footprint_internal_edge_cuts_rejected():
    """Tracks within 0.5mm of footprint-local Edge.Cuts (e.g. U3 cutout) must be rejected."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "+1V8")
      (gr_rect (start 0 0) (end 50 50) (layer "Edge.Cuts"))
      (footprint "Sensor" (layer "F.Cu")
        (at 25 25)
        (property "Reference" "U3")
        (fp_line (start -2 -2) (end 2 -2) (layer "Edge.Cuts"))
      )
    )"""
    board = PCBParser.from_string(sexp)
    # Track at y=23.2 is 0.2mm from fp_line at y=23.0 (< 0.5mm)
    tr = TrackSegment(x1_mm=22.0, y1_mm=23.2, x2_mm=28.0, y2_mm=23.2, width_mm=0.25, layer="F.Cu", net_code=1)
    ok, err = validate_route(board, [tr], [], net_code=1, clearance_mm=0.2)
    assert not ok
    assert "Edge.Cuts" in err


def test_board_arc_edge_cuts_rejected():
    """Tracks within 0.5mm of a board-level gr_arc on Edge.Cuts must be rejected."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "/BTN1")
      (gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts"))
      (gr_arc (start 40 0) (mid 47.071 2.929) (end 50 10) (layer "Edge.Cuts"))
      (gr_line (start 50 10) (end 50 50) (layer "Edge.Cuts"))
      (gr_line (start 50 50) (end 0 50) (layer "Edge.Cuts"))
      (gr_line (start 0 50) (end 0 0) (layer "Edge.Cuts"))
    )"""
    board = PCBParser.from_string(sexp)
    # Track near arc midpoint (47.071, 2.929) at ~0.25mm distance (< 0.5mm)
    tr = TrackSegment(x1_mm=46.8, y1_mm=3.2, x2_mm=47.0, y2_mm=3.4, width_mm=0.25, layer="F.Cu", net_code=1)
    ok, err = validate_route(board, [tr], [], net_code=1, clearance_mm=0.2)
    assert not ok
    assert "Edge.Cuts" in err
