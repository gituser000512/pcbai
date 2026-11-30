from pathlib import Path

from backend.app.agents import cooper as cooper_mod
from backend.app.agents.cooper import CooperAgent, CooperTools


MINIMAL_KICAD_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
  (general (thickness 1.6))
  (layers
    (0 "F.Cu" signal)
    (31 "B.Cu" signal)
  )
  (net 0 "")
  (net 1 "VCC")
  (gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts"))
  (footprint "Resistor_SMD:R_0603" (layer "F.Cu") (at 5 5)
    (fp_text reference "R1" (at 0 -1.5) (layer "F.SilkS"))
    (pad "1" smd rect (at -0.8 0) (size 0.8 0.8) (layers "F.Cu") (net 1 "VCC"))
    (pad "2" smd rect (at 0.8 0) (size 0.8 0.8) (layers "F.Cu") (net 0 ""))
  )
)
"""

MINIMAL_KICAD_SCH = """(kicad_sch (version 20230121) (generator eeschema)
  (symbol (lib_id "Device:R") (at 100 100 0)
    (property "Reference" "R1" (at 100 98 0))
    (property "Value" "10k" (at 100 102 0))
  )
  (label "VCC" (at 110 100 0))
)
"""


def test_inspect_schematic_without_sch_file(tmp_path: Path, monkeypatch) -> None:
    board_path = tmp_path / "board_only.kicad_pcb"
    board_path.write_text(MINIMAL_KICAD_PCB, encoding="utf-8")

    monkeypatch.setattr(cooper_mod.StorageService, "get_board_path", staticmethod(lambda _bid: board_path))

    result = CooperTools.inspect_schematic("board_only")
    assert result["available"] is False
    assert result["board_id"] == "board_only"


def test_inspect_schematic_with_sch_file(tmp_path: Path, monkeypatch) -> None:
    board_path = tmp_path / "with_sch.kicad_pcb"
    sch_path = tmp_path / "with_sch.kicad_sch"
    board_path.write_text(MINIMAL_KICAD_PCB, encoding="utf-8")
    sch_path.write_text(MINIMAL_KICAD_SCH, encoding="utf-8")

    monkeypatch.setattr(cooper_mod.StorageService, "get_board_path", staticmethod(lambda _bid: board_path))

    result = CooperTools.inspect_schematic("with_sch")
    assert result["available"] is True
    assert result["board_id"] == "with_sch"
    assert "schematic" in result
    assert "correlation" in result
    assert "R1" in result["correlation"]["matched_references"]


def test_inspect_schematic_registered_in_tool_definitions() -> None:
    names = [tool["name"] for tool in CooperAgent.TOOL_DEFINITIONS]
    assert "inspect_schematic" in names


def test_cooper_engine_inspect_schematic(tmp_path: Path, monkeypatch) -> None:
    from backend.app.agents.cooper_engine import tool_executor
    from backend.app.agents.cooper_engine.permissions import READ_ONLY_TOOLS
    from backend.app.agents.cooper_engine.tool_registry import COOPER_TOOLS

    assert "inspect_schematic" in READ_ONLY_TOOLS
    assert any(t.name == "inspect_schematic" for t in COOPER_TOOLS)

    board_path = tmp_path / "engine_sch.kicad_pcb"
    sch_path = tmp_path / "engine_sch.kicad_sch"
    board_path.write_text(MINIMAL_KICAD_PCB, encoding="utf-8")
    sch_path.write_text(MINIMAL_KICAD_SCH, encoding="utf-8")

    monkeypatch.setattr(tool_executor.StorageService, "get_board_path", staticmethod(lambda _bid: board_path))

    result = tool_executor.execute_tool("inspect_schematic", {}, board_id="engine_sch")
    assert result["available"] is True
    assert result["board_id"] == "engine_sch"
    assert "R1" in result["correlation"]["matched_references"]
