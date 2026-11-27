"""Phase 2 tests: Unified PCB Engineering Model (UPEM)."""
from __future__ import annotations

from pathlib import Path

from app.models.upem import EngineeringDocumentRef, UnifiedPCBModel, classify_net_group
from app.pcb.parser import PCBParser
from app.pcb.setup_config import BoardSetupConfig


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMPLE_BOARD = REPO_ROOT / "data" / "samples" / "simple_routing_board.kicad_pcb"
TRACKBALL_BOARD = REPO_ROOT / "sample_boards" / "lambdakb__trackball-lt6c__lt6c-pcb" / "board.kicad_pcb"


def test_classify_net_group_manufacturer_independent():
    assert classify_net_group("GND") == "ground"
    assert classify_net_group("VSSM") == "ground"
    assert classify_net_group("VCC_3V3") == "power"
    assert classify_net_group("XTAL1") == "clock"
    assert classify_net_group("PORST") == "reset"
    assert classify_net_group("CAN_TXD") == "communication"
    assert classify_net_group("SWDIO") == "debug"
    assert classify_net_group("GPIO_12") == "signal"
    assert classify_net_group("") == "unclassified"


def test_upem_builds_with_zero_documents():
    board = PCBParser.from_file(SIMPLE_BOARD)
    setup = BoardSetupConfig.from_board("simple_1", board)
    upem = UnifiedPCBModel.from_board("simple_1", board, setup_config=setup)

    assert upem.board_id == "simple_1"
    assert len(upem.components) == len(board.footprints)
    assert len(upem.documents) == 0
    assert all(c.mapping_status == "UNMAPPED" for c in upem.components)
    assert all(m.status == "UNMAPPED" for m in upem.component_mappings)


def test_upem_supports_optional_documents_and_real_board():
    board = PCBParser.from_file(TRACKBALL_BOARD)
    doc = EngineeringDocumentRef(
        doc_id="doc_1",
        filename="sensor_datasheet.pdf",
        doc_type="datasheet",
        revision="1.0",
        page_count=24,
    )
    upem = UnifiedPCBModel.from_board("trackball_1", board, documents=[doc])
    assert len(upem.documents) == 1
    assert len(upem.components) == len(board.footprints)
    assert len(upem.nets) > 0
