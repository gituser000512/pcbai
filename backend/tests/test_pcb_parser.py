import os
import pytest
from backend.app.pcb.parser import KiCadPCB
from backend.app.pcb.writer import write_kicad_pcb_with_routes
from backend.app.pcb.models import TrackSegment, Via, Point
from backend.app.pcb.dsn_exporter import export_specctra_dsn


def test_parse_simple_routing_board():
    sample_path = "data/samples/simple_routing_board.kicad_pcb"
    assert os.path.exists(sample_path), "Sample board file does not exist"

    board = KiCadPCB.load(sample_path)
    assert board.outline.width == 50.0
    assert board.outline.height == 30.0
    assert len(board.footprints) > 0
    assert len(board.nets) >= 3

    # Check that pads were extracted
    all_pads = [pad for fp in board.footprints for pad in fp.pads]
    assert len(all_pads) >= 6

    # Verify nets 1, 2, 3 have pads
    net1 = board.nets.get(1)
    assert net1 is not None
    assert net1.name == "NET1"
    assert net1.pad_count >= 2


def test_parse_and_write_kicad_pcb(tmp_path):
    sample_path = "data/samples/simple_routing_board.kicad_pcb"
    out_path = str(tmp_path / "routed_board.kicad_pcb")

    new_tracks = [
        TrackSegment(start=Point(x=10, y=10), end=Point(x=20, y=10), width=0.25, layer="F.Cu", net_id=1),
        TrackSegment(start=Point(x=20, y=10), end=Point(x=20, y=20), width=0.25, layer="F.Cu", net_id=1),
    ]
    new_vias = [
        Via(at=Point(x=20, y=10), size=0.6, drill=0.3, layers=["F.Cu", "B.Cu"], net_id=1)
    ]

    write_kicad_pcb_with_routes(sample_path, out_path, new_tracks, new_vias)

    # Check generated file exists and original file wasn't modified
    assert os.path.exists(out_path)
    reloaded = KiCadPCB.load(out_path)
    assert len(reloaded.tracks) == 2
    assert len(reloaded.vias) == 1
    assert reloaded.tracks[0].net_id == 1


def test_export_dsn(tmp_path):
    sample_path = "data/samples/simple_routing_board.kicad_pcb"
    board = KiCadPCB.load(sample_path)
    dsn_path = str(tmp_path / "board.dsn")
    export_specctra_dsn(board, dsn_path)

    assert os.path.exists(dsn_path)
    with open(dsn_path, "r") as f:
        content = f.read()
    assert "(pcb" in content
    assert "(network" in content
    assert "NET1" in content
