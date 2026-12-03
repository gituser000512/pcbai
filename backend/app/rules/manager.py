"""Centralized Engineering Rule and Constraint Manager.

Combines:
- Imported PCB / .kicad_pro / .kicad_dru rules
- User-defined constraints
- Device-specific profile rules
- Document-derived rules (must be APPROVED before becoming mandatory)

Enforces precedence, conflict detection, approval workflow, and unsupported-constraint checks.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.documents.models import ExtractedRuleProposal


RuleSource = Literal["user", "imported", "profile", "schematic", "document", "inferred"]
ApprovalStatus = Literal["PROPOSED", "APPROVED", "REJECTED", "MODIFIED"]
EnforcementStatus = Literal["MANDATORY", "ADVISORY"]

_SOURCE_PRECEDENCE: Dict[RuleSource, int] = {
    "user": 5,
    "imported": 4,
    "profile": 3,
    "schematic": 2,
    "document": 1,
    "inferred": 0,
}


class EngineeringRule(BaseModel):
    """Unified engineering rule managed by RuleManager."""

    rule_id: str
    category: str
    description: str
    source_type: RuleSource
    target_nets: List[str] = Field(default_factory=list)  # empty => global
    threshold: Optional[float] = None
    unit: Optional[str] = None
    allowed_layers: Optional[List[str]] = None
    source_document: Optional[str] = None
    document_revision: Optional[str] = None
    page_number: Optional[int] = None
    supporting_evidence: Optional[str] = None
    approval_status: ApprovalStatus = "PROPOSED"
    enforcement_status: EnforcementStatus = "ADVISORY"
    scope: str = "global"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    version: int = 1


class RuleConflict(BaseModel):
    """Detected conflict between two active rules."""

    rule_a: str
    rule_b: str
    category: str
    target: str
    reason: str


class ResolvedNetConstraints(BaseModel):
    """Effective routing constraints resolved for a specific net."""

    net_name: str
    track_width_mm: Optional[float] = None
    clearance_mm: Optional[float] = None
    via_diameter_mm: Optional[float] = None
    via_drill_mm: Optional[float] = None
    allowed_layers: Optional[List[str]] = None
    is_protected: bool = False
    unsupported_mandatory_rules: List[str] = Field(default_factory=list)


_ROUTER_SUPPORTED_CATEGORIES = {
    "track_width",
    "clearance",
    "via_diameter",
    "via_drill",
    "allowed_layers",
    "protected_net",
}


class RuleManager:
    """Centralized rule registry with precedence, conflict detection, and approval."""

    def __init__(self) -> None:
        self._rules: Dict[str, EngineeringRule] = {}

    def add_rule(self, rule: EngineeringRule) -> None:
        # Guard: unapproved document/schematic/inferred rules cannot be MANDATORY
        if rule.source_type in ("document", "schematic", "inferred") and rule.approval_status not in ("APPROVED", "MODIFIED"):
            rule.enforcement_status = "ADVISORY"
        self._rules[rule.rule_id] = rule

    def add_document_proposals(self, proposals: List[ExtractedRuleProposal]) -> None:
        for p in proposals:
            self.add_rule(
                EngineeringRule(
                    rule_id=p.rule_id,
                    category=p.category,
                    description=p.description,
                    source_type="document",
                    target_nets=list(p.applicable_targets),
                    threshold=p.threshold,
                    unit=p.unit,
                    source_document=p.source_document,
                    document_revision=p.document_revision,
                    page_number=p.page_number,
                    supporting_evidence=p.supporting_evidence,
                    approval_status=p.approval_status,
                    enforcement_status="ADVISORY" if p.approval_status not in ("APPROVED", "MODIFIED") else p.enforcement_status,
                )
            )

    def approve_rule(self, rule_id: str, mandatory: bool = True) -> EngineeringRule:
        rule = self._rules[rule_id]
        rule.approval_status = "APPROVED"
        rule.enforcement_status = "MANDATORY" if mandatory else "ADVISORY"
        rule.version += 1
        return rule

    def reject_rule(self, rule_id: str) -> EngineeringRule:
        rule = self._rules[rule_id]
        rule.approval_status = "REJECTED"
        rule.enforcement_status = "ADVISORY"
        rule.version += 1
        return rule

    def list_rules(self) -> List[EngineeringRule]:
        return list(self._rules.values())

    def active_rules(self) -> List[EngineeringRule]:
        return [
            r
            for r in self._rules.values()
            if r.approval_status in ("APPROVED", "MODIFIED") or r.source_type in ("user", "imported")
        ]

    def detect_conflicts(self) -> List[RuleConflict]:
        conflicts: List[RuleConflict] = []
        mandatory = [r for r in self.active_rules() if r.enforcement_status == "MANDATORY" and r.threshold is not None]
        for i in range(len(mandatory)):
            for j in range(i + 1, len(mandatory)):
                ra, rb = mandatory[i], mandatory[j]
                if ra.category != rb.category:
                    continue
                targets_a = set(ra.target_nets) if ra.target_nets else {"*"}
                targets_b = set(rb.target_nets) if rb.target_nets else {"*"}
                overlap = targets_a & targets_b
                if overlap and ra.threshold != rb.threshold:
                    conflicts.append(
                        RuleConflict(
                            rule_a=ra.rule_id,
                            rule_b=rb.rule_id,
                            category=ra.category,
                            target=", ".join(sorted(overlap)),
                            reason=f"Conflicting mandatory {ra.category} thresholds: {ra.threshold} vs {rb.threshold}",
                        )
                    )
        return conflicts

    def resolve_net_constraints(self, net_name: str) -> ResolvedNetConstraints:
        res = ResolvedNetConstraints(net_name=net_name)
        applicable = [
            r
            for r in self.active_rules()
            if not r.target_nets or net_name in r.target_nets
        ]
        # Sort by precedence ascending so higher-precedence sources overwrite lower ones
        applicable.sort(key=lambda r: (_SOURCE_PRECEDENCE.get(r.source_type, 0), r.version))

        for r in applicable:
            if r.enforcement_status == "MANDATORY" and r.category not in _ROUTER_SUPPORTED_CATEGORIES:
                res.unsupported_mandatory_rules.append(f"{r.rule_id}:{r.category}")
                continue
            if r.category == "track_width" and r.threshold is not None:
                res.track_width_mm = float(r.threshold)
            elif r.category == "clearance" and r.threshold is not None:
                res.clearance_mm = float(r.threshold)
            elif r.category == "via_diameter" and r.threshold is not None:
                res.via_diameter_mm = float(r.threshold)
            elif r.category == "via_drill" and r.threshold is not None:
                res.via_drill_mm = float(r.threshold)
            elif r.category == "allowed_layers" and r.allowed_layers:
                res.allowed_layers = list(r.allowed_layers)
            elif r.category == "protected_net":
                res.is_protected = True
        return res

    def get_unsupported_mandatory_rules(self) -> List[EngineeringRule]:
        return [
            r
            for r in self.active_rules()
            if r.enforcement_status == "MANDATORY" and r.category not in _ROUTER_SUPPORTED_CATEGORIES
        ]
