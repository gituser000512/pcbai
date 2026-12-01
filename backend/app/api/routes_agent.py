"""
FastAPI Routes for AI Engineering Assistant (Cooper) and Multi-Stage Pipeline.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

try:
    from app.agents.cooper import CooperAgent, CooperTools
    _NATIVE_ENGINE_INFO = {
    "name": "PCBai Native Deterministic Router",
    "version": "2.4.0",
    "mode": "native-deterministic",
}
except ImportError:
    from backend.app.agents.cooper import CooperAgent, CooperTools

router = APIRouter(prefix="/api/assistant", tags=["AI Engineering Assistant"])


class ChatRequest(BaseModel):
    board_id: Optional[str] = None
    message: str = ""
    conversation_id: Optional[str] = None
    solution_id: Optional[str] = None
    approve_action_id: Optional[str] = None
    reject_action_id: Optional[str] = None


class PipelineRequest(BaseModel):
    board_id: str
    max_passes: int = 10


@router.post("/chat")
async def assistant_chat(req: ChatRequest):
    """Cooper/NEXUS conversational interface (General Engineering Mode or Project-Aware Mode)."""
    try:
        from app.agents.cooper_engine.agent import CooperOrchestrator
        from app.ai.base import AIError, ConfigurationError, ProviderError
    except ImportError:
        from backend.app.agents.cooper_engine.agent import CooperOrchestrator
        from backend.app.ai.base import AIError, ConfigurationError, ProviderError
    # Use singleton orchestrator so conversation & approval state persists across requests
    if not hasattr(assistant_chat, "_orchestrator"):
        assistant_chat._orchestrator = CooperOrchestrator()
    try:
        return assistant_chat._orchestrator.handle_chat(
            board_id=req.board_id,
            message=req.message,
            conversation_id=req.conversation_id,
            solution_id=req.solution_id,
            approve_action_id=req.approve_action_id,
            reject_action_id=req.reject_action_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (ConfigurationError, AIError):
        return assistant_chat._orchestrator.handle_deterministic_fallback(
            board_id=req.board_id,
            message=req.message,
            conversation_id=req.conversation_id,
            solution_id=req.solution_id,
        )


@router.post("/pipeline")
async def execute_autonomous_pipeline(req: PipelineRequest):
    """Trigger the complete 6-stage engineering pipeline: ANALYZE -> PLAN -> EXECUTE -> EVALUATE -> REFINE -> REPORT."""
    if not req.board_id:
        raise HTTPException(status_code=400, detail="board_id is required.")
    res = CooperAgent.execute_pipeline(board_id=req.board_id, max_passes=req.max_passes)
    return res


@router.get("/tools")
async def list_agent_tools():
    """List all verified engineering tools supported by Cooper."""
    return {
        "agent": "Cooper AI Engineering Assistant",
        "tools": CooperAgent.TOOL_DEFINITIONS,
        "engine_info": _NATIVE_ENGINE_INFO,
    }
