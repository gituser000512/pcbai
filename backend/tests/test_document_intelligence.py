"""Phase 3 tests: Independent Document Intelligence Engine."""
from __future__ import annotations

import shutil
from pathlib import Path

from app.documents import (
    DocumentStore,
    classify_document,
    extract_rule_proposals,
    parse_document_bytes,
)


def test_document_classification_and_parsing():
    sample = b"Absolute Maximum Ratings\nMinimum trace width: 0.15 mm\nBoard edge clearance: 0.30 mm\n"
    pages = parse_document_bytes("TC375_Datasheet.txt", sample)
    assert len(pages) == 1
    assert not pages[0].ocr_required
    assert classify_document("TC375_Datasheet.txt", pages[0].text) == "datasheet"
    assert classify_document("AP32479_LQFP176.pdf", "PCB design guidelines") == "app_note"


def test_rule_extraction_and_store_isolation(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(DocumentStore, "UPLOADS_DIR", tmp_path)
    content = (
        b"Hardware Design Guidelines\n"
        b"Minimum trace width is 0.12 mm for signal layers.\n"
        b"Minimum clearance is 0.15 mm between copper features.\n"
        b"Place 100 nF decoupling capacitor close to VDD.\n"
    )
    doc = DocumentStore.save_document("proj_a", "STM32H7_Hardware_Guide.txt", content)
    assert doc.doc_type == "hardware_guide"
    assert doc.revision == "1"

    proposals = extract_rule_proposals(doc)
    assert len(proposals) >= 3
    assert all(p.approval_status == "PROPOSED" for p in proposals)
    assert all(p.enforcement_status == "ADVISORY" for p in proposals)
    assert all(p.page_number == 1 for p in proposals)

    hits = DocumentStore.search_documents("proj_a", "clearance")
    assert len(hits) == 1
    assert DocumentStore.search_documents("proj_b", "clearance") == []

    # Versioning on re-upload
    doc_v2 = DocumentStore.save_document("proj_a", "STM32H7_Hardware_Guide.txt", content)
    assert doc_v2.revision == "2"
    shutil.rmtree(tmp_path, ignore_errors=True)
