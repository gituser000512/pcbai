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

import io
import json
import os
import re
import shutil
import stat
import threading
import uuid
import zipfile
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional


def sanitize_upload_filename(filename: str) -> str:
    """Validate and extract a safe single-segment filename, rejecting path traversal."""
    if not filename or "\x00" in filename:
        raise ValueError("Invalid filename.")
    # Reject any directory traversal sequences or path separators
    if "/" in filename or "\\" in filename or ".." in Path(filename).parts:
        raise ValueError(f"Unsafe filename rejected (path traversal not allowed): {filename!r}")
    clean = PurePosixPath(filename.replace("\\", "/")).name
    if not clean or clean in (".", ".."):
        raise ValueError(f"Invalid filename: {filename!r}")
    return clean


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
    def save_upload(cls, filename: str, content: bytes, extra_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        cls.init_dirs()
        safe_name = sanitize_upload_filename(filename)
        board_id = str(uuid.uuid4())[:8]
        board_dir = (cls.UPLOADS_DIR / board_id).resolve()
        board_dir.mkdir(parents=True, exist_ok=True)

        file_path = (board_dir / safe_name).resolve()
        if not file_path.is_relative_to(board_dir):
            raise ValueError(f"Unsafe upload path rejected: {filename!r}")
        file_path.write_bytes(content)

        meta: Dict[str, Any] = {
            "board_id": board_id,
            "filename": safe_name,
            "file_path": str(file_path),
            "size_bytes": len(content),
            "created_at": Path(file_path).stat().st_mtime,
        }
        if extra_meta:
            meta.update(extra_meta)
        (board_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta

    @classmethod
    def save_companion_file(cls, board_id: str, filename: str, content: bytes, target_name: Optional[str] = None) -> Path:
        """Persist a companion file (.kicad_pro, .kicad_sch, .kicad_dru) inside the board directory."""
        b_dir = cls.get_board_dir(board_id)
        if not b_dir:
            raise FileNotFoundError(f"Board {board_id} not found")
        resolved_dir = b_dir.resolve()
        clean = sanitize_upload_filename(target_name or filename)
        dest = (resolved_dir / clean).resolve()
        if not dest.is_relative_to(resolved_dir):
            raise ValueError(f"Unsafe companion path rejected: {filename!r}")
        dest.write_bytes(content)
        return dest

    @classmethod
    def update_board_meta(cls, board_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Merge additional parsed metadata (dimensions, layers, counts) into meta.json."""
        b_dir = cls.get_board_dir(board_id)
        if not b_dir:
            raise FileNotFoundError(f"Board {board_id} not found")
        meta_file = b_dir / "meta.json"
        meta: Dict[str, Any] = {}
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        meta.update(updates)
        meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta

    @classmethod
    def save_zip_archive(
        cls,
        archive_filename: str,
        zip_bytes: bytes,
        max_total_bytes: int = 100 * 1024 * 1024,
        max_entries: int = 500,
    ) -> Dict[str, Any]:
        """Securely extract a KiCad ZIP archive into an isolated project upload folder."""
        cls.init_dirs()
        safe_zip_name = sanitize_upload_filename(archive_filename)
        if len(zip_bytes) > max_total_bytes:
            raise ValueError(f"ZIP archive exceeds {max_total_bytes // (1024 * 1024)} MB limit.")

        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Invalid ZIP archive: {exc}") from exc

        with zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                raise ValueError(f"ZIP archive contains too many entries ({len(infos)} > {max_entries}).")

            board_id = str(uuid.uuid4())[:8]
            board_dir = (cls.UPLOADS_DIR / board_id).resolve()
            archive_root = (board_dir / "archive").resolve()
            archive_root.mkdir(parents=True, exist_ok=True)

            total_extracted = 0
            extracted_files: List[Path] = []
            try:
                for info in infos:
                    if info.is_dir():
                        continue
                    # Reject symlinks (POSIX mode in upper 16 bits of external_attr)
                    mode = (info.external_attr >> 16) & 0xFFFF
                    if stat.S_ISLNK(mode):
                        raise ValueError(f"ZIP symlink entry rejected: {info.filename!r}")
                    norm = info.filename.replace("\\", "/")
                    if (
                        not norm
                        or norm.startswith("/")
                        or re.match(r"^[A-Za-z]:", norm)
                        or ".." in PurePosixPath(norm).parts
                    ):
                        raise ValueError(f"Unsafe ZIP entry path rejected: {info.filename!r}")
                    if info.file_size > max_total_bytes:
                        raise ValueError(f"ZIP entry too large: {info.filename!r}")

                    total_extracted += info.file_size
                    if total_extracted > max_total_bytes:
                        raise ValueError("Decompressed ZIP archive exceeds 100 MB limit.")

                    dest = (archive_root / norm).resolve()
                    if not dest.is_relative_to(archive_root):
                        raise ValueError(f"ZIP path traversal rejected: {info.filename!r}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src:
                        remaining = max_total_bytes - (total_extracted - info.file_size) + 1
                        data = src.read(remaining)
                        if len(data) > max_total_bytes:
                            raise ValueError("Decompressed ZIP stream exceeds size limit.")
                        dest.write_bytes(data)
                    extracted_files.append(dest)
            except Exception:
                shutil.rmtree(board_dir, ignore_errors=True)
                raise

            def _is_real_entry(p: Path) -> bool:
                parts = {pt.lower() for pt in p.parts}
                return "__macosx" not in parts

            pcb_candidates = sorted(
                (p for p in extracted_files if p.name.lower().endswith(".kicad_pcb") and _is_real_entry(p)),
                key=lambda p: (len(p.relative_to(archive_root).parts), p.name.lower()),
            )
            if not pcb_candidates:
                shutil.rmtree(board_dir, ignore_errors=True)
                raise ValueError("ZIP archive contains no .kicad_pcb board file.")

            primary_pcb = pcb_candidates[0]
            # Copy companion files in same dir (or archive) alongside primary PCB stem if needed
            companion_dir = primary_pcb.parent
            pro_files = sorted(
                (p for p in extracted_files if p.name.lower().endswith(".kicad_pro") and _is_real_entry(p)),
                key=lambda p: (0 if p.parent == companion_dir else 1, len(p.parts)),
            )
            sch_files = sorted(
                (p for p in extracted_files if p.name.lower().endswith(".kicad_sch") and _is_real_entry(p)),
                key=lambda p: (0 if p.parent == companion_dir else 1, 0 if p.stem == primary_pcb.stem else 1, len(p.parts)),
            )
            dru_files = sorted(
                (p for p in extracted_files if p.name.lower().endswith(".kicad_dru") and _is_real_entry(p)),
                key=lambda p: (0 if p.parent == companion_dir else 1, len(p.parts)),
            )

            # Mirror primary companion files next to primary_pcb with matching stem for uniform resolution
            for src_list, ext in ((pro_files, ".kicad_pro"), (sch_files, ".kicad_sch"), (dru_files, ".kicad_dru")):
                if src_list:
                    target = primary_pcb.with_suffix(ext)
                    if not target.exists():
                        shutil.copy2(src_list[0], target)

            discovered_boards = [
                {
                    "filename": p.name,
                    "relative_path": p.relative_to(archive_root).as_posix(),
                    "size_bytes": p.stat().st_size,
                }
                for p in pcb_candidates
            ]

            meta: Dict[str, Any] = {
                "board_id": board_id,
                "id": board_id,
                "archive_filename": safe_zip_name,
                "filename": primary_pcb.name,
                "file_path": str(primary_pcb),
                "size_bytes": primary_pcb.stat().st_size,
                "created_at": primary_pcb.stat().st_mtime,
                "discovered_boards": discovered_boards,
                "has_pro": bool(pro_files),
                "has_schematic": bool(sch_files),
                "has_dru": bool(dru_files),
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
        boards_by_id: Dict[str, Dict[str, Any]] = {}
        for b_dir in sorted(cls.UPLOADS_DIR.iterdir()):
            if not b_dir.is_dir():
                continue
            meta_file = b_dir / "meta.json"
            if meta_file.is_file():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                    bid = meta.get("board_id") or meta.get("id") or b_dir.name
                    meta["board_id"] = bid
                    meta["id"] = bid
                    boards_by_id[bid] = meta
                except Exception:
                    pass
        if cls._ALT_UPLOADS_DIR.is_dir():
            for b_dir in sorted(cls._ALT_UPLOADS_DIR.iterdir()):
                if not b_dir.is_dir():
                    continue
                bid = b_dir.name
                if bid in boards_by_id:
                    continue
                for mf_name in ("meta.json", "metadata.json"):
                    mf = b_dir / mf_name
                    if mf.is_file():
                        try:
                            meta = json.loads(mf.read_text(encoding="utf-8"))
                            bid_val = meta.get("board_id") or meta.get("id") or bid
                            meta["board_id"] = bid_val
                            meta["id"] = bid_val
                            boards_by_id[bid_val] = meta
                            break
                        except Exception:
                            pass
        return sorted(boards_by_id.values(), key=lambda m: float(m.get("created_at") or m.get("uploaded_at") or 0.0), reverse=True)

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
