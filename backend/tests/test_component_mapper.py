"""Phase 4 tests: Manufacturer-independent Component-to-Document Mapping."""
from __future__ import annotations

from app.documents.models import DocumentPage, EngineeringDocument
from app.intelligence.mapper import map_components_to_documents
from app.models.upem import UnifiedComponent, UnifiedPCBModel


def test_component_mapping_handles_mapped_unmapped_and_ambiguous():
    upem = UnifiedPCBModel(
        board_id="b1",
        filename="test.kicad_pcb",
        components=[
            UnifiedComponent(refdes="U1", value="TC375", package="LQFP-176"),
            UnifiedComponent(refdes="U2", value="STM32F407", package="LQFP-100"),
            UnifiedComponent(refdes="R1", value="10k", package="R_0603"),
        ],
    )
    docs = [
        EngineeringDocument(
            doc_id="d1",
            board_id="b1",
            filename="Infineon_TC375_Datasheet.pdf",
            doc_type="datasheet",
            sha256="abc",
            size_bytes=100,
            pages=[DocumentPage(page_number=1, text="AURIX TC375 LQFP-176")],
        ),
        EngineeringDocument(
            doc_id="d2",
            board_id="b1",
            filename="STM32F407_Datasheet.pdf",
            doc_type="datasheet",
            sha256="def",
            size_bytes=100,
            pages=[DocumentPage(page_number=1, text="STM32F407 microcontroller")],
        ),
    ]

    mapped = map_components_to_documents(upem, docs)
    by_ref = {m.refdes: m for m in mapped.component_mappings}
    assert by_ref["U1"].status == "MAPPED"
    assert by_ref["U1"].doc_id == "d1"
    assert by_ref["U2"].status == "MAPPED"
    assert by_ref["U2"].doc_id == "d2"
    assert by_ref["R1"].status == "UNMAPPED"
    assert by_ref["R1"].doc_id is None
