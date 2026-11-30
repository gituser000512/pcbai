"""Tests for selective routing, region routing, and locked copper preservation."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pcb.parser import KiCadPCB, TrackSegment, Via
from app.pcb.routing.selective import (
    _connection_order,
    _track_key,
    _via_key,
    reroute_selected_nets,
    route_incomplete_nets,
    route_selected_nets,
    route_selected_region,
)
from tests.test_diff_pair_and_length import SYNTHETIC_TWO_PAIR_KICAD_PCB


def test_route_selected_nets_and_preserve_original_copper(tmp_path):
    p = tmp_path / "sel.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))

    orig_track = TrackSegment(x1_mm=1.0, y1_mm=1.0, x2_mm=4.0, y2_mm=1.0, width_mm=0.25, layer="F.Cu", net_code=3)
    board.tracks.append(orig_track)

    routed, summary = route_selected_nets(board, [1])
    assert 1 in summary["routed_nets"]
    assert any(_track_key(tr) == _track_key(orig_track) for tr in routed.tracks)
    assert any(tr.net_code == 1 for tr in routed.tracks)
    assert not any(tr.net_code == 2 for tr in routed.tracks)


def test_connection_order_prioritizes_constrained_nets_deterministically(tmp_path):
    p = tmp_path / "order.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))

    # Net 1 and 2 have equal pad counts/span; net code is the stable tie-break.
    assert _connection_order(board, [2, 1, 2]) == [1, 2]


def test_route_incomplete_nets_and_region_routing(tmp_path):
    p = tmp_path / "inc.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))

    # Route only net 1 first
    b1, _ = route_selected_nets(board, [1])
    # Now route remaining incomplete nets
    b2, summary = route_incomplete_nets(b1)
    assert 1 not in summary["routed_nets"]
    assert 2 in summary["routed_nets"]

    # Region routing on a fresh board: only pads in y=[9, 13] (nets 1 and 2)
    b3, reg_summary = route_selected_region(board, (0.0, 9.0, 30.0, 13.0))
    assert set(reg_summary["routed_nets"]) == {1, 2}
    assert not any(tr.net_code == 3 for tr in b3.tracks)


def test_reroute_selected_nets_preserves_locked_copper(tmp_path):
    p = tmp_path / "lock.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))

    locked_tr = TrackSegment(x1_mm=2.0, y1_mm=2.0, x2_mm=4.0, y2_mm=2.0, width_mm=0.25, layer="F.Cu", net_code=1)
    locked_via = Via(x_mm=2.0, y_mm=2.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1)
    unlocked_tr = TrackSegment(x1_mm=5.0, y1_mm=10.0, x2_mm=25.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1)
    board.tracks.extend([locked_tr, unlocked_tr])
    board.vias.append(locked_via)

    rerouted, summary = reroute_selected_nets(
        board,
        [1],
        locked_track_keys={_track_key(locked_tr)},
        locked_via_keys={_via_key(locked_via)},
    )
    assert 1 in summary["routed_nets"]
    assert any(_track_key(tr) == _track_key(locked_tr) for tr in rerouted.tracks)
    assert any(_via_key(v) == _via_key(locked_via) for v in rerouted.vias)
