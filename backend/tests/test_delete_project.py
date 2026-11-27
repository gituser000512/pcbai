"""Tests for DELETE /api/pcb/{board_id} project deletion."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.services.storage import StorageService


client = TestClient(app)


def test_delete_project_by_id_and_preserve_others():
    r1 = client.post("/api/pcb/samples/simple_routing_board.kicad_pcb/load")
    r2 = client.post("/api/pcb/samples/simple_routing_board.kicad_pcb/load")
    assert r1.status_code == 200 and r2.status_code == 200
    b1 = r1.json()["board"]["id"]
    b2 = r2.json()["board"]["id"]

    try:
        r_del = client.delete(f"/api/pcb/{b1}")
        assert r_del.status_code == 200
        assert r_del.json()["board_id"] == b1
        assert StorageService.get_board_path(b1) is None
        # Second project with identical filename remains intact
        assert StorageService.get_board_path(b2) is not None
        # Deleting again returns 404
        assert client.delete(f"/api/pcb/{b1}").status_code == 404
        # Path traversal rejected
        assert client.delete("/api/pcb/..%2F..%2Fetc").status_code in (400, 404, 405)
    finally:
        b2_dir = StorageService.get_board_dir(b2)
        if b2_dir and b2_dir.exists():
            import shutil
            shutil.rmtree(b2_dir, ignore_errors=True)
