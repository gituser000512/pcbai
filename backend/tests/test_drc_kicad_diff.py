"""DRC diff test on Trackball/unrouted.kicad_pcb before and after route_board."""
from __future__ import annotations

from pathlib import Path

from backend.app.pcb.drc import DRCEngine
from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.router import RouteConfig, route_board


def test_drc_kicad_diff_trackball_unrouted() -> None:
    tb_path = (
        Path(__file__).resolve().parents[2]
        / "sample_boards"
        / "lambdakb__trackball-lt6c__lt6c-pcb"
        / "unrouted.kicad_pcb"
    )
    assert tb_path.exists(), f"Missing fixture: {tb_path}"

    raw_text = tb_path.read_text(encoding="utf-8", errors="replace")
    board_before = PCBParser.from_string(raw_text, filename=tb_path.name)
    report_before = DRCEngine.check_board(board_before)

    result = route_board(
        board_before,
        RouteConfig(max_routes=20, max_time_seconds=10.0),
        original_text=raw_text,
    )
    assert result.routes_succeeded > 0
    assert result.output_kicad_pcb is not None

    board_after = PCBParser.from_string(result.output_kicad_pcb, filename="routed.kicad_pcb")
    report_after = DRCEngine.check_board(board_after)

    assert report_after.unconnected_count < report_before.unconnected_count
    assert report_after.short_circuit_count <= report_before.short_circuit_count
