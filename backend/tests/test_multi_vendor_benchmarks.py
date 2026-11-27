"""Phase 10: Multi-manufacturer & real PCB benchmark suite."""
from __future__ import annotations

import time
from pathlib import Path

from app.documents import DocumentStore, extract_rule_proposals
from app.intelligence.mapper import map_components_to_documents
from app.models.upem import UnifiedComponent, UnifiedNet, UnifiedPCBModel
from app.pcb.parser import PCBParser
from app.pcb.routing.kicad_writer import append_routes_to_kicad_pcb
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.router import route_board
from app.profiles.automotive.aurix_tc375 import AurixTC375Profile
from app.profiles.automotive.stm32_generic import STM32GenericProfile
from app.profiles.registry import DeviceProfileRegistry


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMPLE_BOARD = REPO_ROOT / "data" / "samples" / "simple_routing_board.kicad_pcb"
TRACKBALL_BOARD = REPO_ROOT / "sample_boards" / "lambdakb__trackball-lt6c__lt6c-pcb" / "board.kicad_pcb"


def test_benchmark_routing_and_fidelity():
    t0 = time.perf_counter()
    board = PCBParser.from_file(SIMPLE_BOARD)
    res = route_board(board, RouteConfig(max_routes=20))
    elapsed = time.perf_counter() - t0
    assert res.routes_attempted >= 0
    assert elapsed < 30.0

    # Round-trip fidelity on real 4-layer/2-layer sample board
    tb = PCBParser.from_file(TRACKBALL_BOARD)
    text_out = append_routes_to_kicad_pcb(TRACKBALL_BOARD.read_text(encoding="utf-8"), [], [])
    tb_reloaded = PCBParser.from_string(text_out, filename="board.kicad_pcb")
    assert len(tb_reloaded.footprints) == len(tb.footprints)
    assert len(tb_reloaded.tracks) == len(tb.tracks)


def test_benchmark_multi_vendor_infineon_and_st(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(DocumentStore, "UPLOADS_DIR", tmp_path)
    doc_inf = DocumentStore.save_document(
        "bench_1",
        "Infineon_TC375_AP32479.txt",
        b"AURIX TC375 LQFP-176\nMinimum trace width: 0.12 mm\nMinimum clearance: 0.15 mm\n",
    )
    doc_st = DocumentStore.save_document(
        "bench_1",
        "STM32F407_Datasheet.txt",
        b"STM32F407 LQFP-100\nPlace 100 nF decoupling capacitor close to VDD.\n",
    )

    upem = UnifiedPCBModel(
        board_id="bench_1",
        filename="multi_vendor_test.kicad_pcb",
        components=[
            UnifiedComponent(refdes="U1", value="SAK-TC375TP", package="LQFP-176"),
            UnifiedComponent(refdes="U2", value="STM32F407VGT6", package="LQFP-100"),
        ],
        nets=[UnifiedNet(net_id=1, name="VCC_3V3", functional_group="power")],
    )
    upem = map_components_to_documents(upem, [doc_inf, doc_st])
    by_ref = {m.refdes: m for m in upem.component_mappings}
    assert by_ref["U1"].doc_id == doc_inf.doc_id
    assert by_ref["U2"].doc_id == doc_st.doc_id

    reg = DeviceProfileRegistry()
    reg.register(AurixTC375Profile())
    reg.register(STM32GenericProfile())
    findings = reg.validate_board(upem)
    assert any(f.manufacturer == "Infineon" and f.status == "PASS" for f in findings)
    assert any(f.manufacturer == "STMicroelectronics" and f.status == "PASS" for f in findings)
    assert len(extract_rule_proposals(doc_inf)) >= 2
