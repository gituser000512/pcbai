"""
FastAPI Routes for PCB Operations: Upload, Analysis, Routing, Metrics, Solutions, and 2D Geometry.
"""
from __future__ import annotations

import io
import json
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import os
import threading
from fastapi import Form
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
import asyncio
from concurrent.futures import ThreadPoolExecutor

try:
    from app.evaluation.comparator import BoardComparator
    from app.jobs.manager import JobManager
    from app.pcb.drc import DRCEngine, run_unified_drc
    from app.pcb.parser import PCBBoard, PCBParser
    from app.pcb.cache import parsed_pcb_cache
    from app.pcb.setup_config import BoardSetupConfig, BoardSetupUpdateRequest
    from app.placement.optimizer import PlacementAnalyzer
    from app.services.storage import StorageService, sanitize_upload_filename
except ImportError:
    from backend.app.evaluation.comparator import BoardComparator
    from backend.app.jobs.manager import JobManager
    from backend.app.pcb.drc import DRCEngine, run_unified_drc
    from backend.app.pcb.parser import PCBBoard, PCBParser
    from backend.app.pcb.cache import parsed_pcb_cache
    from backend.app.pcb.setup_config import BoardSetupConfig, BoardSetupUpdateRequest
    from backend.app.placement.optimizer import PlacementAnalyzer
    from backend.app.services.storage import StorageService, sanitize_upload_filename

# Import pcb_service for endpoints that need the richer service layer
try:
    from backend.app.services.pcb_service import pcb_service
except ImportError:
    try:
        from app.services.pcb_service import pcb_service  # type: ignore
    except ImportError:
        pcb_service = None  # type: ignore

router = APIRouter(prefix="/api", tags=["PCB Operations"])
_pcb_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pcb-worker")


async def _parse_board(path: Path) -> PCBBoard:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_pcb_executor, parsed_pcb_cache.get, path, PCBParser.from_file)


async def _run_pcb(func, *args):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_pcb_executor, func, *args)


class RouteRequest(BaseModel):
    max_passes: int = 10
    threads: int = 4
    strategy: str = "balanced"  # balanced, quick, quality, multi_seed
    multi_seed: bool = False
    allowed_layers: Optional[List[str]] = None
    selected_net_ids: Optional[List[int]] = None
    protected_net_names: Optional[List[str]] = None
    region: Optional[Tuple[float, float, float, float]] = None
    dry_run: bool = False
    max_time_seconds: float = 120.0
    max_routes: int = 400
    async_mode: bool = False


def _board_summary_meta(b: PCBBoard) -> Dict[str, Any]:
    return {
        "dimensions": {
            "width_mm": b.boundary.width_mm,
            "height_mm": b.boundary.height_mm,
        },
        "layers": b.copper_layers,
        "component_count": len(b.footprints),
        "net_count": len([n for n in b.nets.values() if n.code > 0]),
        "kicad_version": b.version,
        "version_warning": b.version_warning,
    }


