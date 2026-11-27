"""Phase 10 End-to-End Engineer Workflow acceptance test on Trackball."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app
from app.pcb.parser import PCBParser

client = TestClient(app)


def test_e2e_trackball_engineer_workflow_upload_analyze_route_export_reparse():
    tb_path = Path(__file__).resolve().parents[2] / "sample_boards" / "lambdakb__trackball-lt6c__lt6c-pcb" / "unrouted.kicad_pcb"
    assert tb_path.exists()

    # 1. Upload unrouted Trackball board
    with open(tb_path, "rb") as f:
        resp = client.post("/api/pcb/upload", files={"file": ("unrouted.kicad_pcb", f, "application/octet-stream")})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    board_id = data.get("board_id") or data.get("id") or data["board"]["id"]

    # 2. Analyze connectivity
    resp_conn = client.get(f"/api/pcb/{board_id}/connectivity")
    assert resp_conn.status_code == 200, resp_conn.text
    conn_before = resp_conn.json()
    assert conn_before["total_nets"] == 28
    assert conn_before["fully_connected_nets"] == 11

    # 3. Run deterministic routing & wait for job completion
    resp_route = client.post(f"/api/pcb/{board_id}/route", json={"strategy": "deterministic"})
    assert resp_route.status_code == 200, resp_route.text
    job_id = resp_route.json().get("job_id")
    if job_id:
        import time
        for _ in range(30):
            jr = client.get(f"/api/jobs/{job_id}")
            assert jr.status_code == 200
            if jr.json().get("status") in ("completed", "failed"):
                break
            time.sleep(0.2)

    # 4. List solutions / revisions
    resp_sols = client.get(f"/api/pcb/{board_id}/solutions")
    assert resp_sols.status_code == 200, resp_sols.text
    sols = resp_sols.json().get("solutions", resp_sols.json())
    assert len(sols) >= 1
    sol_id = sols[0].get("solution_id") or sols[0]["id"]

    # 5. Export resulting .kicad_pcb
    resp_dl = client.get(f"/api/solutions/{sol_id}/download")
    assert resp_dl.status_code == 200, resp_dl.text
    exported_text = resp_dl.text
    assert "(segment" in exported_text

    # 6. Re-parse exported .kicad_pcb
    reparsed = PCBParser.from_string(exported_text)
    assert len(reparsed.tracks) > 0
