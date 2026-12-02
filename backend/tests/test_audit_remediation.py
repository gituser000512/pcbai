"""Comprehensive regression tests verifying every fix in REMEDIATION_TRACKER.md."""
from __future__ import annotations

import io
import json
import pathlib
import subprocess
import sys
import zipfile
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.agents.cooper import CooperTools
from app.agents.cooper_engine.agent import CooperOrchestrator
from app.ai.base import ConfigurationError
from app.main import app
from app.pcb.autofix import AutoFixEngine
from app.pcb.drc import DRCEngine, DRCReport, DRCViolation, run_kicad_cli_drc
from app.pcb.parser import PCBParser
from app.pcb.routing.grid import RoutingGrid
from app.pcb.routing.models import RouteConfig, RouteResult
from app.pcb.routing.multi_seed import (
    _assess_candidate_safety,
    build_multi_seed_configs,
    run_multi_seed_optimization,
)
from app.pcb.routing.router import route_board
from app.pcb.routing.validator import validate_route

client = TestClient(app)


_CUSTOM_LAYER_PCB = """(kicad_pcb (version 20231120) (generator pcbnew)
  (general (thickness 1.6))
  (layers
    (0 "L1_Sig" signal)
    (31 "L2_Sig" signal)
    (44 "Edge.Cuts" user)
  )
  (net 0 "")
  (net 1 "SIG_A")
  (net 2 "SIG_B")
  (gr_rect (start 0 0) (end 24 18) (layer "Edge.Cuts") (width 0.1))
  (footprint "R_0603" (layer "L1_Sig") (at 4 9)
    (property "Reference" "R1")
    (pad "1" smd rect (at 0 0) (size 1.0 0.8) (layers "L1_Sig") (net 1 "SIG_A")))
  (footprint "R_0603" (layer "L1_Sig") (at 20 9)
    (property "Reference" "R2")
    (pad "1" smd rect (at 0 0) (size 1.0 0.8) (layers "L1_Sig") (net 1 "SIG_A")))
  (footprint "R_0603" (layer "L1_Sig") (at 12 4)
    (property "Reference" "R3")
    (pad "1" smd rect (at 0 0) (size 1.0 0.8) (layers "L1_Sig") (net 2 "SIG_B")))
  (footprint "R_0603" (layer "L1_Sig") (at 12 14)
    (property "Reference" "R4")
    (pad "1" smd rect (at 0 0) (size 1.0 0.8) (layers "L1_Sig") (net 2 "SIG_B")))
)"""


