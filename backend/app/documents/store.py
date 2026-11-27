"""Project-isolated document storage, versioning, and retrieval."""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import List, Optional

from .classifier import classify_document
from .models import DocumentSearchResult, EngineeringDocument
from .parser import parse_document_bytes


class DocumentStore:
    """Manages engineering documents per PCB project under backend/data/uploads/{board_id}/documents/."""

    _BACKEND_ROOT = Path(__file__).resolve().parents[2]
    UPLOADS_DIR = _BACKEND_ROOT / "data" / "uploads"

    @classmethod
    def _docs_dir(cls, board_id: str) -> Path:
        d = cls.UPLOADS_DIR / board_id / "documents"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @classmethod
    def save_document(cls, board_id: str, filename: str, content: bytes) -> EngineeringDocument:
        """Store a document, parse pages, classify, and persist metadata."""
        docs_dir = cls._docs_dir(board_id)
        sha = hashlib.sha256(content).hexdigest()
        doc_id = str(uuid.uuid4())[:8]

        pages = parse_document_bytes(filename, content)
        sample_text = "\n".join(p.text for p in pages[:2])
        doc_type = classify_document(filename, sample_text)
        ocr_pages = [p.page_number for p in pages if p.ocr_required]

        # Determine revision if same filename already exists
        existing = [d for d in cls.list_documents(board_id) if d.filename == filename]
        revision = str(len(existing) + 1)

        doc = EngineeringDocument(
            doc_id=doc_id,
            board_id=board_id,
            filename=filename,
            doc_type=doc_type,
            revision=revision,
            sha256=sha,
            size_bytes=len(content),
            pages=pages,
            ocr_needed_pages=ocr_pages,
        )
        (docs_dir / f"{doc_id}_{filename}").write_bytes(content)
        (docs_dir / f"{doc_id}.meta.json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")
        return doc

    @classmethod
    def list_documents(cls, board_id: str) -> List[EngineeringDocument]:
        docs_dir = cls._docs_dir(board_id)
        docs: List[EngineeringDocument] = []
        for meta_file in sorted(docs_dir.glob("*.meta.json")):
            try:
                docs.append(EngineeringDocument.model_validate_json(meta_file.read_text(encoding="utf-8")))
            except Exception:
                continue
        return docs

    @classmethod
    def get_document(cls, board_id: str, doc_id: str) -> Optional[EngineeringDocument]:
        meta_file = cls._docs_dir(board_id) / f"{doc_id}.meta.json"
        if not meta_file.is_file():
            return None
        return EngineeringDocument.model_validate_json(meta_file.read_text(encoding="utf-8"))

    @classmethod
    def search_documents(cls, board_id: str, query: str, limit: int = 10) -> List[DocumentSearchResult]:
        terms = [t.lower() for t in query.split() if len(t) >= 2]
        if not terms:
            return []
        hits: List[DocumentSearchResult] = []
        for doc in cls.list_documents(board_id):
            for page in doc.pages:
                low = page.text.lower()
                matches = sum(low.count(t) for t in terms)
                if matches > 0:
                    first_idx = min((low.find(t) for t in terms if t in low), default=0)
                    start = max(0, first_idx - 60)
                    end = min(len(page.text), first_idx + 140)
                    hits.append(
                        DocumentSearchResult(
                            doc_id=doc.doc_id,
                            filename=doc.filename,
                            doc_type=doc.doc_type,
                            page_number=page.page_number,
                            snippet=page.text[start:end].replace("\n", " ").strip(),
                            score=float(matches),
                        )
                    )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]
