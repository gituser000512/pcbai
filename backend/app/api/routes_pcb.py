"""
FastAPI Routes for PCB Operations: Upload, Analysis, Routing, Metrics, Solutions, and 2D Geometry.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import os
from fastapi import Form
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
import asyncio
from concurrent.futures import ThreadPoolExecutor

try:
    from app.evaluation.comparator import BoardComparator
    from app.jobs.manager import JobManager
    from app.pcb.drc import DRCEngine
    from app.pcb.parser import PCBBoard, PCBParser
    from app.pcb.cache import parsed_pcb_cache
    from app.pcb.setup_config import BoardSetupConfig, BoardSetupUpdateRequest
    from app.placement.optimizer import PlacementAnalyzer
    from app.services.storage import StorageService
except ImportError:
    from backend.app.evaluation.comparator import BoardComparator
    from backend.app.jobs.manager import JobManager
    from backend.app.pcb.drc import DRCEngine
    from backend.app.pcb.parser import PCBBoard, PCBParser
    from backend.app.pcb.cache import parsed_pcb_cache
    from backend.app.pcb.setup_config import BoardSetupConfig, BoardSetupUpdateRequest
    from backend.app.placement.optimizer import PlacementAnalyzer
    from backend.app.services.storage import StorageService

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
    strategy: str = "Greedy"  # Greedy, Global, Hybrid
    # Native-router controls exposed by the advanced routing engine.
    selected_net_ids: Optional[List[int]] = None
    allowed_layers: Optional[List[str]] = None
    protected_net_names: Optional[List[str]] = None
    region: Optional[Tuple[float, float, float, float]] = None
    dry_run: bool = False
    max_time_seconds: float = 120.0
    max_routes: int = 200


@router.post("/pcb/upload")
async def upload_pcb(file: UploadFile = File(...)):
    """Upload a .kicad_pcb file, validate format, and initialize board record."""
    if not file.filename.endswith(".kicad_pcb"):
        raise HTTPException(status_code=400, detail="Invalid file type. Only .kicad_pcb files are supported.")

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # Validate that it parses as KiCad S-expression
    try:
        text = content.decode("utf-8", errors="replace")
        b = PCBParser.from_string(text, filename=file.filename)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse KiCad PCB: {e}")

    meta = StorageService.save_upload(file.filename, content)
    board_id = meta["board_id"]

    return {
        "board_id": board_id,
        "filename": file.filename,
        "size_bytes": len(content),
        "status": "UPLOADED",
        "message": "KiCad PCB uploaded and validated successfully.",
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
    if not pcb_file.filename or not pcb_file.filename.endswith(".kicad_pcb"):
        raise HTTPException(status_code=400, detail="A .kicad_pcb file is required.")
    if mode == "project" and (pro_file is None or not pro_file.filename or not pro_file.filename.endswith(".kicad_pro")):
        raise HTTPException(status_code=400, detail="A .kicad_pro file is required for Project Upload.")
    if sch_file is not None and sch_file.filename and not sch_file.filename.endswith(".kicad_sch"):
        raise HTTPException(status_code=400, detail="Schematic file must have a .kicad_sch extension.")
    if dru_file is not None and dru_file.filename and not dru_file.filename.endswith(".kicad_dru"):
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
        PCBParser.from_string(pcb_text, filename=pcb_file.filename)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse KiCad PCB: {e}")

    meta = StorageService.save_upload(pcb_file.filename, pcb_bytes)
    board_id = meta["board_id"]
    board_path = StorageService.get_board_path(board_id)
    applied_rules: Dict[str, Any] = {}
    rule_source = "default"
    cfg = _get_or_init_setup(board_id)
    setup_modified = False

    if pro_bytes:
        pro_path = board_path.with_suffix(".kicad_pro") if board_path else None
        if pro_path:
            pro_path.write_bytes(pro_bytes)
        try:
            try:
                from app.pcb.kicad_pro_parser import parse_kicad_pro
            except ImportError:
                from backend.app.pcb.kicad_pro_parser import parse_kicad_pro
            if pro_path:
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

    if dru_bytes:
        dru_path = board_path.with_suffix(".kicad_dru") if board_path else None
        if dru_path:
            dru_path.write_bytes(dru_bytes)
        try:
            try:
                from app.pcb.kicad_dru_parser import parse_kicad_dru
            except ImportError:
                from backend.app.pcb.kicad_dru_parser import parse_kicad_dru
            if dru_path:
                dru_data = parse_kicad_dru(dru_path)
                applied_rules["custom_dru"] = dru_data if isinstance(dru_data, dict) else getattr(dru_data, "__dict__", str(dru_data))
                rule_source = "kicad_dru"
        except Exception as e:
            applied_rules["dru_warning"] = str(e)

    if setup_modified:
        StorageService.save_setup_raw(board_id, cfg.model_dump())

    sch_summary: Dict[str, Any] = {}
    if sch_bytes:
        sch_text = sch_bytes.decode("utf-8", errors="replace")
        sch_summary = {
            "filename": sch_file.filename if sch_file else "",
            "size_bytes": len(sch_bytes),
            "symbol_count": sch_text.count("(symbol "),
            "label_count": sch_text.count("(label ") + sch_text.count("(global_label "),
        }

    return {
        "board_id": board_id,
        "board_name": board_name.strip() or pcb_file.filename.replace(".kicad_pcb", ""),
        "mode": mode,
        "total_size_bytes": total_bytes,
        "rule_source": rule_source,
        "applied_rules": applied_rules,
        "schematic_summary": sch_summary,
        "status": "UPLOADED",
    }


@router.get("/pcb")
async def list_pcbs():
    """List all uploaded/loaded PCB boards."""
    try:
        from backend.app.services.pcb_service import pcb_service as _pcb_svc
        return _pcb_svc.list_boards()
    except Exception:
        return StorageService.list_boards()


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
        if req.region is not None and selected_net_ids is None:
            xmin, ymin, xmax, ymax = req.region
            selected_net_ids = sorted({
                pad.net_code
                for fp in board.footprints
                for pad in fp.pads
                if pad.net_code > 0 and xmin <= pad.x_mm <= xmax and ymin <= pad.y_mm <= ymax
            })
        cfg = RouteConfig(
            trace_width_mm=setup_cfg.track_width_mm,
            via_size_mm=setup_cfg.via_diameter_mm,
            via_drill_mm=setup_cfg.via_drill_mm,
            clearance_mm=setup_cfg.clearance_mm,
            edge_clearance_mm=setup_cfg.edge_clearance_mm,
            selected_net_ids=selected_net_ids,
            allowed_layers=getattr(req, "allowed_layers", None) or setup_cfg.allowed_layers,
            protected_net_names=getattr(req, "protected_net_names", None),
            dry_run=getattr(req, "dry_run", False),
            max_time_seconds=getattr(req, "max_time_seconds", 120.0),
            max_routes=getattr(req, "max_routes", 200),
        )
        res = route_board(board, config=cfg, original_text=text)
        solution_id = None
        if res.output_kicad_pcb and not getattr(req, "dry_run", False):
            solution_id = f"sol_{_uuid.uuid4().hex[:8]}"
            sol_dir = board_path.parent / "solutions"
            sol_dir.mkdir(parents=True, exist_ok=True)
            sol_pcb = sol_dir / f"{solution_id}.kicad_pcb"
            sol_pcb.write_text(res.output_kicad_pcb, encoding="utf-8")

        return {
            "board_id": board_id,
            "solution_id": solution_id,
            "status": "completed" if res.nets_still_incomplete == 0 else "partially_completed",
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
            "duration_seconds": res.duration_seconds,
        }

    job = JobManager.create_job(
        board_id=board_id,
        parameters={
            "max_passes": req.max_passes,
            "threads": req.threads,
            "strategy": req.strategy,
            "setup_snapshot": setup_cfg.model_dump(),
        },
    )
    JobManager.start_job_async(job.job_id)

    return {
        "job_id": job.job_id,
        "board_id": board_id,
        "status": job.status,
        "progress": job.progress,
        "message": "Autorouting job queued and started.",
    }


@router.get("/jobs/{job_id}")
async def get_job_status(job_id: str):
    """Get job progress, status, and metrics."""
    job = JobManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    return asdict(job)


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


@router.get("/pcb/{board_id}/solutions")
async def get_board_solutions(board_id: str):
    """List all generated solutions and routing candidates for a given board."""
    solutions = []
    seen_ids = set()
    for j_dir in StorageService.JOBS_DIR.iterdir():
        sol_file = j_dir / "solution.json"
        if sol_file.is_file():
            try:
                data = json.loads(sol_file.read_text(encoding="utf-8"))
                if data.get("board_id") == board_id:
                    sid = data.get("id") or data.get("solution_id")
                    if sid:
                        seen_ids.add(sid)
                    solutions.append(data)
            except Exception:
                pass
    board_path = StorageService.get_board_path(board_id)
    if board_path and board_path.is_file():
        sol_dir = board_path.parent / "solutions"
        if sol_dir.is_dir():
            for sol_pcb in sorted(sol_dir.glob("*.kicad_pcb")):
                sid = sol_pcb.stem
                if sid not in seen_ids:
                    seen_ids.add(sid)
                    solutions.append({
                        "id": sid,
                        "solution_id": sid,
                        "board_id": board_id,
                        "status": "completed",
                        "engine": "deterministic",
                        "kicad_pcb_path": str(sol_pcb),
                    })
    return {"board_id": board_id, "solutions": solutions}


@router.get("/solutions/{solution_id}/download")
async def download_solution_pcb(solution_id: str):
    """Download the generated routed .kicad_pcb file."""
    for j_dir in StorageService.JOBS_DIR.iterdir():
        sol_file = j_dir / "solution.json"
        if sol_file.is_file():
            try:
                data = json.loads(sol_file.read_text(encoding="utf-8"))
                if data.get("solution_id") == solution_id:
                    pcb_path = Path(data["routed_pcb_path"])
                    if pcb_path.is_file():
                        return FileResponse(
                            path=str(pcb_path),
                            filename=pcb_path.name,
                            media_type="application/octet-stream",
                        )
            except Exception:
                pass
    for sol_pcb in StorageService.UPLOADS_DIR.glob(f"*/solutions/{solution_id}.kicad_pcb"):
        if sol_pcb.is_file():
            return FileResponse(
                path=str(sol_pcb),
                filename=sol_pcb.name,
                media_type="application/octet-stream",
            )
    raise HTTPException(status_code=404, detail="Solution file not found")


@router.get("/pcb/{board_id}/connectivity")
async def get_board_connectivity(board_id: str, solution_id: Optional[str] = None):
    """Run deterministic copper connectivity analysis on the board (or a routed solution)."""
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    target_path = board_path
    if solution_id:
        for j_dir in StorageService.JOBS_DIR.iterdir():
            sol_file = j_dir / "solution.json"
            if sol_file.is_file():
                try:
                    data = json.loads(sol_file.read_text(encoding="utf-8"))
                    if data.get("solution_id") == solution_id:
                        cand = Path(data["routed_pcb_path"])
                        if cand.is_file():
                            target_path = cand
                            break
                except Exception:
                    pass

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
        for j_dir in StorageService.JOBS_DIR.iterdir():
            sol_file = j_dir / "solution.json"
            if sol_file.is_file():
                try:
                    data = json.loads(sol_file.read_text(encoding="utf-8"))
                    if data.get("solution_id") == solution_id:
                        board_path = Path(data["routed_pcb_path"])
                        break
                except Exception:
                    pass

    if not board_path:
        board_path = StorageService.get_board_path(board_id)

    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")

    b = PCBParser.from_file(board_path)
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
            "layers": p.layers,
            "net_code": p.net_code,
            "net_name": p.net_name,
        }
        for p in b.pads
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
        }
        for v in b.vias
    ]

    airwires_data = [asdict(u) for u in drc.unrouted_connections]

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
        "pads": pads_data,
        "tracks": tracks_data,
        "vias": vias_data,
        "airwires": airwires_data,
    }