def test_rem002_upload_path_traversal_rejected_and_dimensions_returned():
    r_bad = client.post(
        "/api/pcb/upload",
        files={"file": ("../../traversal_evil.kicad_pcb", _CUSTOM_LAYER_PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert r_bad.status_code == 400
    assert "traversal" in r_bad.json()["detail"].lower()

    r_ok = client.post(
        "/api/pcb/upload",
        files={"file": ("clean_custom.kicad_pcb", _CUSTOM_LAYER_PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["dimensions"]["width_mm"] == 24.0
    assert data["dimensions"]["height_mm"] == 18.0
    assert "L1_Sig" in data["layers"]

    # REM-005: Uploaded board appears immediately in GET /api/pcb
    r_list = client.get("/api/pcb")
    assert r_list.status_code == 200
    ids = {b.get("board_id") or b.get("id") for b in r_list.json()}
    assert data["board_id"] in ids


def test_rem003_safety_first_winner_selection_and_no_safe_revision():
    base_drc = DRCReport(0, 0, 0, 2, 0, 0, 0, [], [], 0.0)
    unsafe_cand_drc = DRCReport(4, 4, 0, 0, 0, 4, 0, [], [], 100.0)
    safe_cand_drc = DRCReport(0, 0, 0, 1, 0, 0, 0, [], [], 50.0)
    dummy_res = RouteResult(1, 1, 0, 1, 0, 1, 0, {}, {})

    is_safe_u, n_shorts_u, _, reasons_u = _assess_candidate_safety(unsafe_cand_drc, base_drc, dummy_res)
    is_safe_s, n_shorts_s, _, reasons_s = _assess_candidate_safety(safe_cand_drc, base_drc, dummy_res)
    assert is_safe_u is False
    assert n_shorts_u == 4
    assert len(reasons_u) >= 1
    assert is_safe_s is True
    assert n_shorts_s == 0
    assert reasons_s == []

    # Full run where all candidates return new shorts -> NO_SAFE_REVISION_AVAILABLE
    board = PCBParser.from_string(_CUSTOM_LAYER_PCB, filename="custom.kicad_pcb")
    shorted_pcb = _CUSTOM_LAYER_PCB[:-1] + (
        '  (segment (start 4 9) (end 12 4) (width 0.25) (layer "L1_Sig") (net 1))\n)'
    )
    fake_bad_res = RouteResult(
        1, 1, 0, 1, 0, 1, 1, {}, {}, output_kicad_pcb=shorted_pcb
    )
    with patch("app.pcb.routing.multi_seed.route_board", return_value=fake_bad_res):
        ms_res = run_multi_seed_optimization(board, base_cfg=RouteConfig(), original_text=_CUSTOM_LAYER_PCB)
    assert ms_res.status == "NO_SAFE_REVISION_AVAILABLE"
    assert ms_res.winner is None
    assert "short" in (ms_res.no_safe_revision_reason or "").lower()


def test_rem004_validator_clearance_matches_drc_threshold():
    board = PCBParser.from_string(
        """(kicad_pcb (version 20231120) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (net 0 "") (net 1 "N1") (net 2 "N2")
  (gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts") (width 0.1))
  (segment (start 5 5) (end 15 5) (width 0.2) (layer "F.Cu") (net 1))
)"""
    )
    from app.pcb.parser import TrackSegment
    # Center-to-center y = 5.3995 with two 0.2mm tracks -> edge gap = 0.1995 < 0.200 - 1e-4 (0.1999)
    # Tightened tol=5e-5 must reject it BEFORE DRCEngine sees a violation
    marginal = TrackSegment(5.0, 5.3995, 15.0, 5.3995, 0.2, "F.Cu", 2, "u1")
    ok, _ = validate_route(board, [marginal], [], 2, clearance_mm=0.20, edge_clearance_mm=0.30)
    assert ok is False


def test_rem005_rem006_zip_upload_sch_persistence_and_complete_zip_export():
    pro_json = json.dumps({"board": {"design_settings": {"rules": {"min_clearance": 0.25, "min_track_width": 0.3}}}})
    sch_text = '(kicad_sch (version 20230121) (generator eeschema) (symbol (lib_id "Device:R") (at 10 10 0)) (label "SIG_A" (at 12 10 0)))'

    # 1. Reject zip-slip entry inside ZIP
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../../evil.kicad_pcb", _CUSTOM_LAYER_PCB)
    r_bad_zip = client.post(
        "/api/pcb/upload",
        files={"file": ("evil.zip", bad_buf.getvalue(), "application/zip")},
    )
    assert r_bad_zip.status_code == 400

    # 2. Valid nested ZIP archive upload
    good_buf = io.BytesIO()
    with zipfile.ZipFile(good_buf, "w") as zf:
        zf.writestr("hw/nested/custom_proj.kicad_pcb", _CUSTOM_LAYER_PCB)
        zf.writestr("hw/nested/custom_proj.kicad_pro", pro_json)
        zf.writestr("hw/nested/custom_proj.kicad_sch", sch_text)

    r_up = client.post(
        "/api/pcb/upload",
        files={"file": ("custom_proj.zip", good_buf.getvalue(), "application/zip")},
    )
    assert r_up.status_code == 200
    up_data = r_up.json()
    board_id = up_data["board_id"]
    assert up_data["has_schematic"] is True
    assert up_data["rule_source"] == "kicad_pro"

    # Schematic persisted & correlated cleanly
    sch_info = CooperTools.inspect_schematic(board_id)
    assert sch_info["available"] is True

    # Route and export complete project ZIP
    r_route = client.post(f"/api/pcb/{board_id}/route", json={"strategy": "balanced", "max_passes": 3})
    assert r_route.status_code == 200
    sol_id = r_route.json()["solution_id"]
    assert sol_id is not None

    r_zip = client.get(f"/api/solutions/{sol_id}/download-project?board_id={board_id}")
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf_out:
        names = set(zf_out.namelist())
        assert "custom_proj.kicad_pcb" in names
        assert "custom_proj.kicad_pro" in names
        assert "custom_proj.kicad_sch" in names
        assert "reports/before_after_comparison.json" in names
        assert "reports/final_drc_report.json" in names
        assert "reports/remaining_issues.json" in names


def test_rem007_rem008_custom_layers_and_5_strategy_dynamic_configs():
    board = PCBParser.from_string(_CUSTOM_LAYER_PCB, filename="custom.kicad_pcb")
    grid = RoutingGrid.from_board(board)
    assert grid.layers == ["L1_Sig", "L2_Sig"]

    res = route_board(board, config=RouteConfig(pathfinder_max_passes=3, trace_width_mm=0.2, clearance_mm=0.2), original_text=_CUSTOM_LAYER_PCB)
    assert res.nets_still_incomplete == 0
    assert res.routes_succeeded == 2
    drc = DRCEngine.check_board(PCBParser.from_string(res.output_kicad_pcb, filename="out.kicad_pcb"))
    assert drc.short_circuit_count == 0

    specs, skipped = build_multi_seed_configs(RouteConfig(), board=board)
    names = [s[0] for s in specs]
    assert names == ["balanced", "via_minimized", "adaptive_width", "horizontal_biased", "vertical_biased"]
    assert skipped == []
    # Dynamic layer bias maps onto L1_Sig / L2_Sig rather than F.Cu / B.Cu
    h_cfg = specs[3][2]
    assert h_cfg.layer_bias == {"L1_Sig": "horizontal", "L2_Sig": "vertical"}


def test_rem007_pathfinder_multipass_negotiated_ripup_and_history():
    # Construct a board where Net 2 creates a detour/channel barrier if routed poorly or Net 1 must cross:
    # Net 2 pads at (3, 10)-(21, 10) on F.Cu ONLY; Net 1 pads at (12, 3)-(12, 17) on F.Cu ONLY,
    # inside a narrow channel blocked except via rip-up/reorder or detour.
    pcb = """(kicad_pcb (version 20231120) (generator pcbnew)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (44 "Edge.Cuts" user))
  (net 0 "") (net 1 "N_SHORT") (net 2 "N_LONG")
  (gr_rect (start 0 0) (end 24 20) (layer "Edge.Cuts") (width 0.1))
  (footprint "R1" (layer "F.Cu") (at 12 8) (property "Reference" "R1") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "N_SHORT")))
  (footprint "R2" (layer "F.Cu") (at 12 12) (property "Reference" "R2") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "N_SHORT")))
  (footprint "R3" (layer "F.Cu") (at 4 10) (property "Reference" "R3") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 2 "N_LONG")))
  (footprint "R4" (layer "F.Cu") (at 20 10) (property "Reference" "R4") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 2 "N_LONG")))
)"""
    board = PCBParser.from_string(pcb, filename="pf_test.kicad_pcb")
    res = route_board(board, config=RouteConfig(allowed_layers=["F.Cu"], pathfinder_max_passes=3, enable_ripup=True), original_text=pcb)
    assert res.nets_still_incomplete == 0
    assert res.routes_succeeded == 2


def test_rem009_autofix_preview_approval_widens_tracks_and_prunes_vias():
    pcb = """(kicad_pcb (version 20231120) (generator pcbnew)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (net 0 "") (net 1 "SIG1")
  (net_class "Default" "" (clearance 0.2) (trace_width 0.25) (via_dia 0.6) (via_drill 0.3))
  (gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts") (width 0.1))
  (footprint "R1" (layer "F.Cu") (at 4 10) (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "SIG1")))
  (footprint "R2" (layer "F.Cu") (at 14 10) (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "SIG1")))
  (segment (start 4 10) (end 14 10) (width 0.10) (layer "F.Cu") (net 1) (uuid "seg-thin"))
  (via (at 9 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1) (uuid "via-redundant"))
)"""
    board = PCBParser.from_string(pcb, filename="autofix_test.kicad_pcb")

    # Preview mode must NOT mutate file/text
    prev = AutoFixEngine.apply_auto_fixes(board, pcb, preview=True)
    assert prev["fixed"] is False
    assert prev["status"] == "preview"
    action_types = {p["action_type"] for p in prev["proposed_modifications"]}
    assert "widen_underwidth_tracks" in action_types
    assert "prune_redundant_vias" in action_types

    # Approved mode fixes BOTH MIN_WIDTH and ROUTING_REDUNDANT_VIAS
    applied = AutoFixEngine.apply_auto_fixes(board, pcb, preview=False, approved=True)
    assert applied["fixed"] is True
    assert applied["after_metrics"]["drc_violation_count"] == 0
    assert applied["after_metrics"]["via_count"] == 0
    re_board = PCBParser.from_string(applied["updated_kicad_pcb"], filename="re.kicad_pcb")
    assert all(t.width_mm >= 0.25 - 1e-4 for t in re_board.tracks)
    assert len(re_board.vias) == 0


def test_rem010_version_warning_and_kicad_cli_timeout_boundary(tmp_path):
    legacy = """(kicad_pcb (version 20171130) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (net 0 "")
  (gr_rect (start 0 0) (end 10 10) (layer "Edge.Cuts") (width 0.1))
)"""
    b = PCBParser.from_string(legacy, filename="legacy.kicad_pcb")
    assert b.version_warning is not None and "20171130" in b.version_warning

    p = tmp_path / "t.kicad_pcb"
    p.write_text(legacy, encoding="utf-8")
    with patch("app.pcb.drc.detect_kicad_cli", return_value=("kicad-cli", "8.0.0")):
        with patch("app.pcb.drc.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="kicad-cli", timeout=5)):
            out = run_kicad_cli_drc(str(p), timeout_seconds=5)
            assert out["available"] is True
            assert "timed out" in out["error"].lower()


def test_rem011_nexus_branding_and_real_drc_validation():
    r_tools = client.get("/api/assistant/tools")
    assert r_tools.status_code == 200
    assert "NEXUS" in r_tools.json()["agent"]

    with patch("app.ai.service.AIService.generate", side_effect=ConfigurationError("offline")):
        r_up = client.post(
            "/api/pcb/upload",
            files={"file": ("drc_chat.kicad_pcb", _CUSTOM_LAYER_PCB.encode("utf-8"), "application/octet-stream")},
        )
        bid = r_up.json()["board_id"]
        r_chat = client.post("/api/assistant/chat", json={"board_id": bid, "message": "Run DRC check"})
        assert r_chat.status_code == 200
        body = r_chat.json()
        assert body["actual_capability"] is True
        assert "Geometric DRC Violations" in body["reply"]


def test_async_routing_emits_incremental_sse_progress_stream():
    r_up = client.post(
        "/api/pcb/upload",
        files={"file": ("stream_test.kicad_pcb", _CUSTOM_LAYER_PCB.encode("utf-8"), "application/octet-stream")},
    )
    assert r_up.status_code == 200
    bid = r_up.json()["board_id"]

    r_start = client.post(
        f"/api/pcb/{bid}/route",
        json={"strategy": "multi_seed", "multi_seed": True, "async_mode": True, "max_passes": 2},
    )
    assert r_start.status_code == 200
    start_data = r_start.json()
    job_id = start_data["job_id"]
    assert job_id.startswith("job_")
    assert start_data["progress_percentage"] == 0
    assert start_data["status"] in ("QUEUED", "ROUTING")

    events = []
    with client.stream("GET", f"/api/jobs/{job_id}/stream") as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            payload = json.loads(line[5:].strip())
            events.append(payload)
            if payload.get("status") in ("COMPLETED", "FAILED", "CANCELLED"):
                break

    assert len(events) >= 2
    progress_vals = [int(e["progress_percentage"]) for e in events]
    assert progress_vals[0] < 100
    assert progress_vals == sorted(progress_vals)
    assert progress_vals[-1] == 100
    final_ev = events[-1]
    assert final_ev["status"] == "COMPLETED"
    assert final_ev["result"]["solution_id"].startswith("sol_")
    assert len(final_ev["result"]["revisions"]) == 5

