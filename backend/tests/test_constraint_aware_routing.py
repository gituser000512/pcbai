"""Phase 6 tests: Constraint-aware routing, protected nets, and mandatory rejection."""
from __future__ import annotations

from pathlib import Path

from app.pcb.parser import PCBParser
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.router import route_board
from app.rules.manager import EngineeringRule, RuleManager


REPO_ROOT = Path(__file__).resolve().parents[2]
SIMPLE_BOARD = REPO_ROOT / "data" / "samples" / "simple_routing_board.kicad_pcb"


def test_unsupported_mandatory_constraint_is_rejected():
    board = PCBParser.from_file(SIMPLE_BOARD)
    mgr = RuleManager()
    mgr.add_rule(
        EngineeringRule(
            rule_id="MAND-DIFF-001",
            category="differential_pair",
            description="Mandatory differential pair skew",
            source_type="user",
            threshold=0.1,
            unit="mm",
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
        )
    )
    res = route_board(board, RouteConfig(rule_manager=mgr, max_routes=5))
    assert res.termination_reason == "unsupported_mandatory_constraint"
    assert res.routes_attempted == 0
    assert any("MAND-DIFF-001" in e for e in res.validation_errors)


def test_protected_net_is_never_routed():
    board = PCBParser.from_file(SIMPLE_BOARD)
    mgr = RuleManager()
    # Protect all nets on the board via RuleManager
    for net_obj in board.nets.values():
        net_name = getattr(net_obj, "name", str(net_obj))
        if net_name:
            mgr.add_rule(
                EngineeringRule(
                    rule_id=f"PROT-{net_name}",
                    category="protected_net",
                    description=f"Protect {net_name}",
                    source_type="user",
                    target_nets=[net_name],
                    approval_status="APPROVED",
                    enforcement_status="MANDATORY",
                )
            )
    res = route_board(board, RouteConfig(rule_manager=mgr, max_routes=10))
    assert res.routes_attempted == 0
    assert res.tracks_generated == 0
