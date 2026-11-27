"""Phase 8 & 9 API integration tests: documents, UPEM, rules approval, and NEXUS tools."""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.agents.cooper_engine.tool_executor import execute_tool
from app.main import app
from app.services.storage import StorageService


client = TestClient(app)


def test_docs_upem_rules_and_nexus_tools_e2e():
    r_load = client.post("/api/pcb/samples/simple_routing_board.kicad_pcb/load")
    assert r_load.status_code == 200
    board_id = r_load.json()["board"]["id"]

    try:
        # Workflow A: UPEM works with 0 documents
        r_upem_empty = client.get(f"/api/pcb/{board_id}/upem")
        assert r_upem_empty.status_code == 200
        assert r_upem_empty.json()["upem"]["documents"] == []

        # Workflow B: Upload document, extract rules, approve rule, persist
        doc_bytes = b"Hardware Design Guide\nMinimum trace width: 0.18 mm\n"
        r_up = client.post(
            f"/api/pcb/{board_id}/documents",
            files={"file": ("Guide.txt", doc_bytes, "text/plain")},
        )
        assert r_up.status_code == 200
        assert r_up.json()["extracted_proposals_count"] >= 1

        r_rules = client.get(f"/api/pcb/{board_id}/rules")
        assert r_rules.status_code == 200
        rules = r_rules.json()["rules"]
        assert len(rules) >= 1
        rule_id = rules[0]["rule_id"]
        assert rules[0]["approval_status"] == "PROPOSED"

        r_app = client.post(f"/api/pcb/{board_id}/rules/{rule_id}/approve", json={"mandatory": True})
        assert r_app.status_code == 200
        assert r_app.json()["rule"]["approval_status"] == "APPROVED"
        assert r_app.json()["rule"]["enforcement_status"] == "MANDATORY"

        # NEXUS tools
        res_search = execute_tool("search_documents", {"query": "trace width"}, board_id)
        assert len(res_search["results"]) >= 1
        res_map = execute_tool("get_component_mappings", {}, board_id)
        assert res_map["document_count"] == 1
    finally:
        b_dir = StorageService.get_board_dir(board_id)
        if b_dir and b_dir.exists():
            shutil.rmtree(b_dir, ignore_errors=True)