def _apply_companion_files(
    board_id: str,
    pro_path: Optional[Path] = None,
    dru_path: Optional[Path] = None,
    sch_path: Optional[Path] = None,
    sch_original_name: str = "",
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Apply .kicad_pro/.kicad_dru rules to BoardSetupConfig and build schematic summary."""
    applied_rules: Dict[str, Any] = {}
    rule_source = "default"
    cfg = _get_or_init_setup(board_id)
    setup_modified = False

    if pro_path and pro_path.is_file():
        try:
            try:
                from app.pcb.kicad_pro_parser import parse_kicad_pro
            except ImportError:
                from backend.app.pcb.kicad_pro_parser import parse_kicad_pro
            pro_data = parse_kicad_pro(pro_path)
            if pro_data.min_track_width_mm:
                cfg.track_width_mm = float(pro_data.min_track_width_mm)
                cfg.sources["track_width_mm"] = "imported"
                setup_modified = True
            if pro_data.min_clearance_mm:
                cfg.clearance_mm = float(pro_data.min_clearance_mm)
                cfg.sources["clearance_mm"] = "imported"
                setup_modified = True
            if pro_data.min_via_diameter_mm:
                cfg.via_diameter_mm = float(pro_data.min_via_diameter_mm)
                cfg.sources["via_diameter_mm"] = "imported"
                setup_modified = True
            if pro_data.min_via_drill_mm:
                cfg.via_drill_mm = float(pro_data.min_via_drill_mm)
                cfg.sources["via_drill_mm"] = "imported"
                setup_modified = True
            if pro_data.min_edge_clearance_mm:
                cfg.edge_clearance_mm = float(pro_data.min_edge_clearance_mm)
                cfg.sources["edge_clearance_mm"] = "imported"
                setup_modified = True
            applied_rules["project"] = {
                "min_track_width_mm": pro_data.min_track_width_mm,
                "min_clearance_mm": pro_data.min_clearance_mm,
                "min_via_diameter_mm": pro_data.min_via_diameter_mm,
                "min_via_drill_mm": pro_data.min_via_drill_mm,
                "min_edge_clearance_mm": pro_data.min_edge_clearance_mm,
                "net_classes": pro_data.net_classes,
            }
            rule_source = "kicad_pro"
        except Exception as e:
            applied_rules["project_warning"] = str(e)

    if dru_path and dru_path.is_file():
        try:
            try:
                from app.pcb.kicad_dru_parser import parse_kicad_dru
            except ImportError:
                from backend.app.pcb.kicad_dru_parser import parse_kicad_dru
            dru_data = parse_kicad_dru(dru_path)
            applied_rules["custom_dru"] = dru_data if isinstance(dru_data, dict) else getattr(dru_data, "__dict__", str(dru_data))
            rule_source = "kicad_dru"
        except Exception as e:
            applied_rules["dru_warning"] = str(e)

    if setup_modified:
        StorageService.save_setup_raw(board_id, cfg.model_dump())

    sch_summary: Dict[str, Any] = {}
    if sch_path and sch_path.is_file():
        sch_bytes = sch_path.read_bytes()
        sch_text = sch_bytes.decode("utf-8", errors="replace")
        sch_summary = {
            "filename": sch_original_name or sch_path.name,
            "size_bytes": len(sch_bytes),
            "symbol_count": sch_text.count("(symbol "),
            "label_count": sch_text.count("(label ") + sch_text.count("(global_label "),
        }

    return rule_source, applied_rules, sch_summary


@router.post("/pcb/upload")
async def upload_pcb(file: UploadFile = File(...)):
    """Upload a .kicad_pcb or complete KiCad project .zip archive and initialize board record."""
    try:
        safe_name = sanitize_upload_filename(file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    lower_name = safe_name.lower()
    if not (lower_name.endswith(".kicad_pcb") or lower_name.endswith(".zip")):
        raise HTTPException(
            status_code=400,
            detail="Invalid file type. Only .kicad_pcb and .zip project archives are supported.",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if lower_name.endswith(".zip"):
        try:
            meta = StorageService.save_zip_archive(safe_name, content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        board_id = meta["board_id"]
        board_path = StorageService.get_board_path(board_id)
        if not board_path or not board_path.is_file():
            raise HTTPException(status_code=400, detail="ZIP archive missing valid .kicad_pcb file.")
        try:
            b = PCBParser.from_file(board_path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse extracted KiCad PCB: {exc}")

        pro_p = board_path.with_suffix(".kicad_pro")
        dru_p = board_path.with_suffix(".kicad_dru")
        sch_p = board_path.with_suffix(".kicad_sch")
        rule_source, applied_rules, sch_summary = _apply_companion_files(
            board_id,
            pro_path=pro_p if pro_p.is_file() else None,
            dru_path=dru_p if dru_p.is_file() else None,
            sch_path=sch_p if sch_p.is_file() else None,
        )
        extra = _board_summary_meta(b)
        extra["rule_source"] = rule_source
        meta = StorageService.update_board_meta(board_id, extra)
        return {
            "board_id": board_id,
            "id": board_id,
            "filename": meta["filename"],
            "size_bytes": meta["size_bytes"],
            "discovered_boards": meta.get("discovered_boards", []),
            "rule_source": rule_source,
            "applied_rules": applied_rules,
            "schematic_summary": sch_summary,
            "has_schematic": bool(sch_summary),
            **extra,
            "board": meta,
            "status": "UPLOADED",
            "message": f"KiCad project ZIP extracted ({len(meta.get('discovered_boards', []))} board(s) found) and validated.",
        }

    # Validate single .kicad_pcb parses as KiCad S-expression
    try:
        text = content.decode("utf-8", errors="replace")
        b = PCBParser.from_string(text, filename=safe_name)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse KiCad PCB: {e}")

    extra = _board_summary_meta(b)
    extra["has_schematic"] = False
    try:
        meta = StorageService.save_upload(safe_name, content, extra_meta=extra)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    board_id = meta["board_id"]
    meta["id"] = board_id

    return {
        "board_id": board_id,
        "id": board_id,
        "filename": safe_name,
        "size_bytes": len(content),
        **extra,
        "board": meta,
        "status": "UPLOADED",
        "message": "KiCad PCB uploaded and validated successfully.",
        "dimensions": {
            "width_mm": round(b.boundary.width_mm, 2),
            "height_mm": round(b.boundary.height_mm, 2),
        },
        "layer_count": len(b.layers),
        "component_count": len(b.footprints),
        "net_count": len(b.nets),
    }


@router.post("/pcb/upload-project")
async def upload_kicad_project(
    pcb_file: UploadFile = File(...),
    pro_file: Optional[UploadFile] = File(None),
    sch_file: Optional[UploadFile] = File(None),
    dru_file: Optional[UploadFile] = File(None),
    board_name: str = Form(""),
    mode: str = Form("project"),
):
    """Upload a complete KiCad project (.kicad_pcb + .kicad_pro + optional .kicad_sch/.kicad_dru) up to 100 MB."""
    max_total_bytes = 100 * 1024 * 1024
    try:
        safe_pcb_name = sanitize_upload_filename(pcb_file.filename or "")
        safe_pro_name = sanitize_upload_filename(pro_file.filename) if (pro_file and pro_file.filename) else ""
        safe_sch_name = sanitize_upload_filename(sch_file.filename) if (sch_file and sch_file.filename) else ""
        safe_dru_name = sanitize_upload_filename(dru_file.filename) if (dru_file and dru_file.filename) else ""
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not safe_pcb_name.lower().endswith(".kicad_pcb"):
        raise HTTPException(status_code=400, detail="A .kicad_pcb file is required.")
    if mode == "project" and (pro_file is None or not safe_pro_name.lower().endswith(".kicad_pro")):
        raise HTTPException(status_code=400, detail="A .kicad_pro file is required for Project Upload.")
    if sch_file is not None and safe_sch_name and not safe_sch_name.lower().endswith(".kicad_sch"):
        raise HTTPException(status_code=400, detail="Schematic file must have a .kicad_sch extension.")
    if dru_file is not None and safe_dru_name and not safe_dru_name.lower().endswith(".kicad_dru"):
        raise HTTPException(status_code=400, detail="Custom design rules file must have a .kicad_dru extension.")

    pcb_bytes = await pcb_file.read()
    pro_bytes = await pro_file.read() if pro_file else b""
    sch_bytes = await sch_file.read() if sch_file else b""
    dru_bytes = await dru_file.read() if dru_file else b""
    total_bytes = len(pcb_bytes) + len(pro_bytes) + len(sch_bytes) + len(dru_bytes)
    if total_bytes > max_total_bytes:
        raise HTTPException(status_code=413, detail=f"Combined upload size ({total_bytes} bytes) exceeds 100 MB limit.")

    try:
        pcb_text = pcb_bytes.decode("utf-8", errors="replace")
        parsed_board = PCBParser.from_string(pcb_text, filename=safe_pcb_name)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse KiCad PCB: {e}")

    extra = _board_summary_meta(parsed_board)
    extra["has_pro"] = bool(pro_bytes)
    extra["has_schematic"] = bool(sch_bytes)
    extra["has_dru"] = bool(dru_bytes)
    try:
        meta = StorageService.save_upload(safe_pcb_name, pcb_bytes, extra_meta=extra)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    board_id = meta["board_id"]
    board_path = StorageService.get_board_path(board_id)
    assert board_path is not None

    pro_path = (
        StorageService.save_companion_file(
            board_id, safe_pro_name or "project.kicad_pro", pro_bytes, target_name=board_path.with_suffix(".kicad_pro").name
        )
        if pro_bytes
        else None
    )
    dru_path = (
        StorageService.save_companion_file(
            board_id, safe_dru_name or "rules.kicad_dru", dru_bytes, target_name=board_path.with_suffix(".kicad_dru").name
        )
        if dru_bytes
        else None
    )
    sch_path = (
        StorageService.save_companion_file(
            board_id, safe_sch_name or "schematic.kicad_sch", sch_bytes, target_name=board_path.with_suffix(".kicad_sch").name
        )
        if sch_bytes
        else None
    )

    rule_source, applied_rules, sch_summary = _apply_companion_files(
        board_id,
        pro_path=pro_path,
        dru_path=dru_path,
        sch_path=sch_path,
        sch_original_name=safe_sch_name,
    )
    meta = StorageService.update_board_meta(board_id, {"rule_source": rule_source})

    return {
        "board_id": board_id,
        "id": board_id,
        "board_name": board_name.strip() or safe_pcb_name.replace(".kicad_pcb", ""),
        "mode": mode,
        "total_size_bytes": total_bytes,
        "rule_source": rule_source,
        "applied_rules": applied_rules,
        "schematic_summary": sch_summary,
        "has_schematic": bool(sch_bytes),
        **extra,
        "board": meta,
        "status": "UPLOADED",
    }


@router.get("/pcb")
async def list_pcbs():
    """List all uploaded/loaded PCB boards across unified storage."""
    storage_boards = StorageService.list_boards()
    seen_ids = {b.get("board_id") or b.get("id") for b in storage_boards}
    try:
        from backend.app.services.pcb_service import pcb_service as _pcb_svc
        for sb in _pcb_svc.list_boards():
            bid = sb.get("id") or sb.get("board_id")
            if bid and bid not in seen_ids:
                seen_ids.add(bid)
                storage_boards.append(sb)
    except Exception:
        pass
    return storage_boards


@router.get("/pcb/samples")
async def get_samples():
    """List bundled legal sample KiCad boards available for instant demonstration."""
    samples = StorageService.list_samples()
    # Normalize: ensure each sample has a "name" key (= filename) for consistency
    result = []
    for s in samples:
        entry = dict(s)
        if "name" not in entry:
            entry["name"] = entry.get("filename", entry.get("sample_id", ""))
        result.append(entry)
    return {"samples": result}


@router.post("/pcb/load_sample/{sample_id}")
async def load_sample_legacy(sample_id: str):
    """Load a bundled sample board directly into an active project upload (legacy path)."""
    sample_path = StorageService.SAMPLES_DIR / f"{sample_id}.kicad_pcb"
    if not sample_path.is_file():
        sample_path = StorageService.SAMPLES_DIR / sample_id
        if not sample_path.is_file():
            raise HTTPException(status_code=404, detail="Sample board not found")

    content = sample_path.read_bytes()
    meta = StorageService.save_upload(sample_path.name, content)
    board_id = meta["board_id"]
    return {
        "board_id": board_id,
        "board": {"id": board_id, "filename": sample_path.name, **meta},
        "filename": sample_path.name,
        "message": f"Sample board '{sample_path.name}' loaded successfully as project {board_id}.",
    }


@router.post("/pcb/samples/{sample_name:path}/load")
async def load_sample_by_name(sample_name: str):
    """Load a sample board by its full filename (e.g. simple_routing_board.kicad_pcb).
    Uses pcb_service to get a proper pcb_-prefixed board_id.
    """
    try:
        from backend.app.services.pcb_service import pcb_service as _pcb_svc
    except ImportError:
        from app.services.pcb_service import pcb_service as _pcb_svc  # type: ignore

    try:
        meta = _pcb_svc.load_sample_board(sample_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Sample '{sample_name}' not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    board_id = meta["id"]
    return {
        "status": "success",
        "board": meta,
        "message": f"Sample '{sample_name}' loaded as board {board_id}.",
    }


@router.post("/pcb/{board_id}/analyze")
async def analyze_pcb(board_id: str):
    """Run comprehensive board analysis: dimensions, component count, net count, DRC, HPWL."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    try:
        b = await _parse_board(board_path)
        drc, placement = await asyncio.gather(
            _run_pcb(DRCEngine.check_board, b),
            _run_pcb(PlacementAnalyzer.analyze_board, b),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {e}")

    # Protected components / nets detection (e.g. GND, power nets, mounting holes)
    protected_nets = [n.name for n in b.nets.values() if n.is_power or n.is_ground]

    return {
        "board_id": board_id,
        "filename": b.filename,
        "dimensions": {
            "width_mm": b.boundary.width_mm,
            "height_mm": b.boundary.height_mm,
            "min_x": b.boundary.min_x,
            "max_x": b.boundary.max_x,
            "min_y": b.boundary.min_y,
            "max_y": b.boundary.max_y,
        },
        "copper_layers": b.copper_layers,
        "component_count": len(b.footprints),
        "pad_count": len(b.pads),
        "net_count": len([n for n in b.nets.values() if n.code > 0]),
        "track_count": len(b.tracks),
        "via_count": len(b.vias),
        "total_track_length_mm": round(b.total_track_length_mm, 2),
        "unconnected_count": drc.unconnected_count,
        "completion_percentage": drc.completion_percentage,
        "drc_violations": [asdict(v) for v in drc.violations],
        "unrouted_airwires": [asdict(u) for u in drc.unrouted_connections],
        "protected_nets": protected_nets,
        "design_rules": {
            "clearance_mm": b.design_rules.clearance_mm,
            "trace_width_mm": b.design_rules.trace_width_mm,
            "via_dia_mm": b.design_rules.via_dia_mm,
            "via_drill_mm": b.design_rules.via_drill_mm,
        },
        "placement_analysis": {
            "total_hpwl_mm": placement.total_hpwl_mm,
            "congestion_score": placement.congestion_score,
            "suggestions": placement.suggestions,
        },
    }


def _get_or_init_setup(board_id: str) -> BoardSetupConfig:
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    raw = StorageService.load_setup_raw(board_id)
    if raw is not None:
        return BoardSetupConfig(**raw)
    board = PCBParser.from_file(board_path)
    pro_path = board_path.with_suffix(".kicad_pro")
    dru_path = board_path.with_suffix(".kicad_dru")
    cfg = BoardSetupConfig.from_board(
        board_id,
        board,
        project_path=pro_path if pro_path.is_file() else None,
        dru_path=dru_path if dru_path.is_file() else None,
    )
    StorageService.save_setup_raw(board_id, cfg.model_dump())
    return cfg


@router.delete("/pcb/{board_id}")
async def delete_pcb_project(board_id: str):
    """Permanently delete a single PCB project and all its associated data by board_id."""
    import re
    import shutil

    if not re.fullmatch(r"[A-Za-z0-9_-]+", board_id):
        raise HTTPException(status_code=400, detail="Invalid board_id")

    board_dir = StorageService.get_board_dir(board_id)
    alt_dir = StorageService._ALT_UPLOADS_DIR / board_id
    deleted_any = False

    if board_dir and board_dir.exists():
        shutil.rmtree(board_dir)
        deleted_any = True
    if alt_dir.exists() and alt_dir.is_dir():
        shutil.rmtree(alt_dir)
        deleted_any = True

    if not deleted_any:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"status": "deleted", "board_id": board_id}


@router.get("/pcb/{board_id}/setup")
async def get_pcb_setup(board_id: str):
    """Get persisted or imported routing & constraint setup for a board."""
    cfg = _get_or_init_setup(board_id)
    data = cfg.model_dump()
    data["unsupported_constraints"] = [
        {
            "field": "edge_clearance_mm",
            "reason": "Checked by full-board DRC, but not enforced by the native router grid.",
        }
    ]
    return data


@router.put("/pcb/{board_id}/setup")
async def update_pcb_setup(board_id: str, req: BoardSetupUpdateRequest):
    """Validate and atomically persist updated routing & constraint setup."""
    current = _get_or_init_setup(board_id)
    import time as _time

    new_sources = dict(current.sources)
    for field_name in (
        "track_width_mm",
        "clearance_mm",
        "via_diameter_mm",
        "via_drill_mm",
        "edge_clearance_mm",
        "routing_strategy",
        "max_passes",
        "threads",
    ):
        new_val = getattr(req, field_name)
        imp_val = current.imported_defaults.get(field_name)
        if imp_val is not None and new_val == imp_val:
            new_sources[field_name] = current.sources.get(field_name, "imported")
            if new_sources[field_name] == "user_override":
                new_sources[field_name] = "imported" if field_name in ("track_width_mm", "clearance_mm", "via_diameter_mm", "via_drill_mm") else "default"
        else:
            new_sources[field_name] = "user_override"

    updated = BoardSetupConfig(
        board_id=board_id,
        version=current.version + 1,
        updated_at=_time.time(),
        track_width_mm=req.track_width_mm,
        clearance_mm=req.clearance_mm,
        via_diameter_mm=req.via_diameter_mm,
        via_drill_mm=req.via_drill_mm,
        edge_clearance_mm=req.edge_clearance_mm,
        allowed_layers=req.allowed_layers,
        routing_strategy=req.routing_strategy,
        max_passes=req.max_passes,
        threads=req.threads,
        imported_defaults=current.imported_defaults,
        sources=new_sources,
        net_classes=req.net_classes if req.net_classes is not None else current.net_classes,
        net_assignments=req.net_assignments if req.net_assignments is not None else current.net_assignments,
        net_types=req.net_types if req.net_types is not None else current.net_types,
        reference_planes=req.reference_planes if req.reference_planes is not None else current.reference_planes,
    )
    try:
        StorageService.save_setup_raw(
            board_id,
            updated.model_dump(),
            expected_version=req.expected_version,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    data = updated.model_dump()
    data["unsupported_constraints"] = [
        {
            "field": "edge_clearance_mm",
            "reason": "Checked by full-board DRC, but not enforced by the native router grid.",
        }
    ]
    return data


@router.post("/pcb/{board_id}/setup/reset")
async def reset_pcb_setup(board_id: str):
    """Reset board setup to original imported PCB design rules."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    current = _get_or_init_setup(board_id)
    board = PCBParser.from_file(board_path)
    pro_path = board_path.with_suffix(".kicad_pro")
    dru_path = board_path.with_suffix(".kicad_dru")
    fresh = BoardSetupConfig.from_board(
        board_id,
        board,
        project_path=pro_path if pro_path.is_file() else None,
        dru_path=dru_path if dru_path.is_file() else None,
    )
    fresh.version = current.version + 1
    StorageService.save_setup_raw(board_id, fresh.model_dump())
    data = fresh.model_dump()
    data["unsupported_constraints"] = [
        {
            "field": "edge_clearance_mm",
            "reason": "Checked by full-board DRC, but not enforced by the native router grid.",
        }
    ]
    return data


@router.post("/pcb/{board_id}/route")
async def route_pcb(board_id: str, req: RouteRequest = RouteRequest()):
    """Run deterministic copper routing on the board and save a new routed solution."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    setup_cfg = _get_or_init_setup(board_id)

    if True:  # Native deterministic routing is the sole routing engine
        import time as _time
        import uuid as _uuid
        try:
            from app.pcb.routing.models import RouteConfig
            from app.pcb.routing.router import route_board
        except ImportError:
            from backend.app.pcb.routing.models import RouteConfig
            from backend.app.pcb.routing.router import route_board

        text = board_path.read_text(encoding="utf-8", errors="replace")
        board = PCBParser.from_string(text, filename=board_path.name)
        setup_cfg.apply_to_board(board)
        selected_net_ids = getattr(req, "selected_net_ids", None)
        if getattr(req, "region", None) is not None and selected_net_ids is None:
            xmin, ymin, xmax, ymax = req.region  # type: ignore[misc]
            selected_net_ids = sorted({
                pad.net_code
                for fp in board.footprints
                for pad in fp.pads
                if pad.net_code > 0 and xmin <= pad.x_mm <= xmax and ymin <= pad.y_mm <= ymax
            })

        prof = (getattr(req, "strategy", None) or setup_cfg.routing_strategy or "balanced").lower()
        if prof in ("quick", "fast", "greedy"):
            cfg = RouteConfig.from_profile("quick")
        elif prof in ("quality", "deep", "optimal", "hybrid", "global"):
            cfg = RouteConfig.from_profile("quality")
        else:
            cfg = RouteConfig.from_profile("balanced")

        cfg.trace_width_mm = setup_cfg.track_width_mm
        cfg.via_size_mm = setup_cfg.via_diameter_mm
        cfg.via_drill_mm = setup_cfg.via_drill_mm
        cfg.clearance_mm = setup_cfg.clearance_mm
        cfg.edge_clearance_mm = setup_cfg.edge_clearance_mm
        cfg.allowed_layers = getattr(req, "allowed_layers", None) or setup_cfg.allowed_layers
        cfg.selected_net_ids = selected_net_ids
        cfg.protected_net_names = getattr(req, "protected_net_names", None)
        cfg.dry_run = getattr(req, "dry_run", False)
        if getattr(req, "max_passes", None):
            cfg.pathfinder_max_passes = max(1, int(req.max_passes))
        if getattr(req, "max_time_seconds", None):
            cfg.max_time_seconds = float(req.max_time_seconds)
        if getattr(req, "max_routes", None):
            cfg.max_routes = max(1, int(req.max_routes))

        def _persist_solution(
            out_text: str,
            route_res: Any,
            fail_list: List[Dict[str, Any]],
            strat_label: str,
            strat_desc: str = "",
            is_winner: bool = True,
            mtime_offset: float = 0.0,
        ) -> tuple[str, Optional[Dict[str, Any]]]:
            sid = f"sol_{_uuid.uuid4().hex[:8]}"
            sol_dir = board_path.parent / "solutions"
            sol_dir.mkdir(parents=True, exist_ok=True)
            sol_pcb = sol_dir / f"{sid}.kicad_pcb"
            sol_pcb.write_text(out_text, encoding="utf-8")
            meta_obj: Optional[Dict[str, Any]] = None
            try:
                routed_board = PCBParser.from_string(out_text, filename=sol_pcb.name)
                comp = BoardComparator.compare(board, routed_board)
                meta_obj = {
                    "id": sid,
                    "solution_id": sid,
                    "board_id": board_id,
                    "filename": sol_pcb.name,
                    "status": "completed",
                    "engine": "Native Deterministic Router",
                    "strategy_name": strat_label,
                    "strategy_description": strat_desc,
                    "is_winner": is_winner,
                    "created_at": _time.time() + mtime_offset,
                    "kicad_pcb_path": str(sol_pcb),
                    "routed_pcb_path": str(sol_pcb),
                    "metrics": {
                        "total_wire_length_mm": round(routed_board.total_track_length_mm, 2),
                        "via_count": len(routed_board.vias),
                        "completion_percentage": comp.completion_optimized,
                        "unconnected_count": comp.unconnected_optimized,
                        "drc_violation_count": comp.drc_violations_optimized,
                        "execution_time_seconds": route_res.duration_seconds,
                    },
                    "improvements": {
                        "wire_length_delta_mm": round(comp.total_track_length_delta_mm, 2),
                        "unconnected_resolved": max(0, comp.unconnected_original - comp.unconnected_optimized),
                        "drc_delta": comp.drc_violations_delta,
                    },
                    "recommendations": comp.recommendations,
                    "failed_attempts": fail_list,
                    "comparison": asdict(comp),
                }
                (sol_dir / f"{sid}.json").write_text(json.dumps(meta_obj, indent=2), encoding="utf-8")
            except Exception:
                pass
            return sid, meta_obj

        def _extract_failures(route_res: Any) -> List[Dict[str, Any]]:
            return [
                {
                    "net_id": a.net_id,
                    "net_name": a.net_name,
                    "from_ref": a.from_ref,
                    "from_pad": a.from_pad,
                    "to_ref": a.to_ref,
                    "to_pad": a.to_pad,
                    "reason": a.reason or "No valid DRC-compliant geometric path found",
                }
                for a in route_res.attempts
                if not a.success
            ]

        use_multi_seed = getattr(req, "multi_seed", False) or prof in (
            "multi_seed",
            "optimal",
            "deeppcb",
            "tournament",
        )

        def _execute_routing_sync(
            job_record: Any,
            prog_cb: Optional[Any] = None,
        ) -> Dict[str, Any]:
            solution_id = None
            sol_meta = None
            revision_summaries: List[Dict[str, Any]] = []
            ms_status = "OK"
            no_safe_reason: Optional[str] = None
            strategies_skipped: List[Dict[str, str]] = []

            if use_multi_seed:
                try:
                    from app.pcb.routing.multi_seed import run_multi_seed_optimization
                except ImportError:
                    from backend.app.pcb.routing.multi_seed import run_multi_seed_optimization

                workers = max(1, min(8, int(getattr(req, "threads", None) or setup_cfg.threads or 1)))
                ms_opt = run_multi_seed_optimization(
                    board,
                    base_cfg=cfg,
                    original_text=text,
                    max_workers=workers,
                    progress_callback=prog_cb,
                )
                ms_status = ms_opt.status
                no_safe_reason = ms_opt.no_safe_revision_reason
                strategies_skipped = ms_opt.strategies_skipped

                if ms_opt.winner is None:
                    # Strict safety policy: never silently export a degraded/unsafe revision as winner
                    try:
                        from app.pcb.routing.models import RouteResult
                    except ImportError:
                        from backend.app.pcb.routing.models import RouteResult
                    res = (
                        ms_opt.candidates[0].result
                        if ms_opt.candidates
                        else RouteResult(
                            routes_attempted=0,
                            routes_succeeded=0,
                            routes_failed=0,
                            tracks_generated=0,
                            vias_generated=0,
                            nets_completed=0,
                            nets_still_incomplete=0,
                            connectivity_before={},
                            connectivity_after={},
                            termination_reason="no_safe_revision_available",
                        )
                    )
                    failed_attempts_list = _extract_failures(res)
                    for cand in ms_opt.candidates:
                        revision_summaries.append({
                            "solution_id": None,
                            "strategy_name": cand.strategy_name,
                            "seed": cand.seed,
                            "config_snapshot": cand.config_snapshot,
                            "is_winner": False,
                            "is_safe": cand.is_safe,
                            "safety_reasons": cand.safety_reasons,
                            "selection_reason": cand.selection_reason,
                            "completion_percentage": cand.completion_percentage,
                            "unconnected_count": cand.unconnected_count,
                            "via_count": cand.via_count,
                            "layer_transition_count": cand.layer_transition_count,
                            "wire_length_mm": cand.wire_length_mm,
                            "drc_violation_count": cand.drc_violation_count,
                            "execution_time_seconds": cand.execution_time_seconds,
                        })
                else:
                    res = ms_opt.winner.result
                    failed_attempts_list = _extract_failures(res)

                    if not getattr(req, "dry_run", False):
                        if prog_cb:
                            prog_cb(99, "Saving validated revisions & DRC metrics...")
                        for rev_idx, cand in enumerate(reversed(ms_opt.candidates)):
                            if not cand.is_safe:
                                revision_summaries.append({
                                    "solution_id": None,
                                    "strategy_name": cand.strategy_name,
                                    "seed": cand.seed,
                                    "config_snapshot": cand.config_snapshot,
                                    "is_winner": False,
                                    "is_safe": False,
                                    "safety_reasons": cand.safety_reasons,
                                    "selection_reason": cand.selection_reason,
                                    "completion_percentage": cand.completion_percentage,
                                    "unconnected_count": cand.unconnected_count,
                                    "via_count": cand.via_count,
                                    "layer_transition_count": cand.layer_transition_count,
                                    "wire_length_mm": cand.wire_length_mm,
                                    "drc_violation_count": cand.drc_violation_count,
                                    "execution_time_seconds": cand.execution_time_seconds,
                                })
                                continue
                            cand_out = cand.result.output_kicad_pcb or (text if cand.result.nets_still_incomplete == 0 else None)
                            if not cand_out:
                                continue
                            cand_fails = _extract_failures(cand.result)
                            sid, meta_obj = _persist_solution(
                                cand_out,
                                cand.result,
                                cand_fails,
                                strat_label=cand.strategy_name,
                                strat_desc=cand.description,
                                is_winner=cand.is_winner,
                                mtime_offset=rev_idx * 0.01,
                            )
                            if meta_obj is not None:
                                meta_obj["seed"] = cand.seed
                                meta_obj["config_snapshot"] = cand.config_snapshot
                                meta_obj["selection_reason"] = cand.selection_reason
                                meta_obj["is_safe"] = cand.is_safe
                                meta_obj["safety_reasons"] = cand.safety_reasons
                                meta_obj["layer_transition_count"] = cand.layer_transition_count
                                meta_obj["metrics"]["execution_time_seconds"] = cand.execution_time_seconds
                                (board_path.parent / "solutions" / f"{sid}.json").write_text(
                                    json.dumps(meta_obj, indent=2), encoding="utf-8"
                                )
                            revision_summaries.append({
                                "solution_id": sid,
                                "strategy_name": cand.strategy_name,
                                "seed": cand.seed,
                                "config_snapshot": cand.config_snapshot,
                                "is_winner": cand.is_winner,
                                "is_safe": cand.is_safe,
                                "safety_reasons": cand.safety_reasons,
                                "selection_reason": cand.selection_reason,
                                "completion_percentage": cand.completion_percentage,
                                "unconnected_count": cand.unconnected_count,
                                "via_count": cand.via_count,
                                "layer_transition_count": cand.layer_transition_count,
                                "wire_length_mm": cand.wire_length_mm,
                                "drc_violation_count": cand.drc_violation_count,
                                "execution_time_seconds": cand.execution_time_seconds,
                            })
                            if cand.is_winner:
                                solution_id = sid
                                sol_meta = meta_obj
                        revision_summaries.reverse()
            else:
                res = route_board(board, config=cfg, original_text=text, progress_callback=prog_cb)
                failed_attempts_list = _extract_failures(res)
                out_kicad = res.output_kicad_pcb or (text if res.nets_still_incomplete == 0 else None)
                if out_kicad and not getattr(req, "dry_run", False):
                    solution_id, sol_meta = _persist_solution(
                        out_kicad,
                        res,
                        failed_attempts_list,
                        strat_label=cfg.strategy_name,
                        strat_desc=f"Single-strategy routing ({prof})",
                        is_winner=True,
                    )

            status_str = "no_safe_revision_available" if ms_status == "NO_SAFE_REVISION_AVAILABLE" else "completed"
            if ms_status == "NO_SAFE_REVISION_AVAILABLE":
                msg_text = f"NO_SAFE_REVISION_AVAILABLE: {no_safe_reason or 'All candidates violated safety constraints.'}"
            elif res.tracks_generated == 0 and res.nets_still_incomplete == 0:
                msg_text = f"All {res.connectivity_after.get('total_nets', 0)} nets are already fully connected (ground/power nets are satisfied by copper zones). 0 new tracks required."
            elif res.nets_still_incomplete > 0:
                msg_text = f"Partially routed: {res.tracks_generated} tracks and {res.vias_generated} vias generated ({res.nets_still_incomplete} nets still incomplete)."
            else:
                msg_text = f"Routing complete: {res.tracks_generated} tracks and {res.vias_generated} vias generated."

            job_record.status = "COMPLETED"
            job_record.progress = 100
            job_record.phase_message = msg_text
            job_record.solution_id = solution_id
            job_record.updated_at = _time.time()
            if sol_meta and "metrics" in sol_meta:
                job_record.metrics = sol_meta["metrics"]
            job_record.logs.append(f"[{_time.strftime('%H:%M:%S')}] {msg_text}")

            payload = {
                "job_id": job_record.job_id,
                "id": job_record.job_id,
                "board_id": board_id,
                "solution_id": solution_id,
                "status": status_str,
                "safety_status": ms_status,
                "no_safe_revision_reason": no_safe_reason,
                "strategies_skipped": strategies_skipped,
                "phase": "COMPLETED",
                "progress_percentage": 100,
                "routes_attempted": res.routes_attempted,
                "routes_succeeded": res.routes_succeeded,
                "routes_failed": res.routes_failed,
                "tracks_generated": res.tracks_generated,
                "vias_generated": res.vias_generated,
                "nets_completed": res.nets_completed,
                "nets_still_incomplete": res.nets_still_incomplete,
                "connectivity_before": res.connectivity_before,
                "connectivity_after": res.connectivity_after,
                "validation_errors": res.validation_errors,
                "warnings": res.warnings,
                "failed_attempts": failed_attempts_list,
                "revisions": revision_summaries,
                "winner_strategy": sol_meta.get("strategy_name") if sol_meta else cfg.strategy_name,
                "duration_seconds": res.duration_seconds,
                "solution": sol_meta,
                "job": {
                    "id": job_record.job_id,
                    "job_id": job_record.job_id,
                    "board_id": board_id,
                    "status": "COMPLETED",
                    "progress_percentage": 100,
                    "phase_message": msg_text,
                    "solution_id": solution_id,
                    "metrics": sol_meta.get("metrics") if sol_meta else {},
                    "logs": list(job_record.logs),
                },
                "message": msg_text,
            }
            job_record.result = payload
            j_dir = StorageService.get_job_dir(job_record.job_id)
            if j_dir:
                JobManager._save_meta(job_record, j_dir)
                if sol_meta:
                    (j_dir / "solution.json").write_text(json.dumps(sol_meta, indent=2), encoding="utf-8")
            return payload

        job = JobManager.create_job(
            board_id=board_id,
            parameters={
                "strategy": prof,
                "max_passes": getattr(req, "max_passes", setup_cfg.max_passes),
                "threads": getattr(req, "threads", setup_cfg.threads),
                "multi_seed": use_multi_seed,
            },
        )

        if getattr(req, "async_mode", False):
            JobManager.update_progress(
                job.job_id,
                0,
                status="ROUTING",
                phase_message="Queued copper autorouting job...",
                log_msg=f"Started {'multi-seed' if use_multi_seed else prof} routing pipeline.",
                persist=True,
            )

            def _bg_route() -> None:
                try:
                    def _prog(pct: int, msg: str) -> None:
                        JobManager.update_progress(
                            job.job_id,
                            pct,
                            status="VALIDATING" if pct >= 98 else "ROUTING",
                            phase_message=msg,
                            log_msg=msg,
                        )
                    _execute_routing_sync(job, prog_cb=_prog)
                except Exception as exc:
                    JobManager._fail_job(job, str(exc))

            t_worker = threading.Thread(target=_bg_route, daemon=True, name=f"route-{job.job_id}")
            t_worker.start()
            return {
                "job_id": job.job_id,
                "id": job.job_id,
                "board_id": board_id,
                "status": "ROUTING",
                "phase": "ROUTING",
                "progress": 0,
                "progress_percentage": 0,
                "phase_message": job.phase_message,
                "job": {
                    "id": job.job_id,
                    "job_id": job.job_id,
                    "board_id": board_id,
                    "status": "ROUTING",
                    "progress_percentage": 0,
                    "phase": "ROUTING",
                    "phase_message": job.phase_message,
                    "logs": list(job.logs),
                    "metrics": {},
                },
                "message": "Autorouting job started; streaming progress.",
            }

        return _execute_routing_sync(job, prog_cb=None)


@router.get("/jobs/{job_id}")
async def get_job_status(job_id: str):
    """Get job progress, status, and metrics."""
    job = JobManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    data = asdict(job)
    data["id"] = job.job_id
    data["progress_percentage"] = job.progress
    data["phase"] = job.status
    return data


@router.get("/jobs/{job_id}/stream")
async def stream_job_progress(job_id: str):
    """Stream real-time routing progress (0..100%) and logs over Server-Sent Events (SSE)."""
    job = JobManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    async def _event_generator():
        last_sig: Optional[Tuple[int, str, str, int]] = None
        last_hb = 0.0
        loop_t = asyncio.get_running_loop()
        while True:
            cur = JobManager.get_job(job_id)
            if not cur:
                yield f"event: error\ndata: {json.dumps({'error': 'Job not found'})}\n\n"
                break

            logs_snapshot = list(cur.logs or [])
            sig = (cur.progress, cur.status, cur.phase_message or "", len(logs_snapshot))
            now = loop_t.time()
            is_terminal = cur.status in ("COMPLETED", "FAILED", "CANCELLED")

            if sig != last_sig or is_terminal or (now - last_hb) >= 2.0:
                last_sig = sig
                last_hb = now
                payload: Dict[str, Any] = {
                    "id": cur.job_id,
                    "job_id": cur.job_id,
                    "board_id": cur.board_id,
                    "status": cur.status,
                    "phase": cur.status,
                    "progress": cur.progress,
                    "progress_percentage": cur.progress,
                    "phase_message": cur.phase_message or "",
                    "solution_id": cur.solution_id,
                    "error_message": cur.error_message,
                    "metrics": cur.metrics or {},
                    "logs": logs_snapshot[-40:],
                }
                if is_terminal and cur.result:
                    payload["result"] = cur.result
                yield f"data: {json.dumps(payload)}\n\n"

            if is_terminal:
                break
            await asyncio.sleep(0.12)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/jobs/{job_id}/logs")
async def get_job_logs(job_id: str):
    """Stream or fetch live job execution logs."""
    logs = JobManager.get_job_logs(job_id)
    return {"job_id": job_id, "logs": logs}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    """Cancel a running or queued routing job."""
    job = JobManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in ("COMPLETED", "FAILED", "CANCELLED"):
        return {"job_id": job_id, "status": job.status}
    JobManager._fail_job(job, "Cancelled by user")
    return {"job_id": job_id, "status": "CANCELLED"}


@router.get("/pcb/{board_id}/metrics")
async def get_board_metrics(board_id: str):
    """Retrieve electrical metrics for a PCB board."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    b = await _parse_board(board_path)
    drc = await _run_pcb(DRCEngine.connectivity_report, b)

    return {
        "board_id": board_id,
        "completion_percentage": drc.completion_percentage,
        "total_track_length_mm": round(b.total_track_length_mm, 2),
        "via_count": len(b.vias),
        "unconnected_count": drc.unconnected_count,
        "drc_violations": drc.total_violations,
    }


def _resolve_solution_pcb_path(board_id: Optional[str], solution_id: str) -> Optional[Path]:
    """Find the .kicad_pcb file for a given solution_id across all storage locations."""
    if not solution_id:
        return None

    # 1. Direct board solutions folder
    if board_id:
        board_path = StorageService.get_board_path(board_id)
        if board_path and board_path.is_file():
            cand = board_path.parent / "solutions" / f"{solution_id}.kicad_pcb"
            if cand.is_file():
                return cand

    # 2. Uploads dir and alt uploads dir
    for search_dir in (StorageService.UPLOADS_DIR, getattr(StorageService, "_ALT_UPLOADS_DIR", None)):
        if search_dir and search_dir.is_dir():
            for p in search_dir.glob(f"*/solutions/{solution_id}.kicad_pcb"):
                if p.is_file():
                    return p

    # 3. JOBS_DIR solution.json
    if StorageService.JOBS_DIR.is_dir():
        for j_dir in StorageService.JOBS_DIR.iterdir():
            sol_file = j_dir / "solution.json"
            if sol_file.is_file():
                try:
                    data = json.loads(sol_file.read_text(encoding="utf-8"))
                    if data.get("solution_id") == solution_id or data.get("id") == solution_id:
                        routed_pcb = data.get("routed_pcb_path") or data.get("kicad_pcb_path")
                        if routed_pcb and Path(routed_pcb).is_file():
                            return Path(routed_pcb)
                except Exception:
                    pass
    return None


@router.get("/pcb/{board_id}/solutions")
async def get_board_solutions(board_id: str):
    """List all generated solutions and routing candidates for a given board."""
    solutions = []
    seen_ids = set()

    # Check companion solutions folder
    board_path = StorageService.get_board_path(board_id)
    if board_path and board_path.is_file():
        sol_dir = board_path.parent / "solutions"
        if sol_dir.is_dir():
            for sol_pcb in sorted(sol_dir.glob("*.kicad_pcb"), key=lambda p: p.stat().st_mtime, reverse=True):
                sid = sol_pcb.stem
                if sid in seen_ids:
                    continue
                seen_ids.add(sid)

                meta_file = sol_dir / f"{sid}.json"
                if meta_file.is_file():
                    try:
                        sol_data = json.loads(meta_file.read_text(encoding="utf-8"))
                        solutions.append(sol_data)
                        continue
                    except Exception:
                        pass

                # Fallback: compute basic metrics from the routed file
                try:
                    b_sol = PCBParser.from_file(sol_pcb)
                    drc_sol = DRCEngine.check_board(b_sol)
                    comp_pct = 100.0 if not drc_sol.unrouted_connections else round(
                        max(0.0, 100.0 * (1.0 - len(drc_sol.unrouted_connections) / max(1, len(b_sol.nets)))), 1
                    )
                    solutions.append({
                        "id": sid,
                        "solution_id": sid,
                        "board_id": board_id,
                        "status": "completed",
                        "engine": "Native Deterministic Router",
                        "created_at": sol_pcb.stat().st_mtime,
                        "kicad_pcb_path": str(sol_pcb),
                        "routed_pcb_path": str(sol_pcb),
                        "metrics": {
                            "total_wire_length_mm": round(b_sol.total_track_length_mm, 2),
                            "via_count": len(b_sol.vias),
                            "completion_percentage": comp_pct,
                            "unconnected_count": len(drc_sol.unrouted_connections),
                            "drc_violation_count": drc_sol.total_violations,
                        },
                        "recommendations": (
                            [f"{len(drc_sol.unrouted_connections)} airwires remain unrouted."]
                            if drc_sol.unrouted_connections
                            else ["All routed nets are electrically sound."]
                        ),
                    })
                except Exception:
                    solutions.append({
                        "id": sid,
                        "solution_id": sid,
                        "board_id": board_id,
                        "status": "completed",
                        "engine": "Native Deterministic Router",
                        "created_at": sol_pcb.stat().st_mtime,
                        "kicad_pcb_path": str(sol_pcb),
                        "routed_pcb_path": str(sol_pcb),
                    })

    # Also check JOBS_DIR
    if StorageService.JOBS_DIR.is_dir():
        for j_dir in StorageService.JOBS_DIR.iterdir():
            sol_file = j_dir / "solution.json"
            if sol_file.is_file():
                try:
                    data = json.loads(sol_file.read_text(encoding="utf-8"))
                    if data.get("board_id") == board_id:
                        sid = data.get("id") or data.get("solution_id")
                        if sid and sid not in seen_ids:
                            seen_ids.add(sid)
                            solutions.append(data)
                except Exception:
                    pass
    return {"board_id": board_id, "solutions": solutions}


@router.get("/solutions/{solution_id}/download")
async def download_solution_pcb(solution_id: str):
    """Download and re-parse-validate the generated routed .kicad_pcb file."""
    pcb_path = _resolve_solution_pcb_path(board_id=None, solution_id=solution_id)
    if pcb_path and pcb_path.is_file():
        try:
            PCBParser.from_file(pcb_path)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Solution PCB failed export integrity check: {exc}")
        return FileResponse(
            path=str(pcb_path),
            filename=pcb_path.name,
            media_type="application/octet-stream",
        )
    raise HTTPException(status_code=404, detail="Solution file not found")


def _build_project_zip_response(
    orig_board_path: Path,
    target_pcb_path: Path,
    board_id: str,
    zip_filename: str,
) -> Response:
    """Package updated .kicad_pcb + preserved companion files + before/after DRC & issue reports."""
    orig_board = PCBParser.from_file(orig_board_path)
    final_board = PCBParser.from_file(target_pcb_path)
    setup_cfg = _get_or_init_setup(board_id)
    setup_cfg.apply_to_board(orig_board)
    setup_cfg.apply_to_board(final_board)

    comp = BoardComparator.compare(orig_board, final_board)
    unified_drc = run_unified_drc(final_board, str(target_pcb_path))
    try:
        from app.pcb.autofix import PCBIssueAnalyzer
    except ImportError:
        from backend.app.pcb.autofix import PCBIssueAnalyzer
    issues_report = PCBIssueAnalyzer.analyze(final_board, kicad_pcb_path=str(target_pcb_path))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(orig_board_path.name, target_pcb_path.read_bytes())
        for ext in (".kicad_pro", ".kicad_sch", ".kicad_dru"):
            comp_file = orig_board_path.with_suffix(ext)
            if comp_file.is_file():
                zf.writestr(comp_file.name, comp_file.read_bytes())
        zf.writestr("reports/before_after_comparison.json", json.dumps(asdict(comp), indent=2))
        zf.writestr("reports/final_drc_report.json", json.dumps(unified_drc, indent=2))
        zf.writestr("reports/remaining_issues.json", json.dumps(issues_report, indent=2))

    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_filename}"'},
    )


@router.get("/solutions/{solution_id}/download-project")
async def download_solution_project_zip(solution_id: str, board_id: Optional[str] = Query(None)):
    """Download complete KiCad project ZIP (routed .kicad_pcb + companions + DRC/comparison/issues reports)."""
    sol_pcb = _resolve_solution_pcb_path(board_id=board_id, solution_id=solution_id)
    if not sol_pcb or not sol_pcb.is_file():
        raise HTTPException(status_code=404, detail="Solution file not found")
    inferred_board_id = board_id
    if not inferred_board_id:
        meta_json = sol_pcb.with_suffix(".json")
        if meta_json.is_file():
            try:
                inferred_board_id = json.loads(meta_json.read_text(encoding="utf-8")).get("board_id")
            except Exception:
                pass
    orig_board_path = StorageService.get_board_path(inferred_board_id) if inferred_board_id else sol_pcb
    if not orig_board_path or not orig_board_path.is_file():
        orig_board_path = sol_pcb
    bid = inferred_board_id or orig_board_path.parent.name
    zip_name = f"{orig_board_path.stem}_{solution_id}_project.zip"
    return _build_project_zip_response(orig_board_path, sol_pcb, bid, zip_name)


@router.get("/pcb/{board_id}/export-zip")
async def export_board_project_zip(board_id: str, solution_id: Optional[str] = Query(None)):
    """Export complete KiCad project ZIP for a board or specific routed solution."""
    orig_board_path = StorageService.get_board_path(board_id)
    if not orig_board_path or not orig_board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    target_pcb = orig_board_path
    if solution_id:
        cand = _resolve_solution_pcb_path(board_id=board_id, solution_id=solution_id)
        if cand and cand.is_file():
            target_pcb = cand
        else:
            raise HTTPException(status_code=404, detail="Solution file not found")
    zip_name = f"{orig_board_path.stem}_{solution_id or 'baseline'}_project.zip"
    return _build_project_zip_response(orig_board_path, target_pcb, board_id, zip_name)


@router.get("/pcb/{board_id}/connectivity")
async def get_board_connectivity(board_id: str, solution_id: Optional[str] = None):
    """Run deterministic copper connectivity analysis on the board (or a routed solution)."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    target_path = board_path
    if solution_id:
        cand = _resolve_solution_pcb_path(board_id=board_id, solution_id=solution_id)
        if cand and cand.is_file():
            target_path = cand

    try:
        from app.pcb.connectivity import analyze_board_connectivity
    except ImportError:
        from backend.app.pcb.connectivity import analyze_board_connectivity

    board = PCBParser.from_file(target_path)
    result = analyze_board_connectivity(board)
    return {
        "board_id": board_id,
        "solution_id": solution_id,
        **result,
    }


def _get_resolved_decoupling(board_id: str, b: Any, setup_cfg: Optional[BoardSetupConfig] = None) -> List[Dict[str, Any]]:
    from app.pcb.rule_resolution import resolve_decoupling_pairs
    from app.api.routes_docs import _load_rule_manager
    mgr = _load_rule_manager(board_id)
    return resolve_decoupling_pairs(b, setup_cfg, rule_manager=mgr)


def _get_resolved_diff_pairs(b: Any, setup_cfg: Optional[BoardSetupConfig] = None) -> List[Dict[str, Any]]:
    from app.pcb.rule_resolution import resolve_differential_pairs
    return resolve_differential_pairs(b, setup_cfg)
    if not net_name:
        return False
    upper = net_name.strip().upper()
    return upper in {"GND", "AGND", "DGND", "PGND", "VSS", "AVSS", "DVSS", "GNDA", "GNDD"} or upper.startswith("GND")


def _is_power_net(net_name: Optional[str], setup_cfg: Optional[BoardSetupConfig] = None) -> bool:
    if not net_name or _is_ground_net(net_name):
        return False
    if setup_cfg and getattr(setup_cfg, "net_types", None):
        nt = setup_cfg.net_types.get(net_name, "").lower()
        if nt in {"power", "pwr", "supply"}:
            return True
    upper = net_name.strip().upper()
    return (
        upper.startswith("+")
        or upper.startswith("VCC")
        or upper.startswith("VDD")
        or upper.startswith("VBUS")
        or upper.startswith("AVDD")
        or upper.startswith("DVDD")
        or upper in {"3V3", "5V", "1V8", "2V5", "12V", "VIN", "VOUT"}
    )


def _resolve_decoupling_pairs(b, setup_cfg: Optional[BoardSetupConfig] = None, max_dist_mm: float = 15.0) -> List[Dict[str, Any]]:
    """Resolve decoupling capacitor-to-IC power pin relationships from board connectivity."""
    results: List[Dict[str, Any]] = []
    footprints = getattr(b, "footprints", None) or []
    if not footprints:
        return results

    # Identify candidate ICs (multi-pin components with >= 3 pads, excluding connectors/headers if possible)
    def _fp_ref(fp_obj) -> str:
        return (getattr(fp_obj, "reference", None) or getattr(fp_obj, "ref", "") or "").strip()

    def _pad_xy(p_obj) -> Tuple[float, float]:
        px = getattr(p_obj, "x_mm", None)
        py = getattr(p_obj, "y_mm", None)
        if px is None:
            px = getattr(p_obj, "x", 0.0)
        if py is None:
            py = getattr(p_obj, "y", 0.0)
        return float(px), float(py)

    def _pad_id(p_obj) -> str:
        return str(getattr(p_obj, "pad_id", None) or getattr(p_obj, "id", "") or "")

    ics = [fp for fp in footprints if len(getattr(fp, "pads", None) or []) >= 3 and not _fp_ref(fp).upper().startswith("J")]
    if not ics:
        return results

    for fp in footprints:
        ref = _fp_ref(fp)
        pads = getattr(fp, "pads", None) or []
        if not ref.upper().startswith("C") or len(pads) != 2:
            continue

        gnd_pad = next((p for p in pads if _is_ground_net(getattr(p, "net_name", None))), None)
        pwr_pad = next((p for p in pads if _is_power_net(getattr(p, "net_name", None), setup_cfg)), None)
        if not gnd_pad or not pwr_pad:
            continue

        pwr_net = pwr_pad.net_name
        pwr_x, pwr_y = _pad_xy(pwr_pad)
        best_ic = None
        best_ic_pad = None
        best_ic_xy = (0.0, 0.0)
        best_dist = float("inf")

        for ic in ics:
            for ic_pad in getattr(ic, "pads", None) or []:
                if getattr(ic_pad, "net_name", None) != pwr_net:
                    continue
                ic_x, ic_y = _pad_xy(ic_pad)
                dx = ic_x - pwr_x
                dy = ic_y - pwr_y
                dist = (dx * dx + dy * dy) ** 0.5
                if dist <= max_dist_mm and dist < best_dist:
                    best_dist = dist
                    best_ic = ic
                    best_ic_pad = ic_pad
                    best_ic_xy = (ic_x, ic_y)

        if best_ic is not None and best_ic_pad is not None:
            results.append({
                "cap_ref": ref,
                "cap_pad_id": _pad_id(pwr_pad),
                "cap_gnd_pad_id": _pad_id(gnd_pad),
                "cap_pos": {"x": pwr_x, "y": pwr_y},
                "ic_ref": _fp_ref(best_ic),
                "ic_pad_id": _pad_id(best_ic_pad),
                "ic_pos": {"x": best_ic_xy[0], "y": best_ic_xy[1]},
                "power_net": pwr_net,
                "gnd_net": gnd_pad.net_name,
                "net_id": getattr(pwr_pad, "net_code", getattr(pwr_pad, "net_id", None)),
                "distance_mm": round(best_dist, 3),
                "source": "inferred",
            })

    return results


@router.get("/pcb/{board_id}/geometry")
async def get_board_geometry(board_id: str, solution_id: Optional[str] = Query(None)):
    """
    Returns 2D rendering primitives (Canvas/SVG friendly) for:
    - Board outlines
    - Footprints and Pads
    - Tracks
    - Vias
    - Ratsnest airwires
    If solution_id is provided, loads the optimized solution board; otherwise original.
    """
    board_path = None
    if solution_id:
        board_path = _resolve_solution_pcb_path(board_id=board_id, solution_id=solution_id)

    if not board_path:
        board_path = StorageService.get_board_path(board_id)

    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    b = PCBParser.from_file(board_path)
    setup_cfg = _get_or_init_setup(board_id)
    setup_cfg.apply_to_board(b)
    drc = DRCEngine.check_board(b)

    pads_data = [
        {
            "id": f"{p.footprint_ref}.{p.pad_id}",
            "ref": p.footprint_ref,
            "pin": p.pad_id,
            "x": p.x_mm,
            "y": p.y_mm,
            "width": p.width_mm,
            "height": p.height_mm,
            "drill": p.drill_mm,
            "shape": p.shape,
            "type": p.pad_type,
            "rotation": getattr(p, "rotation_deg", 0.0),
            "layers": p.layers,
            "net_code": p.net_code,
            "net_name": p.net_name,
            "custom_polygons": [
                [{"x": pt[0], "y": pt[1]} for pt in poly]
                for poly in getattr(p, "custom_copper_polygons", [])
            ],
        }
        for p in b.pads
    ]

    footprints_data = [
        {
            "id": fp.uuid or fp.reference,
            "ref": fp.reference,
            "value": fp.value,
            "library_id": fp.library_id,
            "layer": fp.layer,
            "x": fp.x_mm,
            "y": fp.y_mm,
            "rotation": fp.rotation_deg,
            "graphics": fp.graphics,
            "pads": [
                {
                    "id": p.pad_id,
                    "x": p.x_mm,
                    "y": p.y_mm,
                    "width": p.width_mm,
                    "height": p.height_mm,
                    "drill": p.drill_mm,
                    "shape": p.shape,
                    "type": p.pad_type,
                    "rotation": p.rotation_deg,
                    "layers": p.layers,
                    "net_id": p.net_code,
                    "net_name": p.net_name,
                    "custom_polygons": [
                        [{"x": pt[0], "y": pt[1]} for pt in poly]
                        for poly in getattr(p, "custom_copper_polygons", [])
                    ],
                }
                for p in fp.pads
            ],
        }
        for fp in b.footprints
    ]

    zones_data = [
        {
            "net_code": z.net_code,
            "net_name": z.net_name,
            "layers": z.layers,
            "layer": z.layers[0] if z.layers else "F.Cu",
            "is_keepout": z.is_keepout,
            "is_filled": bool(z.filled_polygons),
            "outline": [{"x": pt[0], "y": pt[1]} for pt in getattr(z, "outline", [])],
            "filled_polygons": [
                {
                    "layer": poly.layer,
                    "points": [{"x": pt[0], "y": pt[1]} for pt in poly.points],
                    "holes": [[{"x": pt[0], "y": pt[1]} for pt in hole] for hole in poly.holes],
                }
                for poly in z.filled_polygons
            ],
        }
        for z in getattr(b, "zones", [])
        if not z.is_keepout
    ]

    tracks_data = [
        {
            "x1": t.x1_mm,
            "y1": t.y1_mm,
            "x2": t.x2_mm,
            "y2": t.y2_mm,
            "width": t.width_mm,
            "layer": t.layer,
            "net_code": t.net_code,
            "net_name": b.nets[t.net_code].name if t.net_code in b.nets else "",
            "locked": getattr(t, "locked", False),
        }
        for t in b.tracks
    ]

    vias_data = [
        {
            "x": v.x_mm,
            "y": v.y_mm,
            "size": v.size_mm,
            "drill": v.drill_mm,
            "layers": v.layers,
            "net_code": v.net_code,
            "net_name": b.nets[v.net_code].name if v.net_code in b.nets else "",
            "locked": getattr(v, "locked", False),
        }
        for v in b.vias
    ]

    airwires_data = [asdict(u) for u in drc.unrouted_connections]

    keepouts_data = [
        {
            "layers": z.layers,
            "outline": z.outline,
            "keepout_rules": z.keepout_rules,
        }
        for z in getattr(b, "zones", [])
        if z.is_keepout
    ]

    return {
        "board_id": board_id,
        "is_optimized": bool(solution_id),
        "boundary": {
            "min_x": b.boundary.min_x,
            "max_x": b.boundary.max_x,
            "min_y": b.boundary.min_y,
            "max_y": b.boundary.max_y,
            "width_mm": b.boundary.width_mm,
            "height_mm": b.boundary.height_mm,
            "shapes": b.boundary.shapes,
        },
        "layers": b.copper_layers,
        "footprints": footprints_data,
        "zones": zones_data,
        "pads": pads_data,
        "tracks": tracks_data,
        "vias": vias_data,
        "airwires": airwires_data,
        "keepouts": keepouts_data,
        "drc_violations": [asdict(v) for v in drc.violations],
        "clearance_mm": setup_cfg.clearance_mm,
        "edge_clearance_mm": setup_cfg.edge_clearance_mm,
        "net_classes": setup_cfg.net_classes,
        "net_assignments": setup_cfg.net_assignments,
        "decoupling_pairs": _get_resolved_decoupling(board_id, b, setup_cfg),
        "differential_pairs": _get_resolved_diff_pairs(b, setup_cfg),
    }


@router.get("/pcb/{board_id}/issues")
async def get_pcb_issues(board_id: str, solution_id: Optional[str] = Query(None)):
    """Run unified DRC (geometric + kicad-cli if available) and classify Auto-Fix vs Manual-Fix issues."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    target_path = board_path
    failed_attempts: Optional[List[Dict[str, Any]]] = None
    if solution_id:
        sol_cand = _resolve_solution_pcb_path(board_id=board_id, solution_id=solution_id)
        if sol_cand and sol_cand.is_file():
            target_path = sol_cand
            meta_json = sol_cand.with_suffix(".json")
            if meta_json.is_file():
                try:
                    meta_data = json.loads(meta_json.read_text(encoding="utf-8"))
                    failed_attempts = meta_data.get("failed_attempts")
                except Exception:
                    pass

    try:
        from app.pcb.autofix import PCBIssueAnalyzer
    except ImportError:
        from backend.app.pcb.autofix import PCBIssueAnalyzer

    board = await _parse_board(target_path)
    setup_cfg = _get_or_init_setup(board_id)
    setup_cfg.apply_to_board(board)
    result = await _run_pcb(PCBIssueAnalyzer.analyze, board, str(target_path), failed_attempts)
    return {
        "board_id": board_id,
        "solution_id": solution_id,
        **result,
    }


class AutoFixRequest(BaseModel):
    solution_id: Optional[str] = None
    allowed_layers: Optional[List[str]] = None
    preview: bool = False
    approved: bool = True


def _run_autofix_impl(board_id: str, req: AutoFixRequest, force_preview: bool = False) -> Dict[str, Any]:
    import time as _time
    import uuid as _uuid

    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    target_path = board_path
    if req.solution_id:
        sol_cand = _resolve_solution_pcb_path(board_id=board_id, solution_id=req.solution_id)
        if sol_cand and sol_cand.is_file():
            target_path = sol_cand

    try:
        from app.pcb.autofix import AutoFixEngine
        from app.pcb.routing.models import RouteConfig
    except ImportError:
        from backend.app.pcb.autofix import AutoFixEngine
        from backend.app.pcb.routing.models import RouteConfig

    text = target_path.read_text(encoding="utf-8", errors="replace")
    board = PCBParser.from_string(text, filename=target_path.name)
    setup_cfg = _get_or_init_setup(board_id)
    setup_cfg.apply_to_board(board)

    cfg = RouteConfig.from_profile("quality")
    cfg.trace_width_mm = setup_cfg.track_width_mm
    cfg.clearance_mm = setup_cfg.clearance_mm
    cfg.via_size_mm = setup_cfg.via_diameter_mm
    cfg.via_drill_mm = setup_cfg.via_drill_mm
    cfg.edge_clearance_mm = setup_cfg.edge_clearance_mm
    cfg.allowed_layers = req.allowed_layers or setup_cfg.allowed_layers

    is_preview = bool(force_preview or req.preview)
    fix_res = AutoFixEngine.apply_auto_fixes(
        board, text, base_cfg=cfg, preview=is_preview, approved=bool(req.approved)
    )
    if is_preview or not req.approved:
        return {
            "status": fix_res.get("status", "preview"),
            "board_id": board_id,
            "solution_id": req.solution_id,
            "fixed": False,
            "proposed_modifications": fix_res.get("proposed_modifications", []),
            "actions_taken": [],
            "rolled_back_actions": [],
            "before_metrics": fix_res.get("before_metrics", {}),
            "after_metrics": fix_res.get("after_metrics", {}),
            "remaining_issues": fix_res.get("remaining_issues", []),
            "failed_attempts": fix_res.get("failed_attempts", []),
            "winner_strategy": "preview",
        }

    updated_text = fix_res.get("updated_kicad_pcb") or text

    sol_id = f"sol_{_uuid.uuid4().hex[:8]}"
    sol_dir = board_path.parent / "solutions"
    sol_dir.mkdir(parents=True, exist_ok=True)
    sol_pcb = sol_dir / f"{sol_id}.kicad_pcb"
    sol_pcb.write_text(updated_text, encoding="utf-8")

    orig_board = PCBParser.from_file(board_path)
    fixed_board = PCBParser.from_string(updated_text, filename=sol_pcb.name)
    comp = BoardComparator.compare(orig_board, fixed_board)

    sol_meta = {
        "id": sol_id,
        "solution_id": sol_id,
        "board_id": board_id,
        "filename": sol_pcb.name,
        "status": "completed",
        "engine": "Native Auto-Fix Engine",
        "strategy_name": f"auto_fix ({fix_res.get('winner_strategy', 'multi_seed')})",
        "strategy_description": "; ".join(fix_res.get("actions_taken", [])),
        "is_winner": True,
        "created_at": _time.time(),
        "kicad_pcb_path": str(sol_pcb),
        "routed_pcb_path": str(sol_pcb),
        "metrics": {
            "total_wire_length_mm": round(fixed_board.total_track_length_mm, 2),
            "via_count": len(fixed_board.vias),
            "completion_percentage": comp.completion_optimized,
            "unconnected_count": comp.unconnected_optimized,
            "drc_violation_count": comp.drc_violations_optimized,
            "execution_time_seconds": 0.0,
        },
        "improvements": {
            "wire_length_delta_mm": round(comp.total_track_length_delta_mm, 2),
            "unconnected_resolved": max(0, comp.unconnected_original - comp.unconnected_optimized),
            "drc_delta": comp.drc_violations_delta,
        },
        "recommendations": comp.recommendations,
        "failed_attempts": fix_res.get("failed_attempts", []),
        "comparison": asdict(comp),
    }
    (sol_dir / f"{sol_id}.json").write_text(json.dumps(sol_meta, indent=2), encoding="utf-8")

    return {
        "status": "completed",
        "board_id": board_id,
        "solution_id": sol_id,
        "download_url": f"/api/solutions/{sol_id}/download",
        "project_download_url": f"/api/solutions/{sol_id}/download-project",
        "fixed": fix_res.get("fixed", False),
        "proposed_modifications": fix_res.get("proposed_modifications", []),
        "actions_taken": fix_res.get("actions_taken", []),
        "rolled_back_actions": fix_res.get("rolled_back_actions", []),
        "before_metrics": fix_res.get("before_metrics", {}),
        "after_metrics": fix_res.get("after_metrics", {}),
        "remaining_issues": fix_res.get("remaining_issues", []),
        "failed_attempts": fix_res.get("failed_attempts", []),
        "winner_strategy": fix_res.get("winner_strategy", "multi_seed"),
        "solution": sol_meta,
    }


@router.post("/pcb/{board_id}/autofix/preview")
async def preview_autofix_pcb(board_id: str, req: AutoFixRequest = AutoFixRequest()):
    """Preview controlled Auto-Fix modifications in an isolated working copy without modifying files."""
    return _run_autofix_impl(board_id, req, force_preview=True)


@router.post("/pcb/{board_id}/autofix")
async def autofix_pcb(board_id: str, req: AutoFixRequest = AutoFixRequest()):
    """Apply deterministic Auto-Fixes (multi-seed routing, width repair, via pruning) and save downloadable .kicad_pcb."""
    return _run_autofix_impl(board_id, req, force_preview=False)
