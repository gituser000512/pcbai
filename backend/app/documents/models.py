"""Data models for the Independent Document Intelligence Engine."""
from __future__ import annotations

import time
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


DocType = Literal[
    "datasheet",
    "app_note",
    "hardware_guide",
    "reference_schematic",
    "bom",
    "stackup",
    "manufacturing",
    "unknown",
]


class DocumentPage(BaseModel):
    """Single page of extracted document text."""

    page_number: int
    text: str
    ocr_required: bool = False


class EngineeringDocument(BaseModel):
    """Stored engineering document with page-level evidence."""

    doc_id: str
    board_id: str
    filename: str
    doc_type: DocType = "unknown"
    revision: str = "1"
    sha256: str
    size_bytes: int
    uploaded_at: float = Field(default_factory=time.time)
    pages: List[DocumentPage] = Field(default_factory=list)
    ocr_needed_pages: List[int] = Field(default_factory=list)


class ExtractedRuleProposal(BaseModel):
    """Structured engineering rule proposed from document evidence."""

    rule_id: str
    category: str
    manufacturer: Optional[str] = None
    applicable_device: Optional[str] = None
    applicable_targets: List[str] = Field(default_factory=list)
    description: str
    threshold: Optional[float] = None
    unit: Optional[str] = None
    applicability_conditions: Optional[str] = None
    source_document: str
    document_revision: str = "1"
    page_number: int
    supporting_evidence: str
    extraction_confidence: float = 0.5
    approval_status: Literal["PROPOSED", "APPROVED", "REJECTED", "MODIFIED"] = "PROPOSED"
    enforcement_status: Literal["MANDATORY", "ADVISORY"] = "ADVISORY"
    validation_method: Literal["DETERMINISTIC_GEOMETRY", "CONNECTIVITY", "MANUAL_REVIEW"] = "MANUAL_REVIEW"


class DocumentSearchResult(BaseModel):
    """Search hit within a project's engineering documents."""

    doc_id: str
    filename: str
    doc_type: DocType
    page_number: int
    snippet: str
    score: float
