import os
from pathlib import Path
import pytest

from app.pcb.parser import PCBParser

SAMPLE_ROOT = Path(__file__).resolve().parents[2] / "sample_boards"

SAMPLE_BOARDS = [
    ("lambdakb__trackball-lt6c__lt6c-pcb", 2, 19, 102, 14),
    ("mzuelch__CATs-Eurosynth__Slimline_Clock_Divider_SMD_Main", 2, 49, 209, 36),
    ("UzixLS__zx-sizif-512-ext__sizif512ext", 2, 156, 2475, 303),
    ("RainbowLabsDE__USB2Speakon__USB2Speakon_PCB", 4, 52, 346, 42),
]


@pytest.mark.parametrize(
    "board_id,expected_copper_layers,expected_footprints,expected_tracks,expected_vias",
    SAMPLE_BOARDS,
)
def test_sample_board_routed_and_unrouted_parse(
    board_id: str,
    expected_copper_layers: int,
    expected_footprints: int,
    expected_tracks: int,
    expected_vias: int,
):
    board_dir = SAMPLE_ROOT / board_id
    routed_path = board_dir / "board.kicad_pcb"
    unrouted_path = board_dir / "unrouted.kicad_pcb"

    assert routed_path.exists(), f"Missing {routed_path}"
    assert unrouted_path.exists(), f"Missing {unrouted_path}"

    routed = PCBParser.from_file(str(routed_path))
    unrouted = PCBParser.from_file(str(unrouted_path))

    for parsed in (routed, unrouted):
        copper = [l for l in parsed.layers if l.get("name", "").endswith(".Cu")]
        assert len(copper) == expected_copper_layers
        assert len(parsed.footprints) == expected_footprints
        assert parsed.boundary is not None
        assert parsed.boundary.width > 0
        assert parsed.boundary.height > 0
        assert len(parsed.nets) > 0

    assert len(routed.tracks) == expected_tracks
    assert len(routed.vias) == expected_vias
    assert len(unrouted.tracks) == 0
    assert len(unrouted.vias) == 0


def test_drill_offset_and_oval_formats():
    pcb_text = """(kicad_pcb (version 20221018) (generator pcbnew)
      (layers
        (0 "F.Cu" signal)
        (31 "B.Cu" signal)
      )
      (net 0 "")
      (footprint "Test:FP" (layer "F.Cu") (at 10 10)
        (pad "1" smd roundrect (at 0 0) (size 2.4 1.6) (drill (offset -0.4 0)) (layers "F.Cu"))
        (pad "2" thru_hole oval (at 2 0) (size 1.6 2.0) (drill oval 0.8 1.2 (offset 0 0)) (layers "*.Cu"))
        (pad "3" thru_hole circle (at 4 0) (size 1.6 1.6) (drill 0.9) (layers "*.Cu"))
      )
    )"""
    board = PCBParser.from_string(pcb_text)
    pads = board.footprints[0].pads
    assert pads[0].drill == 0.0
    assert pads[1].drill == 0.8
    assert pads[2].drill == 0.9
