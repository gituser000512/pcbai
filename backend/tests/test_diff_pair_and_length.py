"""Tests for differential pair routing and track length matching."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pcb.parser import KiCadPCB
from app.pcb.routing.diff_pair import (
    check_length_matching,
    measure_net_track_length_mm,
    optimize_length_matching,
    route_differential_pair,
)


SYNTHETIC_TWO_PAIR_KICAD_PCB = """(kicad_pcb (version 20240108) (generator "pcbnew")
  (general (thickness 1.6))
  (layers
    (0 "F.Cu" signal)
    (31 "B.Cu" signal)
    (44 "Edge.Cuts" user)
  )
  (net 0 "")
  (net 1 "USB_DP")
  (net 2 "USB_DN")
  (net 3 "ETH_TXP")
  (net 4 "ETH_TXN")
  (gr_rect (start 0 0) (end 40 30) (layer "Edge.Cuts") (width 0.1))
  (footprint "Connector:PinHeader_1x04"
    (layer "F.Cu")
    (at 5 10)
    (property "Reference" "J1")
    (pad "1" smd rect (at 0 0) (size 1.0 1.0) (layers "F.Cu") (net 1 "USB_DP"))
    (pad "2" smd rect (at 0 2) (size 1.0 1.0) (layers "F.Cu") (net 2 "USB_DN"))
    (pad "3" smd rect (at 0 6) (size 1.0 1.0) (layers "F.Cu") (net 3 "ETH_TXP"))
    (pad "4" smd rect (at 0 8) (size 1.0 1.0) (layers "F.Cu") (net 4 "ETH_TXN"))
  )
  (footprint "IC:QFN_4"
    (layer "F.Cu")
    (at 25 10)
    (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (size 1.0 1.0) (layers "F.Cu") (net 1 "USB_DP"))
    (pad "2" smd rect (at 0 2) (size 1.0 1.0) (layers "F.Cu") (net 2 "USB_DN"))
    (pad "3" smd rect (at 0 6) (size 1.0 1.0) (layers "F.Cu") (net 3 "ETH_TXP"))
    (pad "4" smd rect (at 0 8) (size 1.0 1.0) (layers "F.Cu") (net 4 "ETH_TXN"))
  )
)
"""


def test_route_two_differential_pairs_and_length_matching(tmp_path: Path) -> None:
    pcb_path = tmp_path / "two_pairs.kicad_pcb"
    pcb_path.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")

    board = KiCadPCB.load(str(pcb_path))

    board, skew_usb = route_differential_pair(
        board,
        net_p=1,
        net_n=2,
        pair_spacing_mm=0.3,
        track_width_mm=0.25,
        clearance_mm=0.2,
    )
    board, skew_eth = route_differential_pair(
        board,
        net_p=3,
        net_n=4,
        pair_spacing_mm=0.3,
        track_width_mm=0.25,
        clearance_mm=0.2,
    )

    assert measure_net_track_length_mm(board, 1) > 0.0
    assert measure_net_track_length_mm(board, 2) > 0.0
    assert measure_net_track_length_mm(board, 3) > 0.0
    assert measure_net_track_length_mm(board, 4) > 0.0

    usb_match = check_length_matching(board, 1, 2, tolerance_mm=1.0)
    eth_match = check_length_matching(board, 3, 4, tolerance_mm=1.0)

    assert usb_match["skew_mm"] == skew_usb
    assert usb_match["within_tolerance"] is True
    assert eth_match["skew_mm"] == skew_eth
    assert eth_match["within_tolerance"] is True


def test_optimize_length_matching_reduces_skew(tmp_path: Path) -> None:
    pcb_path = tmp_path / "unequal_nets.kicad_pcb"
    pcb_path.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")

    board = KiCadPCB.load(str(pcb_path))
    from app.pcb.parser import TrackSegment

    board.tracks = [
        TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=25.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=5.0, y1_mm=12.0, x2_mm=28.0, y2_mm=12.0, width_mm=0.25, layer="F.Cu", net_code=2),
    ]

    before = check_length_matching(board, 1, 2, tolerance_mm=0.5)
    assert before["skew_mm"] == 3.0
    assert before["within_tolerance"] is False

    matched_board, after = optimize_length_matching(board, 1, 2, tolerance_mm=0.5)
    assert after["skew_mm"] < before["skew_mm"]
    assert after["within_tolerance"] is True
    assert measure_net_track_length_mm(matched_board, 1) > before["length_a_mm"]


def test_optimize_length_matching_large_skew_uses_multiple_jogs(tmp_path: Path) -> None:
    pcb_path = tmp_path / "large_skew.kicad_pcb"
    pcb_path.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")

    board = KiCadPCB.load(str(pcb_path))
    from app.pcb.parser import TrackSegment

    board.tracks = [
        TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=25.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=5.0, y1_mm=12.0, x2_mm=31.0, y2_mm=12.0, width_mm=0.25, layer="F.Cu", net_code=2),
    ]

    before = check_length_matching(board, 1, 2, tolerance_mm=0.5)
    assert before["skew_mm"] == 6.0
    assert before["within_tolerance"] is False

    matched_board, after = optimize_length_matching(board, 1, 2, tolerance_mm=0.5)
    assert after["within_tolerance"] is True
    assert after["skew_mm"] <= 0.5
    assert len(matched_board.tracks) > 2


def test_identify_and_validate_coupled_differential_pair(tmp_path):
    from app.pcb.routing.diff_pair import (
        identify_differential_pairs,
        route_differential_pair,
        validate_differential_pair,
    )

    p = tmp_path / "pair.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))
    pairs = identify_differential_pairs(board)
    assert len(pairs) == 2

    routed, skew = route_differential_pair(
        board,
        net_p=1,
        net_n=2,
        pair_spacing_mm=0.25,
        track_width_mm=0.25,
        clearance_mm=0.2,
        max_skew_mm=0.5,
    )
    val = validate_differential_pair(
        routed,
        net_p=1,
        net_n=2,
        pair_spacing_mm=0.25,
        track_width_mm=0.25,
        max_skew_mm=0.5,
    )
    assert val["valid"] is True, f"Validation failed: {val}"
    assert val["coupled_segments"] > 0
    assert val["spacing_ok"] is True
    assert val["width_ok"] is True
    assert skew <= 0.5


def test_via_aware_and_net_group_length_matching(tmp_path):
    from app.pcb.parser import TrackSegment, Via
    from app.pcb.routing.diff_pair import (
        measure_net_length_mm,
        optimize_net_group_length_matching,
    )

    p = tmp_path / "group.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))
    board.tracks = [
        TrackSegment(x1_mm=5.0, y1_mm=5.0, x2_mm=25.0, y2_mm=5.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=20.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=2),
        TrackSegment(x1_mm=5.0, y1_mm=15.0, x2_mm=22.0, y2_mm=15.0, width_mm=0.25, layer="F.Cu", net_code=3),
    ]
    board.vias = [
        Via(x_mm=20.0, y_mm=10.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=2),
    ]

    # Via-aware length: net 2 has 15.0mm track + 1.6mm via barrel = 16.6mm
    assert abs(measure_net_length_mm(board, 2, board_thickness_mm=1.6) - 16.6) < 1e-4

    tuned, status = optimize_net_group_length_matching(
        board,
        net_codes=[1, 2, 3],
        target_length_mm=20.0,
        tolerance_mm=0.5,
        clearance_mm=0.2,
        board_thickness_mm=1.6,
    )
    assert status["within_tolerance"] is True, f"Group tuning failed: {status}"
    assert status["max_skew_mm"] <= 0.5


def test_differential_pair_does_not_clear_foreign_endpoint_obstacle(tmp_path):
    """Foreign copper near a pair endpoint must block routing and survive rollback."""
    from app.pcb.parser import TrackSegment

    p = tmp_path / "foreign_obstacle.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))
    foreign = TrackSegment(
        x1_mm=4.0, y1_mm=11.0, x2_mm=8.0, y2_mm=11.0,
        width_mm=0.25, layer="F.Cu", net_code=3,
    )
    board.tracks.append(foreign)

    routed, _ = route_differential_pair(board, 1, 2, 0.25, 0.25, 0.2)

    assert board.tracks == [foreign]
    assert foreign in routed.tracks
    assert len(routed.tracks) > 1
