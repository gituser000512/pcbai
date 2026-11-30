"""Tests for PlacementAnalyzer HPWL, overlap detection, and congestion scoring."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pcb.parser import KiCadPCB
from app.placement.optimizer import PlacementAnalyzer


SYNTHETIC_PLACEMENT_PCB = """(kicad_pcb (version 20240108) (generator "pcbnew")
  (general (thickness 1.6))
  (layers
    (0 "F.Cu" signal)
    (31 "B.Cu" signal)
    (44 "Edge.Cuts" user)
  )
  (net 0 "")
  (net 1 "SIG_A")
  (gr_rect (start 0 0) (end 50 40) (layer "Edge.Cuts") (width 0.1))
  (footprint "R:R_0805"
    (layer "F.Cu")
    (at 10 10)
    (property "Reference" "R1")
    (pad "1" smd rect (at -1 0) (size 1.0 1.0) (layers "F.Cu") (net 1 "SIG_A"))
    (pad "2" smd rect (at 1 0) (size 1.0 1.0) (layers "F.Cu") (net 0 ""))
  )
  (footprint "R:R_0805"
    (layer "F.Cu")
    (at 10.5 10.5)
    (property "Reference" "R2")
    (pad "1" smd rect (at -1 0) (size 1.0 1.0) (layers "F.Cu") (net 1 "SIG_A"))
    (pad "2" smd rect (at 1 0) (size 1.0 1.0) (layers "F.Cu") (net 0 ""))
  )
  (footprint "R:R_0805"
    (layer "B.Cu")
    (at 10 10)
    (property "Reference" "R3")
    (pad "1" smd rect (at -1 0) (size 1.0 1.0) (layers "B.Cu") (net 1 "SIG_A"))
  )
)
"""


def test_placement_analyzer_detects_same_layer_overlap_and_hpwl(tmp_path: Path) -> None:
    pcb_path = tmp_path / "placement.kicad_pcb"
    pcb_path.write_text(SYNTHETIC_PLACEMENT_PCB, encoding="utf-8")

    board = KiCadPCB.load(str(pcb_path))
    report = PlacementAnalyzer.analyze_board(board)

    assert report.total_components == 3
    assert report.total_hpwl_mm > 0.0
    assert len(report.overlaps_detected) == 1
    overlap = report.overlaps_detected[0]
    assert {overlap["comp1"], overlap["comp2"]} == {"R1", "R2"}
    assert overlap["layer"] == "F.Cu"
    assert report.congestion_score > 0.0
