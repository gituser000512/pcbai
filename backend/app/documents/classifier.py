"""Document classifier for engineering documents."""
from __future__ import annotations

from .models import DocType


def classify_document(filename: str, sample_text: str = "") -> DocType:
    """Classify an uploaded document into a standard engineering document type."""
    fn = filename.lower()
    txt = sample_text[:4000].lower()

    if "bom" in fn or "bill of materials" in txt or "designator" in txt and "mpn" in txt:
        return "bom"
    if "stackup" in fn or "layer stack" in txt or "dielectric" in txt and "prepreg" in txt:
        return "stackup"
    if "schematic" in fn or "reference schematic" in txt:
        return "reference_schematic"
    if "app" in fn and "note" in fn or "application note" in txt or fn.startswith("ap") or fn.startswith("an"):
        return "app_note"
    if "hardware" in fn and "guide" in fn or "pcb design guidelines" in txt or "layout guidelines" in txt:
        return "hardware_guide"
    if "manufactur" in fn or "fab" in fn or "drc" in txt and "min trace" in txt:
        return "manufacturing"
    if "datasheet" in fn or "absolute maximum ratings" in txt or "pin description" in txt or "electrical characteristics" in txt:
        return "datasheet"
    return "unknown"
