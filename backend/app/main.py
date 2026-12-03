"""
PCBai - Main FastAPI Application.
Serves API routes and built React frontend static assets.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
_BACKEND_ROOT = str(Path(__file__).resolve().parents[1])
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

try:
    from app.api.routes_pcb import router as pcb_router
    from app.api.routes_agent import router as agent_router
    from app.api.routes_docs import router as docs_router
    _NATIVE_ENGINE_INFO = {
    "name": "PCBai Native Deterministic Router",
    "version": "2.4.0",
    "mode": "native-deterministic",
}
    from app.services.storage import StorageService
except ImportError:
    from backend.app.api.routes_pcb import router as pcb_router
    from backend.app.api.routes_agent import router as agent_router
    from backend.app.api.routes_docs import router as docs_router
    _NATIVE_ENGINE_INFO = {
        "name": "PCBai Native Deterministic Router",
        "version": "2.4.0",
        "mode": "native-deterministic",
    }
    from backend.app.services.storage import StorageService

app = FastAPI(
    title="PCB AI API",
    description="PCB AI — The Intelligence Behind PCB Engineering. Parsing, analysis, native copper autorouting, DRC validation, and NEXUS AI agent.",
    version="1.0.0",
)

# Enable CORS for local React/Vite development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount PCB & Agent routes
app.include_router(pcb_router)
app.include_router(agent_router)
app.include_router(docs_router)


@app.get("/api/health")
async def health_check():
    return {
        "status": "online",
        "service": "PCB AI",
        "routing_engine": _NATIVE_ENGINE_INFO,
        "sample_boards": StorageService.list_samples(),
    }


# Mount frontend/dist if built, enabling single-command full-stack serving
frontend_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

if frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=str(frontend_dist / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        file_path = frontend_dist / full_path
        if file_path.exists() and file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(frontend_dist / "index.html"))
else:
    @app.get("/")
    async def root():
        return {
            "app": "PCB AI",
            "status": "online",
            "version": "1.0.0",
            "docs_url": "/docs",
            "engine": _NATIVE_ENGINE_INFO,
        }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
