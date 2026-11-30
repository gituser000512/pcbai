"""
Tests for KiCad schematic (.kicad_sch) parser and PCB correlation.
"""
import pytest

from app.pcb.kicad_sch_parser import correlate_schematic_to_pcb, parse_kicad_sch
from app.pcb.models import Footprint, Point


class _DummyBoard:
    def __init__(self, footprints):
        self.footprints = footprints


SAMPLE_SCH = """(kicad_sch (version 20231120) (generator "eeschema")
  (symbol (lib_id "Device:R") (at 100 100 0) (unit 1)
    (property "Reference" "R1" (at 100 95 0))
    (property "Value" "10k" (at 100 105 0))
  )
  (symbol (lib_id "Device:C") (at 120 100 0) (unit 1)
    (property "Reference" "C1" (at 120 95 0))
    (property "Value" "100nF" (at 120 105 0))
  )
  (symbol (lib_id "power:GND") (at 100 120 0) (unit 1)
    (property "Reference" "#PWR01" (at 100 125 0))
    (property "Value" "GND" (at 100 125 0))
  )
  (symbol (lib_id "power:+3V3") (at 120 80 0) (unit 1)
    (property "Reference" "#PWR02" (at 120 75 0))
    (property "Value" "+3V3" (at 120 75 0))
  )
  (label "SDA" (at 110 100 0))
  (global_label "UART_TX" (at 140 100 0))
)
"""


def test_parse_kicad_sch_extracts_all_elements():
    data = parse_kicad_sch(SAMPLE_SCH)

    assert len(data["symbols"]) == 2
    assert {"reference": "R1", "value": "10k", "lib_id": "Device:R"} in data["symbols"]
    assert {"reference": "C1", "value": "100nF", "lib_id": "Device:C"} in data["symbols"]
    assert data["labels"] == ["SDA"]
    assert data["global_labels"] == ["UART_TX"]
    assert data["power_symbols"] == ["power:GND", "power:+3V3"]


def test_parse_kicad_sch_empty():
    data = parse_kicad_sch("")
    assert data == {
        "symbols": [],
        "labels": [],
        "global_labels": [],
        "power_symbols": [],
    }


def test_correlate_schematic_to_pcb():
    sch_data = parse_kicad_sch(SAMPLE_SCH)
    board = _DummyBoard(
        footprints=[
            Footprint(
                id="fp1",
                reference="R1",
                value="10k",
                library_id="Resistor_SMD:R_0603",
                layer="F.Cu",
                at=Point(x=10.0, y=10.0),
            ),
            Footprint(
                id="fp2",
                reference="U1",
                value="ATmega328P",
                library_id="Package_QFP:TQFP-32",
                layer="F.Cu",
                at=Point(x=20.0, y=20.0),
            ),
        ]
    )

    corr = correlate_schematic_to_pcb(sch_data, board)
    assert corr["matched_references"] == ["R1"]
    assert corr["missing_in_pcb"] == ["C1"]
    assert corr["extra_in_pcb"] == ["U1"]
    assert corr["power_nets"] == ["+3V3", "GND"]


def test_parser_models_wires_junctions_hierarchical_labels_and_pin_identity():
    sch = '''(kicad_sch (version 20231120)
      (lib_symbols (symbol "MCU:Demo"
        (symbol "Demo_1_1"
          (pin input line (at 0 0 0) (length 2) (name "DATA") (number "1")))))
      (symbol (lib_id "MCU:Demo") (at 10 10 0) (unit 1)
        (property "Reference" "U1") (property "Value" "Demo"))
      (wire (pts (xy 10 10) (xy 20 10)))
      (junction (at 20 10))
      (hierarchical_label "BUS" (at 20 10 0)))'''

    data = parse_kicad_sch(sch)

    assert data["pins"] == [{"reference": "U1", "number": "1", "name": "DATA", "at": (0.0, 0.0)}]
    assert data["wires"] == [{"points": [(10.0, 10.0), (20.0, 10.0)]}]
    assert data["junctions"] == [(20.0, 10.0)]
    assert data["hierarchical_labels"][0]["name"] == "BUS"
    assert {n["name"] for n in data["nets"]} == {"BUS"}
