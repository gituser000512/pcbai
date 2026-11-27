"""Phase 1 tests: .kicad_pro, .kicad_dru parsing, setup integration, and round-trip fidelity."""
from __future__ import annotations

from pathlib import Path

from app.pcb.kicad_dru_parser import parse_kicad_dru
from app.pcb.kicad_pro_parser import parse_kicad_pro
from app.pcb.parser import PCBParser
from app.pcb.setup_config import BoardSetupConfig
from app.pcb.routing.kicad_writer import append_routes_to_kicad_pcb


REPO_ROOT = Path(__file__).resolve().parents[2]
TRACKBALL_DIR = REPO_ROOT / "sample_boards" / "lambdakb__trackball-lt6c__lt6c-pcb"
SIMPLE_BOARD = REPO_ROOT / "data" / "samples" / "simple_routing_board.kicad_pcb"


def test_parse_kicad_pro_sample():
    pro_path = TRACKBALL_DIR / "board.kicad_pro"
    assert pro_path.is_file()
    rules = parse_kicad_pro(pro_path)
    assert isinstance(rules.net_classes, dict)
    assert "Default" in rules.net_classes


def test_parse_kicad_dru_sample():
    dru_path = TRACKBALL_DIR / "board.kicad_dru"
    assert dru_path.is_file()
    dru = parse_kicad_dru(dru_path)
    assert dru.version == 1
    assert len(dru.rules) >= 5
    # 3.5mil -> 0.0889mm, 5mil -> 0.127mm
    assert dru.min_track_width_mm is not None
    assert abs(dru.min_track_width_mm - 0.0889) < 1e-4
    assert dru.min_edge_clearance_mm is not None
    assert abs(dru.min_edge_clearance_mm - 0.3) < 1e-4


def test_setup_config_merges_pro_and_dru():
    pcb_path = TRACKBALL_DIR / "board.kicad_pcb"
    pro_path = TRACKBALL_DIR / "board.kicad_pro"
    dru_path = TRACKBALL_DIR / "board.kicad_dru"
    board = PCBParser.from_file(pcb_path)
    cfg = BoardSetupConfig.from_board("trackball_test", board, project_path=pro_path, dru_path=dru_path)
    assert cfg.sources["edge_clearance_mm"] == "kicad_dru"
    assert abs(cfg.edge_clearance_mm - 0.3) < 1e-4
    assert len(cfg.custom_rules) >= 5


def test_round_trip_import_export_fidelity(tmp_path: Path):
    for src in (SIMPLE_BOARD, TRACKBALL_DIR / "board.kicad_pcb"):
        board_orig = PCBParser.from_file(src)
        out_path = tmp_path / src.name
        out_path.write_text(append_routes_to_kicad_pcb(src.read_text(encoding="utf-8"), [], []), encoding="utf-8")
        board_reloaded = PCBParser.from_file(out_path)
        assert len(board_reloaded.footprints) == len(board_orig.footprints)
        assert len(board_reloaded.nets) == len(board_orig.nets)
        assert len(board_reloaded.tracks) == len(board_orig.tracks)
        assert len(board_reloaded.vias) == len(board_orig.vias)
