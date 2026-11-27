"""Document parser supporting PDF (pdfplumber text+tables, pypdf, pure-Python fallback) and text/markdown/CSV."""
from __future__ import annotations

import io
import re
import zlib
from typing import List

from .models import DocumentPage


_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
_TEXT_PAREN_RE = re.compile(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)")


def _extract_pdf_pages_pure_python(data: bytes) -> List[DocumentPage]:
    """Best-effort pure-Python PDF text extraction when PDF libraries are unavailable."""
    chunks: List[str] = []
    for m in _STREAM_RE.finditer(data):
        raw_stream = m.group(1)
        decoded_bytes = raw_stream
        try:
            decoded_bytes = zlib.decompress(raw_stream)
        except Exception:
            pass
        text_str = decoded_bytes.decode("latin-1", errors="ignore")
        if "BT" in text_str or "Tj" in text_str or "TJ" in text_str:
            parts = _TEXT_PAREN_RE.findall(text_str)
            if parts:
                chunks.append(" ".join(p.replace("\\(", "(").replace("\\)", ")") for p in parts))
    combined = "\n".join(chunks).strip()
    if not combined:
        return [DocumentPage(page_number=1, text="", ocr_required=True)]
    return [DocumentPage(page_number=1, text=combined, ocr_required=False)]


def parse_document_bytes(filename: str, data: bytes) -> List[DocumentPage]:
    """Parse uploaded document bytes into page-level text (and tables for PDFs)."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        try:
            import pdfplumber  # type: ignore

            pages: List[DocumentPage] = []
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                for idx, page in enumerate(pdf.pages, start=1):
                    txt = (page.extract_text() or "").strip()
                    tables = page.extract_tables() or []
                    table_lines: List[str] = []
                    for tbl in tables:
                        for row in tbl:
                            if row:
                                table_lines.append(" | ".join(str(c or "").strip() for c in row))
                    combined = "\n".join(part for part in (txt, "\n".join(table_lines)) if part).strip()
                    pages.append(DocumentPage(page_number=idx, text=combined, ocr_required=(len(combined) == 0)))
            return pages or [DocumentPage(page_number=1, text="", ocr_required=True)]
        except ImportError:
            pass

        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(io.BytesIO(data))
            pages = []
            for idx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                pages.append(DocumentPage(page_number=idx, text=txt, ocr_required=(len(txt) == 0)))
            return pages or [DocumentPage(page_number=1, text="", ocr_required=True)]
        except ImportError:
            return _extract_pdf_pages_pure_python(data)

    # Plain text, Markdown, CSV, JSON
    text = data.decode("utf-8", errors="replace")
    raw_pages = text.split("\f") if "\f" in text else [text]
    return [
        DocumentPage(page_number=idx, text=p.strip(), ocr_required=False)
        for idx, p in enumerate(raw_pages, start=1)
    ]
