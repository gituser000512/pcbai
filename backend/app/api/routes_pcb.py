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
    strategy: str = "Greedy"  # Greedy, Global, Hybrid, balanced, quality, multi_seed
    multi_seed: bool = False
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
    if not file.filename.lower().endswith(".kicad_pcb"):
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
    if not pcb_file.filename or not pcb_file.filename.lower().endswith(".kicad_pcb"):
        raise HTTPException(status_code=400, detail="A .kicad_pcb file is required.")
    if mode == "project" and (pro_file is None or not pro_file.filename or not pro_file.filename.lower().endswith(".kicad_pro")):
        raise HTTPException(status_code=400, detail="A .kicad_pro file is required for Project Upload.")
    if sch_file is not None and sch_file.filename and not sch_file.filename.lower().endswith(".kicad_sch"):
        raise HTTPException(status_code=400, detail="Schematic file must have a .kicad_sch extension.")
    if dru_file is not None and dru_file.filename and not dru_file.filename.lower().endswith(".kicad_dru"):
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
    seen: Dict[str, Dict[str, Any]] = {}
    for b in StorageService.list_boards():
        bid = b.get("board_id")
        if bid:
            seen[bid] = b
    try:
        from backend.app.services.pcb_service import pcb_service as _pcb_svc
        for b in _pcb_svc.list_boards():
            bid = b.get("board_id")
            if bid and bid not in seen:
                seen[bid] = b
    except Exception:
        pass
    return sorted(seen.values(), key=lambda b: b.get("uploaded_at", ""), reverse=True)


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
            xmin, ymin, xmax, ymax = req.region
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
        cfg.max_time_seconds = getattr(req, "max_time_seconds", cfg.max_time_seconds)
        cfg.max_routes = getattr(req, "max_routes", cfg.max_routes)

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
        solution_id = None
        sol_meta = None
        revision_summaries: List[Dict[str, Any]] = []

        if use_multi_seed:
            try:
                from app.pcb.routing.multi_seed import run_multi_seed_optimization
            except ImportError:
                from backend.app.pcb.routing.multi_seed import run_multi_seed_optimization

            ms_opt = run_multi_seed_optimization(board, base_cfg=cfg, original_text=text)
            res = ms_opt.winner.result
            failed_attempts_list = _extract_failures(res)

            if not getattr(req, "dry_run", False):
                # Save secondary revisions slightly earlier so winner sorts newest/first
                for rev_idx, cand in enumerate(reversed(ms_opt.candidates)):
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
                    revision_summaries.append({
                        "solution_id": sid,
                        "strategy_name": cand.strategy_name,
                        "is_winner": cand.is_winner,
                        "completion_percentage": cand.completion_percentage,
                        "via_count": cand.via_count,
                        "wire_length_mm": cand.wire_length_mm,
                        "drc_violation_count": cand.drc_violation_count,
                    })
                    if cand.is_winner:
                        solution_id = sid
                        sol_meta = meta_obj
                revision_summaries.reverse()
        else:
            res = route_board(board, config=cfg, original_text=text)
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

        # Register a completed job record in JobManager so /api/jobs/{job_id} works
        job = JobManager.create_job(
            board_id=board_id,
            parameters={
                "strategy": prof,
                "max_passes": getattr(req, "max_passes", setup_cfg.max_passes),
                "threads": getattr(req, "threads", setup_cfg.threads),
            },
        )
        job.status = "COMPLETED"
        job.progress = 100
        job.solution_id = solution_id
        if sol_meta and "metrics" in sol_meta:
            job.metrics = sol_meta["metrics"]
        job.logs.append(f"[{_time.strftime('%H:%M:%S')}] Routing complete: {res.tracks_generated} tracks and {res.vias_generated} vias generated.")
        j_dir = StorageService.get_job_dir(job.job_id)
        if j_dir:
            JobManager._save_meta(job, j_dir)
            if sol_meta:
                (j_dir / "solution.json").write_text(json.dumps(sol_meta, indent=2), encoding="utf-8")

        status_str = "completed"
        if res.tracks_generated == 0 and res.nets_still_incomplete == 0:
            msg_text = f"All {res.connectivity_after.get('total_nets', 0)} nets are already fully connected (ground/power nets are satisfied by copper zones). 0 new tracks required."
        else:
            msg_text = f"Routing complete: {res.tracks_generated} tracks and {res.vias_generated} vias generated."

        return {
            "job_id": job.job_id,
            "id": job.job_id,
            "board_id": board_id,
            "solution_id": solution_id,
            "status": status_str,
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
                "id": job.job_id,
                "job_id": job.job_id,
                "board_id": board_id,
                "status": "completed",
                "progress_percentage": 100,
                "solution_id": solution_id,
                "metrics": sol_meta.get("metrics") if sol_meta else {},
            },
            "message": msg_text,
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
    """Download the generated routed .kicad_pcb file."""
    pcb_path = _resolve_solution_pcb_path(board_id=None, solution_id=solution_id)
    if pcb_path and pcb_path.is_file():
        return FileResponse(
            path=str(pcb_path),
            filename=pcb_path.name,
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


@router.post("/pcb/{board_id}/autofix")
async def autofix_pcb(board_id: str, req: AutoFixRequest = AutoFixRequest()):
    """Apply deterministic Auto-Fixes (multi-seed routing + cleanup) and save downloadable .kicad_pcb revision."""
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

    fix_res = AutoFixEngine.apply_auto_fixes(board, text, base_cfg=cfg)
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
        "fixed": fix_res.get("fixed", False),
        "actions_taken": fix_res.get("actions_taken", []),
        "before_metrics": fix_res.get("before_metrics", {}),
        "after_metrics": fix_res.get("after_metrics", {}),
        "remaining_issues": fix_res.get("remaining_issues", []),
        "failed_attempts": fix_res.get("failed_attempts", []),
        "winner_strategy": fix_res.get("winner_strategy", "multi_seed"),
        "solution": sol_meta,
    }
