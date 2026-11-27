"""Structured engineering rule proposal extractor."""
from __future__ import annotations

import re
from typing import List

from .models import EngineeringDocument, ExtractedRuleProposal


_PATTERNS = [
    (
        "track_width",
        re.compile(r"(?:min(?:imum)?\s+trace\s+width|track\s+width)[^0-9]{0,25}(\d+(?:\.\d+)?)\s*(mm|mil|um)", re.IGNORECASE),
        "DETERMINISTIC_GEOMETRY",
        0.85,
    ),
    (
        "clearance",
        re.compile(r"(?:min(?:imum)?\s+clearance|trace\s+spacing|creepage)[^0-9]{0,25}(\d+(?:\.\d+)?)\s*(mm|mil|um)", re.IGNORECASE),
        "DETERMINISTIC_GEOMETRY",
        0.85,
    ),
    (
        "edge_clearance",
        re.compile(r"(?:board\s+edge\s+clearance|edge\s+clearance)[^0-9]{0,25}(\d+(?:\.\d+)?)\s*(mm|mil|um)", re.IGNORECASE),
        "DETERMINISTIC_GEOMETRY",
        0.85,
    ),
    (
        "via_drill",
        re.compile(r"(?:min(?:imum)?\s+via\s+(?:drill|hole))[^0-9]{0,25}(\d+(?:\.\d+)?)\s*(mm|mil|um)", re.IGNORECASE),
        "DETERMINISTIC_GEOMETRY",
        0.80,
    ),
    (
        "differential_pair",
        re.compile(r"(?:differential\s+impedance|diff\s+pair)[^0-9]{0,25}(\d+(?:\.\d+)?)\s*(ohm|ohms|Ω)", re.IGNORECASE),
        "DETERMINISTIC_GEOMETRY",
        0.75,
    ),
    (
        "decoupling",
        re.compile(r"(?:(?:decoupling|bypass)\s+capacitor[^.\n]{0,80}?(\d+(?:\.\d+)?)\s*(nf|uf|pf|mm)|(\d+(?:\.\d+)?)\s*(nf|uf|pf)\s+(?:decoupling|bypass)\s+capacitor)", re.IGNORECASE),
        "MANUAL_REVIEW",
        0.70,
    ),
]


def extract_rule_proposals(doc: EngineeringDocument) -> List[ExtractedRuleProposal]:
    """Extract structured engineering rule proposals with page-level evidence.

    All extracted rules start as PROPOSED and ADVISORY; ambiguous recommendations
    are never auto-converted into MANDATORY constraints.
    """
    proposals: List[ExtractedRuleProposal] = []
    seq = 1
    for page in doc.pages:
        if not page.text:
            continue
        for category, regex, val_method, conf in _PATTERNS:
            for m in regex.finditer(page.text):
                val_str = m.group(1) or m.group(3)
                unit = m.group(2) or m.group(4)
                val = float(val_str)
                start = max(0, m.start() - 40)
                end = min(len(page.text), m.end() + 40)
                snippet = page.text[start:end].replace("\n", " ").strip()
                proposals.append(
                    ExtractedRuleProposal(
                        rule_id=f"DOC-{doc.doc_id[:6].upper()}-{seq:03d}",
                        category=category,
                        description=f"Extracted {category.replace('_', ' ')} requirement: {val} {unit}",
                        threshold=val,
                        unit=unit,
                        source_document=doc.filename,
                        document_revision=doc.revision,
                        page_number=page.page_number,
                        supporting_evidence=snippet,
                        extraction_confidence=conf,
                        approval_status="PROPOSED",
                        enforcement_status="ADVISORY",
                        validation_method=val_method,
                    )
                )
                seq += 1
    return proposals
