"""API routes for Document Intelligence, UPEM, Rule Management, and Device Profiles."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

try:
    from app.documents.extractor import extract_rule_proposals
    from app.documents.store import DocumentStore
    from app.intelligence.mapper import map_components_to_documents
    from app.models.upem import EngineeringDocumentRef, UnifiedPCBModel
    from app.pcb.parser import PCBParser
    from app.profiles.automotive.aurix_tc375 import AurixTC375Profile
    from app.profiles.automotive.stm32_generic import STM32GenericProfile
    from app.profiles.registry import DeviceProfileRegistry
    from app.rules.manager import EngineeringRule, RuleManager
    from app.services.storage import StorageService
except ImportError:
    from backend.app.documents.extractor import extract_rule_proposals
    from backend.app.documents.store import DocumentStore
    from backend.app.intelligence.mapper import map_components_to_documents
    from backend.app.models.upem import EngineeringDocumentRef, UnifiedPCBModel
    from backend.app.pcb.parser import PCBParser
    from backend.app.profiles.automotive.aurix_tc375 import AurixTC375Profile
    from backend.app.profiles.automotive.stm32_generic import STM32GenericProfile
    from backend.app.profiles.registry import DeviceProfileRegistry
    from backend.app.rules.manager import EngineeringRule, RuleManager
    from backend.app.services.storage import StorageService

router = APIRouter(prefix="/api/pcb", tags=["Documents & Rules"])


class RuleApproveRequest(BaseModel):
    mandatory: bool = True


def _rules_state_path(board_id: str) -> Path:
    d = DocumentStore._docs_dir(board_id)
    return d / "rules_state.json"


def _load_rule_manager(board_id: str) -> RuleManager:
    mgr = RuleManager()
    for doc in DocumentStore.list_documents(board_id):
        mgr.add_document_proposals(extract_rule_proposals(doc))

    state_file = _rules_state_path(board_id)
    if state_file.is_file():
        saved: Dict[str, Dict] = json.loads(state_file.read_text(encoding="utf-8"))
        existing_ids = {r.rule_id for r in mgr.list_rules()}
        for rule in mgr.list_rules():
            if rule.rule_id in saved:
                st = saved[rule.rule_id]
                rule.approval_status = st.get("approval_status", rule.approval_status)
                rule.enforcement_status = st.get("enforcement_status", rule.enforcement_status)
                rule.version = st.get("version", rule.version)
        for rid, st in saved.items():
            if rid not in existing_ids and "category" in st:
                mgr.add_rule(EngineeringRule(
                    rule_id=rid,
                    category=st["category"],
                    description=st.get("description", ""),
                    source_type=st.get("source_type", "inferred"),
                    target_nets=st.get("target_nets", []),
                    threshold=st.get("threshold"),
                    unit=st.get("unit", "mm"),
                    approval_status=st.get("approval_status", "PROPOSED"),
                    enforcement_status=st.get("enforcement_status", "ADVISORY"),
                    version=st.get("version", 1),
                ))
    return mgr


def _save_rule_state(board_id: str, mgr: RuleManager) -> None:
    state = {
        r.rule_id: {
            "category": r.category,
            "description": r.description,
            "source_type": r.source_type,
            "target_nets": r.target_nets,
            "threshold": r.threshold,
            "unit": r.unit,
            "approval_status": r.approval_status,
            "enforcement_status": r.enforcement_status,
            "version": r.version,
        }
        for r in mgr.list_rules()
    }
    _rules_state_path(board_id).write_text(json.dumps(state, indent=2), encoding="utf-8")


@router.post("/{board_id}/documents")
async def upload_document(board_id: str, file: UploadFile = File(...)):
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded document is empty")
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Document exceeds 25 MB limit")
    safe_name = Path(file.filename or "document.txt").name
    doc = DocumentStore.save_document(board_id, safe_name, content)
    proposals = extract_rule_proposals(doc)
    return {
        "document": doc.model_dump(exclude={"pages"}),
        "page_count": len(doc.pages),
        "extracted_proposals_count": len(proposals),
    }


@router.get("/{board_id}/documents")
async def list_documents(board_id: str):
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    docs = DocumentStore.list_documents(board_id)
    return {
        "board_id": board_id,
        "documents": [
            {**d.model_dump(exclude={"pages"}), "page_count": len(d.pages)}
            for d in docs
        ],
    }


@router.get("/{board_id}/upem")
async def get_upem(board_id: str):
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    board = PCBParser.from_file(board_path)
    docs = DocumentStore.list_documents(board_id)
    doc_refs = [
        EngineeringDocumentRef(
            doc_id=d.doc_id,
            filename=d.filename,
            doc_type=d.doc_type,
            revision=d.revision,
            page_count=len(d.pages),
        )
        for d in docs
    ]
    upem = UnifiedPCBModel.from_board(board_id, board, documents=doc_refs)
    upem = map_components_to_documents(upem, docs)

    reg = DeviceProfileRegistry()
    reg.register(AurixTC375Profile())
    reg.register(STM32GenericProfile())
    identified = {
        k: ({"manufacturer": v.manufacturer, "device_family": v.device_family} if v else None)
        for k, v in reg.identify_devices(upem).items()
    }
    findings = [f.model_dump() for f in reg.validate_board(upem)]
    return {
        "upem": upem.model_dump(),
        "identified_devices": identified,
        "device_findings": findings,
    }


@router.get("/{board_id}/rules")
async def list_rules(board_id: str):
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    mgr = _load_rule_manager(board_id)
    sync_error: Optional[str] = None
    try:
        from app.pcb.parser import PCBParser
        from app.api.routes_pcb import _get_or_init_setup
        from app.pcb.rule_resolution import sync_unified_rules
        b = PCBParser.from_file(board_path)
        setup_cfg = _get_or_init_setup(board_id)
        before_count = len(mgr.list_rules())
        sync_unified_rules(b, setup_cfg, mgr)
        if len(mgr.list_rules()) != before_count:
            _save_rule_state(board_id, mgr)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception("Failed to sync unified rules for board %s", board_id)
        sync_error = str(exc)
    return {
        "board_id": board_id,
        "rules": [r.model_dump() for r in mgr.list_rules()],
        "conflicts": [c.model_dump() for c in mgr.detect_conflicts()],
        "unsupported_mandatory": [r.model_dump() for r in mgr.get_unsupported_mandatory_rules()],
        "sync_error": sync_error,
    }


@router.post("/{board_id}/rules")
async def create_user_rule(board_id: str, rule: EngineeringRule):
    board_path = StorageService.get_board_path(board_id)
    if not board_path or not board_path.is_file():
        raise HTTPException(status_code=404, detail="Board not found")
    mgr = _load_rule_manager(board_id)
    rule.source_type = "user"
    rule.approval_status = "APPROVED"
    mgr.add_rule(rule)
    _save_rule_state(board_id, mgr)
    return {"rule": rule.model_dump(), "conflicts": [c.model_dump() for c in mgr.detect_conflicts()]}


@router.post("/{board_id}/rules/{rule_id}/approve")
async def approve_rule(board_id: str, rule_id: str, body: RuleApproveRequest = RuleApproveRequest()):
    mgr = _load_rule_manager(board_id)
    try:
        rule = mgr.approve_rule(rule_id, mandatory=body.mandatory)
    except KeyError:
        raise HTTPException(status_code=404, detail="Rule not found")
    _save_rule_state(board_id, mgr)
    return {"rule": rule.model_dump()}


@router.post("/{board_id}/rules/{rule_id}/reject")
async def reject_rule(board_id: str, rule_id: str):
    mgr = _load_rule_manager(board_id)
    try:
        rule = mgr.reject_rule(rule_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Rule not found")
    _save_rule_state(board_id, mgr)
    return {"rule": rule.model_dump()}
