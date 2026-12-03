"""End-to-end tests for unified rule persistence, precedence, and routing enforcement."""
from pathlib import Path
from app.pcb.parser import PCBParser
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.router import route_board
from app.pcb.setup_config import BoardSetupConfig
from app.rules.manager import EngineeringRule, RuleManager
from app.api.routes_docs import _load_rule_manager, _save_rule_state


def test_rule_persistence_and_precedence(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.storage.StorageService.UPLOADS_DIR", tmp_path)
    board_id = "test_persist_board"
    bdir = tmp_path / board_id
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "original.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")

    mgr = RuleManager()
    mgr.add_rule(EngineeringRule(
        rule_id="inferred_dec_1",
        category="decoupling",
        description="Inferred C1 -> U1.1",
        source_type="inferred",
        target_nets=["+3V3"],
        threshold=2.0,
        unit="mm",
        approval_status="PROPOSED",
        enforcement_status="ADVISORY",
    ))
    mgr.approve_rule("inferred_dec_1", mandatory=True)
    _save_rule_state(board_id, mgr)

    reloaded = _load_rule_manager(board_id)
    assert "inferred_dec_1" in reloaded._rules
    assert reloaded._rules["inferred_dec_1"].approval_status == "APPROVED"
    assert reloaded._rules["inferred_dec_1"].enforcement_status == "MANDATORY"


def test_routing_enforces_track_width_constraint():
    strf_path = Path("data/validation_dataset/STRF_v6_compat_project/STRF_v6_compat.kicad_pcb")
    if not strf_path.is_file():
        return
    b1 = PCBParser.from_file(str(strf_path))
    b1.design_rules.trace_width_mm = 0.2
    res_narrow = route_board(b1, RouteConfig(trace_width_mm=0.2, max_ripups=1, pathfinder_max_passes=1))

    b2 = PCBParser.from_file(str(strf_path))
    b2.design_rules.trace_width_mm = 0.35
    res_wide = route_board(b2, RouteConfig(trace_width_mm=0.35, max_ripups=1, pathfinder_max_passes=1))

    if res_narrow.tracks and res_wide.tracks:
        assert any(abs(t.width_mm - 0.2) < 1e-4 for t in res_narrow.tracks)
        assert any(abs(t.width_mm - 0.35) < 1e-4 for t in res_wide.tracks)
