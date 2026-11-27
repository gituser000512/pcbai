"""Manufacturer-independent Component-to-Document Mapping."""
from __future__ import annotations

from typing import List

from app.documents.models import EngineeringDocument
from app.models.upem import ComponentDocMapping, UnifiedPCBModel


def map_components_to_documents(
    upem: UnifiedPCBModel,
    documents: List[EngineeringDocument],
) -> UnifiedPCBModel:
    """Map PCB components to uploaded engineering documents by MPN, value, or package.

    Explicitly marks components as MAPPED, AMBIGUOUS, or UNMAPPED rather than guessing.
    """
    if not documents:
        for comp in upem.components:
            comp.mapping_status = "UNMAPPED"
        upem.component_mappings = [
            ComponentDocMapping(
                refdes=c.refdes,
                doc_id=None,
                status="UNMAPPED",
                confidence=0.0,
                reason="No engineering documents uploaded",
            )
            for c in upem.components
        ]
        return upem

    new_mappings: List[ComponentDocMapping] = []
    for comp in upem.components:
        tokens = [t.lower() for t in (comp.mpn, comp.value, comp.package) if t and len(t) >= 3]
        matches: List[tuple[EngineeringDocument, float, str]] = []

        for doc in documents:
            fn_low = doc.filename.lower()
            full_text = "\n".join(p.text for p in doc.pages[:5]).lower()
            best_score = 0.0
            reason = ""
            for tok in tokens:
                if tok in fn_low:
                    best_score = max(best_score, 0.90)
                    reason = f"Token '{tok}' matched filename '{doc.filename}'"
                elif tok in full_text:
                    best_score = max(best_score, 0.75)
                    reason = f"Token '{tok}' matched document text"
            if best_score > 0:
                matches.append((doc, best_score, reason))

        if len(matches) == 0:
            comp.mapping_status = "UNMAPPED"
            new_mappings.append(
                ComponentDocMapping(
                    refdes=comp.refdes,
                    doc_id=None,
                    status="UNMAPPED",
                    confidence=0.0,
                    reason="No matching document found for component value/MPN/package",
                )
            )
        elif len(matches) == 1 or (matches[0][1] - matches[1][1] >= 0.15):
            matches.sort(key=lambda x: x[1], reverse=True)
            top_doc, top_conf, top_reason = matches[0]
            comp.mapping_status = "MAPPED"
            new_mappings.append(
                ComponentDocMapping(
                    refdes=comp.refdes,
                    doc_id=top_doc.doc_id,
                    status="MAPPED",
                    confidence=top_conf,
                    reason=top_reason,
                )
            )
        else:
            comp.mapping_status = "AMBIGUOUS"
            new_mappings.append(
                ComponentDocMapping(
                    refdes=comp.refdes,
                    doc_id=None,
                    status="AMBIGUOUS",
                    confidence=matches[0][1],
                    reason=f"Multiple candidate documents matched ({len(matches)})",
                )
            )

    upem.component_mappings = new_mappings
    return upem
