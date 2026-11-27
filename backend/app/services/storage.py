"""
PCB Project and Job Local Persistence Service.

Stores:
- Original PCB files
- Intermediate DSN and SES files
- Generated / Optimized PCB files
- Job logs
- Analysis JSON
- Routing metrics
- Solution metadata
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional


class StorageService:
    _BACKEND_ROOT = Path(__file__).resolve().parents[2]
    _REPO_ROOT = Path(__file__).resolve().parents[3]
    BASE_DIR = _BACKEND_ROOT / "data"
    UPLOADS_DIR = BASE_DIR / "uploads"
    JOBS_DIR = BASE_DIR / "jobs"
    SOLUTIONS_DIR = BASE_DIR / "solutions"
    SAMPLES_DIR = BASE_DIR / "samples"
    CORPUS_SAMPLES_DIR = _REPO_ROOT / "sample_boards"
    # Also track pcb_service's data root (sibling uploads dir without 'backend/' prefix)
    _ALT_UPLOADS_DIR = _REPO_ROOT / "data" / "uploads"
    _setup_lock = threading.RLock()

    @classmethod
    def init_dirs(cls) -> None:
        cls.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        cls.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        cls.SOLUTIONS_DIR.mkdir(parents=True, exist_ok=True)
        cls.SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    @classmethod
    def save_upload(cls, filename: str, content: bytes) -> Dict[str, Any]:
        cls.init_dirs()
        board_id = str(uuid.uuid4())[:8]
        board_dir = cls.UPLOADS_DIR / board_id
        board_dir.mkdir(parents=True, exist_ok=True)

        file_path = board_dir / filename
        file_path.write_bytes(content)

        meta = {
            "board_id": board_id,
            "filename": filename,
            "file_path": str(file_path),
            "size_bytes": len(content),
            "created_at": Path(file_path).stat().st_mtime,
        }
        (board_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta

    @classmethod
    def get_board_path(cls, board_id: str) -> Optional[Path]:
        # --- Primary: StorageService.save_upload → backend/data/uploads/{id}/meta.json
        board_dir = cls.UPLOADS_DIR / board_id
        meta_file = board_dir / "meta.json"
        if meta_file.is_file():
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            p = Path(meta["file_path"])
            if p.is_file():
                return p

        # --- Fallback 1: pcb_service format → backend/data/uploads/{id}/metadata.json
        meta_file2 = board_dir / "metadata.json"
        if meta_file2.is_file():
            original = board_dir / "original.kicad_pcb"
            if original.is_file():
                return original
            for p in board_dir.glob("*.kicad_pcb"):
                return p

        # --- Fallback 2: pcb_service uses data/uploads (no 'backend/' prefix)
        alt_board_dir = cls._ALT_UPLOADS_DIR / board_id
        alt_meta = alt_board_dir / "metadata.json"
        if alt_meta.is_file():
            original = alt_board_dir / "original.kicad_pcb"
            if original.is_file():
                return original
            for p in alt_board_dir.glob("*.kicad_pcb"):
                return p
        alt_meta2 = alt_board_dir / "meta.json"
        if alt_meta2.is_file():
            meta = json.loads(alt_meta2.read_text(encoding="utf-8"))
            p = Path(meta["file_path"])
            if p.is_file():
                return p

        # --- Fallback 3: match samples directory
        for s in cls.SAMPLES_DIR.glob("*.kicad_pcb"):
            if s.stem == board_id or s.name == board_id:
                return s
        return None

    @classmethod
    def list_boards(cls) -> List[Dict[str, Any]]:
        cls.init_dirs()
        boards = []
        for b_dir in cls.UPLOADS_DIR.iterdir():
            if b_dir.is_dir() and (b_dir / "meta.json").is_file():
                try:
                    meta = json.loads((b_dir / "meta.json").read_text(encoding="utf-8"))
                    boards.append(meta)
                except Exception:
                    pass
        return boards

    @classmethod
    def list_samples(cls) -> List[Dict[str, Any]]:
        cls.init_dirs()
        samples: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        for s in sorted(cls.SAMPLES_DIR.glob("*.kicad_pcb")):
            seen_ids.add(s.stem)
            samples.append({
                "sample_id": s.stem,
                "filename": s.name,
                "file_path": str(s),
                "size_bytes": s.stat().st_size,
            })
        if cls.CORPUS_SAMPLES_DIR.is_dir():
            for d in sorted(cls.CORPUS_SAMPLES_DIR.iterdir()):
                if not d.is_dir():
                    continue
                b = d / "board.kicad_pcb"
                if b.is_file() and d.name not in seen_ids:
                    seen_ids.add(d.name)
                    samples.append({
                        "sample_id": d.name,
                        "filename": f"{d.name}/board.kicad_pcb",
                        "file_path": str(b),
                        "size_bytes": b.stat().st_size,
                    })
        return samples

    @classmethod
    def create_job_dir(cls, job_id: str) -> Path:
        cls.init_dirs()
        j_dir = cls.JOBS_DIR / job_id
        j_dir.mkdir(parents=True, exist_ok=True)
        return j_dir

    @classmethod
    def get_job_dir(cls, job_id: str) -> Optional[Path]:
        j_dir = cls.JOBS_DIR / job_id
        return j_dir if j_dir.is_dir() else None

    @classmethod
    def get_board_dir(cls, board_id: str) -> Optional[Path]:
        """Return the directory for a board, creating one under UPLOADS_DIR for sample boards if needed."""
        board_dir = cls.UPLOADS_DIR / board_id
        if board_dir.is_dir():
            return board_dir
        alt_dir = cls._ALT_UPLOADS_DIR / board_id
        if alt_dir.is_dir():
            return alt_dir
        if cls.get_board_path(board_id) is not None:
            board_dir.mkdir(parents=True, exist_ok=True)
            return board_dir
        return None

    @classmethod
    def load_setup_raw(cls, board_id: str) -> Optional[Dict[str, Any]]:
        """Load raw setup.json dict for a board if it exists."""
        with cls._setup_lock:
            b_dir = cls.get_board_dir(board_id)
            if not b_dir:
                return None
            setup_file = b_dir / "setup.json"
            if not setup_file.is_file():
                return None
            return json.loads(setup_file.read_text(encoding="utf-8"))

    @classmethod
    def save_setup_raw(
        cls,
        board_id: str,
        data: Dict[str, Any],
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Atomically persist setup.json with optional optimistic concurrency check."""
        with cls._setup_lock:
            b_dir = cls.get_board_dir(board_id)
            if not b_dir:
                raise FileNotFoundError(f"Board {board_id} not found")
            setup_file = b_dir / "setup.json"
            if expected_version is not None and setup_file.is_file():
                current = json.loads(setup_file.read_text(encoding="utf-8"))
                if current.get("version") != expected_version:
                    raise ValueError(
                        f"Version conflict: expected {expected_version}, found {current.get('version')}"
                    )
            tmp_file = b_dir / f"setup.json.tmp.{uuid.uuid4().hex[:8]}"
            tmp_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp_file, setup_file)
            return data
