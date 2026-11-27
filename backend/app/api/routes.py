"""
FastAPI REST API Routes.
Implements the required endpoints for PCB upload, analysis, routing, jobs, solutions, downloads, and AI agent.
"""
from __future__ import annotations
import os
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, File, UploadFile, HTTPException, Query, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.app.services.pcb_service import pcb_service
from backend.app.jobs.job_manager import job_manager
from backend.app.agents.cooper_agent import cooper_agent

router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    board_id: str
    message: str


class RouteRequest(BaseModel):
    strategy: str = "default"


# 1. PCB Upload
@router.post("/pcb/upload")
async def upload_pcb(file: UploadFile = File(...)):
    if not file.filename.endswith(".kicad_pcb"):
        raise HTTPException(status_code=400, detail="Invalid file type. Only .kicad_pcb files are supported.")

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    meta = pcb_service.register_uploaded_board(file.filename, content)
    return {
        "status": "success",
        "board": meta,
        "message": f"Board '{file.filename}' uploaded successfully."
    }


# 2. List PCBs
@router.get("/pcb")
async def list_pcbs():
    return pcb_service.list_boards()


# 3. PCB Samples (Instant Demo)
@router.get("/pcb/samples")
async def get_pcb_samples():
    return pcb_service.list_sample_boards()


@router.post("/pcb/samples/{sample_name}/load")
async def load_sample(sample_name: str):
    try:
        meta = pcb_service.load_sample_board(sample_name)
        return {"status": "success", "board": meta}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# 4. PCB Analyze
@router.post("/pcb/{id}/analyze")
async def analyze_pcb(id: str):
    try:
        analysis = pcb_service.analyze_board(id)
        return analysis
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")


# 5. PCB Route
@router.post("/pcb/{id}/route")
async def route_pcb(id: str, req: RouteRequest = RouteRequest()):
    try:
        job = pcb_service.start_routing_job(id, strategy=req.strategy)
        return {
            "status": "success",
            "job": job,
            "message": "Routing job started in background."
        }
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# 6. Job Status
@router.get("/jobs/{job_id}")
async def get_job_status(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return job


# 7. Job Logs
@router.get("/jobs/{job_id}/logs")
async def get_job_logs(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return {"job_id": job_id, "logs": job.logs}


# 8. PCB Metrics
@router.get("/pcb/{id}/metrics")
async def get_pcb_metrics(id: str):
    try:
        analysis = pcb_service.get_board_analysis(id)
        sols = pcb_service.get_solutions(id)
        return {
            "board_id": id,
            "dimensions": analysis["analysis"]["dimensions"],
            "components": analysis["analysis"]["components"]["total_count"],
            "nets": analysis["analysis"]["nets"]["total_count"],
            "routable_nets": analysis["analysis"]["nets"]["routable_net_count"],
            "unconnected_count": len(analysis["analysis"]["unconnected_connections"]),
            "drc_violations": analysis["drc_summary"]["total"],
            "solutions_available": len(sols),
            "latest_solution": sols[0] if sols else None
        }
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# 9. PCB Solutions
@router.get("/pcb/{id}/solutions")
async def get_pcb_solutions(id: str):
    return pcb_service.get_solutions(id)


# 10. Download Solution
@router.get("/solutions/{solution_id}/download")
async def download_solution(solution_id: str):
    file_path = pcb_service.get_solution_download_path(solution_id)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Solution file for {solution_id} not found.")

    return FileResponse(
        path=str(file_path),
        filename=f"{solution_id}.kicad_pcb",
        media_type="application/octet-stream"
    )


# 11. PCB 2D Geometry (for visual viewer and before/after comparison)
@router.get("/pcb/{id}/geometry")
async def get_pcb_geometry(id: str, solution_id: Optional[str] = Query(None)):
    try:
        return pcb_service.get_board_geometry(id, solution_id=solution_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# 12. Cooper AI Assistant Chat
@router.post("/agent/chat")
async def agent_chat(req: ChatRequest):
    try:
        return cooper_agent.chat(req.board_id, req.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent error: {str(e)}")
