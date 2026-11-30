"""Unit tests for project-specific rule resolution and fine-pitch pad escape."""
from pathlib import Path

import pytest

from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.pad_escape import generate_escape_candidates
from backend.app.pcb.setup_config import BoardSetupConfig

SAMPLE_DIR = Path("sample_boards")


def _load_setup(board_dir: str) -> BoardSetupConfig:
    d = SAMPLE_DIR / board_dir
    board = PCBParser.from_file(d / "unrouted.kicad_pcb")
    pro = d / "board.kicad_pro"
    dru = d / "board.kicad_dru"
    return BoardSetupConfig.from_board(
        board_id=board_dir,
        board=board,
        project_path=pro if pro.exists() else None,
        dru_path=dru if dru.exists() else None,
    )


def test_usb2speakon_rules_from_kicad_pro():
    cfg = _load_setup("RainbowLabsDE__USB2Speakon__USB2Speakon_PCB")
    assert cfg.clearance_mm == pytest.approx(0.0889, abs=1e-4)
    assert cfg.track_width_mm == pytest.approx(0.0889, abs=1e-4)
    # The project requests a 0.15 mm drill, but KiCad's effective minimum
    # through-hole diameter is 0.30 mm; routing must preserve annular copper.
    assert cfg.via_diameter_mm == pytest.approx(0.5, abs=1e-4)
    assert cfg.via_drill_mm == pytest.approx(0.15, abs=1e-4)
    assert cfg.edge_clearance_mm == pytest.approx(0.30, abs=1e-4)


def test_trackball_inner_vs_outer_dru_rules():
    cfg = _load_setup("lambdakb__trackball-lt6c__lt6c-pcb")
    assert cfg.clearance_mm == pytest.approx(0.20, abs=1e-4)
    eff_outer = cfg.resolve_effective_rules(layer="F.Cu", obj_type="track")
    eff_inner = cfg.resolve_effective_rules(layer="In1.Cu", obj_type="track")
    assert eff_outer.clearance_mm == pytest.approx(0.127, abs=1e-4)
    assert eff_inner.clearance_mm == pytest.approx(0.0889, abs=1e-4)
    assert eff_inner.track_width_mm == pytest.approx(0.0889, abs=1e-4)


def test_zxsizif_netclass_and_u7_qfp_pad_escape():
    d = SAMPLE_DIR / "UzixLS__zx-sizif-512-ext__sizif512ext"
    board = PCBParser.from_file(d / "unrouted.kicad_pcb")
    cfg = _load_setup("UzixLS__zx-sizif-512-ext__sizif512ext")
    assert cfg.clearance_mm == pytest.approx(0.20, abs=1e-4)
    assert cfg.track_width_mm == pytest.approx(0.20, abs=1e-4)

    u7 = next(fp for fp in board.footprints if fp.reference == "U7")
    pad1 = next(p for p in u7.pads if p.number == "1")
    grid = RoutingGrid(
        100.0, 50.0, 250.0, 150.0,
        res_mm=0.25,
        layers=board.copper_layers,
    )
    cands = generate_escape_candidates(
        board, grid, pad1, pad1.net_code,
        trace_width_mm=cfg.track_width_mm,
        clearance_mm=cfg.clearance_mm,
        edge_clearance_mm=cfg.edge_clearance_mm,
        via_dia_mm=cfg.via_diameter_mm,
        via_drill_mm=cfg.via_drill_mm,
    )
    assert len(cands) > 0


def test_usb2speakon_u1_c5_r13_pad_escape():
    d = SAMPLE_DIR / "RainbowLabsDE__USB2Speakon__USB2Speakon_PCB"
    board = PCBParser.from_file(d / "unrouted.kicad_pcb")
    cfg = _load_setup("RainbowLabsDE__USB2Speakon__USB2Speakon_PCB")
    grid = RoutingGrid(
        130.0, 80.0, 170.0, 120.0,
        res_mm=0.25,
        layers=board.copper_layers,
    )
    for ref in ("U1", "C5", "R13"):
        fp = next(f for f in board.footprints if f.reference == ref)
        pad = next(p for p in fp.pads if p.net_code > 0)
        cands = generate_escape_candidates(
            board, grid, pad, pad.net_code,
            trace_width_mm=cfg.track_width_mm,
            clearance_mm=cfg.clearance_mm,
            edge_clearance_mm=cfg.edge_clearance_mm,
            via_dia_mm=cfg.via_diameter_mm,
            via_drill_mm=cfg.via_drill_mm,
        )
        assert len(cands) > 0, f"Expected escape candidates for {ref}"
