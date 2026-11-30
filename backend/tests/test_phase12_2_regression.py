"""Phase 12.2 regression tests for KiCad DRC forensic fixes."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pcb.parser import PCBParser, TrackSegment, Via
from app.pcb.routing.validator import validate_route


def _empty_board():
    return PCBParser.from_string(
        '(kicad_pcb (version 20240108) (generator "test") '
        '(layers (0 "F.Cu" signal) (31 "B.Cu" signal)) '
        '(net 0 "") (net 1 "N1") (net 2 "N2"))'
    )


def test_rotated_footprint_pad_coordinates_and_angle():
    """KiCad Y-down CCW rotation: +90 deg footprint rotates (dx, dy) by -90 deg."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "+3V3")
      (footprint "TestFP" (layer "B.Cu")
        (at 145.283319 88.3666 90)
        (property "Reference" "X1")
        (pad "4" smd rect (at -0.88 -1.1) (size 1.4 1.2) (layers "B.Cu" "B.Mask" "B.Paste") (net 1 "+3V3"))
      )
    )"""
    board = PCBParser.from_string(sexp)
    pad = board.footprints[0].pads[0]
    assert abs(pad.x_mm - 144.1833) < 1e-3
    assert abs(pad.y_mm - 89.2466) < 1e-3
    assert pad.rotation_deg == 90.0


def test_through_via_checks_all_copper_layers_including_b_cu():
    """A via tagged ['F.Cu', 'In1.Cu'] must still be validated against B.Cu pads."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "GND")
      (net 2 "VBUS")
      (footprint "L" (layer "B.Cu")
        (at 141.8844 92.5236 270)
        (property "Reference" "L1")
        (pad "2" smd rect (at 0 0) (size 0.875 1.2) (layers "B.Cu" "B.Mask" "B.Paste") (net 2 "VBUS"))
      )
    )"""
    board = PCBParser.from_string(sexp)
    via = Via(x_mm=141.555, y_mm=92.904, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "In1.Cu"], net_code=1)
    ok, err = validate_route(board, [], [via], net_code=1, clearance_mm=0.2)
    assert not ok
    assert "L1.2" in err


def test_same_net_co_located_via_rejected():
    """Hole-to-hole clearance must reject co-located vias even on the same net."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "GND")
      (via (at 10 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))
    )"""
    board = PCBParser.from_string(sexp)
    via = Via(x_mm=10.0, y_mm=10.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1)
    ok, err = validate_route(board, [], [via], net_code=1, clearance_mm=0.2)
    assert not ok
    assert "Hole-to-hole" in err


def test_npth_hole_clearance_rejected():
    """Tracks within 0.25mm of an NPTH drill hole must be rejected."""
    sexp = """(kicad_pcb (version 20240108) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
      (net 0 "")
      (net 1 "GND")
      (footprint "J" (layer "F.Cu")
        (at 10 10)
        (property "Reference" "J1")
        (pad "" np_thru_hole circle (at 0 0) (size 0.65 0.65) (drill 0.65) (layers "*.Cu" "*.Mask"))
      )
    )"""
    board = PCBParser.from_string(sexp)
    tr = TrackSegment(x1_mm=9.0, y1_mm=10.6, x2_mm=11.0, y2_mm=10.6, width_mm=0.25, layer="F.Cu", net_code=1)
    ok, err = validate_route(board, [tr], [], net_code=1, clearance_mm=0.2)
    assert not ok
    assert "Hole clearance" in err


def test_transaction_rejects_cross_net_new_track_short():
    board = _empty_board()
    tracks = [
        TrackSegment(net_code=1, layer="F.Cu", x1_mm=2.0, y1_mm=2.0, x2_mm=8.0, y2_mm=2.0, width_mm=0.2),
        TrackSegment(net_code=2, layer="F.Cu", x1_mm=5.0, y1_mm=0.0, x2_mm=5.0, y2_mm=4.0, width_mm=0.2),
    ]
    ok, err = validate_route(board, tracks, [], net_code=1, clearance_mm=0.2)
    assert not ok
    assert "short circuit" in err.lower() or "clearance" in err.lower()


def test_transaction_rejects_new_via_hole_collision():
    board = _empty_board()
    vias = [
        Via(x_mm=5.0, y_mm=5.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1),
        Via(x_mm=5.1, y_mm=5.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=2),
    ]
    ok, err = validate_route(board, [], vias, net_code=1, clearance_mm=0.2)
    assert not ok
    assert "hole-to-hole" in err.lower() or "clearance" in err.lower()
