"""Phase 5 tests: Centralized Engineering Rule and Constraint Manager."""
from __future__ import annotations

from app.documents.models import ExtractedRuleProposal
from app.rules.manager import EngineeringRule, RuleManager


def test_unapproved_document_rule_cannot_become_mandatory():
    mgr = RuleManager()
    prop = ExtractedRuleProposal(
        rule_id="DOC-001",
        category="track_width",
        description="Min trace width 0.2mm",
        threshold=0.2,
        unit="mm",
        source_document="ds.pdf",
        page_number=4,
        supporting_evidence="Min trace width 0.2 mm",
        approval_status="PROPOSED",
        enforcement_status="MANDATORY",  # attempted mandatory before approval
    )
    mgr.add_document_proposals([prop])
    stored = mgr.list_rules()[0]
    assert stored.enforcement_status == "ADVISORY"
    assert mgr.resolve_net_constraints("SIG_1").track_width_mm is None

    mgr.approve_rule("DOC-001", mandatory=True)
    assert mgr.resolve_net_constraints("SIG_1").track_width_mm == 0.2


def test_precedence_and_conflict_detection():
    mgr = RuleManager()
    mgr.add_rule(
        EngineeringRule(
            rule_id="IMP-1",
            category="clearance",
            description="Imported clearance",
            source_type="imported",
            threshold=0.15,
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
        )
    )
    mgr.add_rule(
        EngineeringRule(
            rule_id="USR-1",
            category="clearance",
            description="User override clearance",
            source_type="user",
            threshold=0.25,
            approval_status="APPROVED",
            enforcement_status="MANDATORY",
        )
    )
    conflicts = mgr.detect_conflicts()
    assert len(conflicts) == 1
    assert mgr.resolve_net_constraints("NET_A").clearance_mm == 0.25
