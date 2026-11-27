import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.pcb.parser import PCBParser


KICAD9_INLINE_BOARD = """(kicad_pcb (version 20241229) (generator "pcbnew")
  (layers
    (0 "F.Cu" signal)
    (31 "B.Cu" signal)
    (44 "Edge.Cuts" user)
  )
  (footprint "Resistor_SMD:R_0603" (layer "F.Cu") (at 10 10)
    (property "Reference" "R1")
    (property "Value" "10k")
    (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "+3V3"))
    (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "/MCU/ADC1_IN4"))
    (pad "3" smd rect (at 2.0 0) (size 0.8 0.9) (layers "F.Cu") (net ""))
  )
  (footprint "Resistor_SMD:R_0603" (layer "F.Cu") (at 20 10)
    (property "Reference" "R2")
    (property "Value" "10k")
    (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "/MCU/ADC1_IN4"))
    (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net "GND"))
  )
  (segment (start 10.8 10) (end 19.2 10) (width 0.2) (layer "F.Cu") (net "/MCU/ADC1_IN4"))
  (via (at 20.8 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
  (zone (net 0) (net_name "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 30 0) (xy 30 20) (xy 0 20)))
  )
)
"""


def test_kicad9_inline_named_nets():
    board = PCBParser.from_string(KICAD9_INLINE_BOARD, "kicad9.kicad_pcb")
    assert len(board.nets) == 3
    names = {n.name: n for n in board.nets.values()}
    assert "+3V3" in names
    assert "/MCU/ADC1_IN4" in names
    assert "GND" in names

    assert names["+3V3"].is_power is True
    assert names["GND"].is_ground is True
    assert names["/MCU/ADC1_IN4"].pad_count == 2
    assert names["/MCU/ADC1_IN4"].track_length_mm > 0
    assert names["GND"].via_count == 1
    assert board.zones[0].net_name == "GND"
    assert board.zones[0].net_code == names["GND"].code

    # Unconnected pad has net_code 0
    r1_pads = [p for f in board.footprints if f.reference == "R1" for p in f.pads]
    assert r1_pads[2].net_code == 0
    assert r1_pads[2].net_name == ""


def test_kicad9_deterministic_net_ids():
    b1 = PCBParser.from_string(KICAD9_INLINE_BOARD, "a.kicad_pcb")
    b2 = PCBParser.from_string(KICAD9_INLINE_BOARD, "b.kicad_pcb")
    assert {n.name: n.code for n in b1.nets.values()} == {n.name: n.code for n in b2.nets.values()}


def test_legacy_and_mixed_net_table():
    legacy = """(kicad_pcb (version 20221018) (generator "pcbnew")
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "")
  (net 1 "GND")
  (net 2 "VCC")
  (footprint "R_0603" (layer "F.Cu") (at 5 5)
    (property "Reference" "R1")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "GND"))
    (pad "2" smd rect (at 2 0) (size 1 1) (layers "F.Cu") (net "SIG_NEW"))
  )
  (segment (start 5 5) (end 7 5) (width 0.2) (layer "F.Cu") (net 1))
)
"""
    board = PCBParser.from_string(legacy, "legacy.kicad_pcb")
    assert board.nets[1].name == "GND"
    assert board.nets[2].name == "VCC"
    sig = [n for n in board.nets.values() if n.name == "SIG_NEW"]
    assert len(sig) == 1
    assert sig[0].code == 3
    assert board.tracks[0].net_code == 1
