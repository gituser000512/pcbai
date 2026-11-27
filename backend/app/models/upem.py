"""Unified PCB Engineering Model (UPEM).

Manufacturer-independent, device-independent internal representation connecting:
- PCB geometry, components (MPN, package, pins), nets, functional groups, stackup
- Optional engineering documents, component-to-document mappings, rules, findings, revisions

Works identically with 0 documents (Workflow A) or N documents (Workflow B).
Unknown components, ambiguous mappings, and missing specs are represented explicitly.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


MappingStatus = Literal["MAPPED", "UNMAPPED", "AMBIGUOUS"]
FunctionalNetGroup = Literal[
    "power",
    "ground",
    "clock",
    "reset",
    "communication",
    "debug",
    "analog",
    "signal",
    "unclassified",
]


class UnifiedComponent(BaseModel):
    """Normalized component representation extracted from PCBBoard."""

    refdes: str
    value: str = ""
    footprint: str = ""
    package: str = ""
    mpn: Optional[str] = None
    manufacturer: Optional[str] = None
    pad_count: int = 0
    x_mm: float = 0.0
    y_mm: float = 0.0
    layer: str = "F.Cu"
    mapping_status: MappingStatus = "UNMAPPED"


class UnifiedNet(BaseModel):
    """Normalized electrical net with optional netclass and functional group."""

    net_id: int
    name: str
    net_class: str = "Default"
    functional_group: FunctionalNetGroup = "unclassified"
    pad_count: int = 0
    is_protected: bool = False


class EngineeringDocumentRef(BaseModel):
    """Reference to an optional supporting engineering document."""

    doc_id: str
    filename: str
    doc_type: str = "unknown"
    revision: Optional[str] = None
    page_count: int = 0


class ComponentDocMapping(BaseModel):
    """Explicit mapping between a PCB component and a supporting document."""

    refdes: str
    doc_id: Optional[str] = None
    status: MappingStatus = "UNMAPPED"
    confidence: float = 0.0
    reason: str = ""


class EngineeringRuleRef(BaseModel):
    """Reference to an engineering rule (user, imported, profile, or document-derived)."""

    rule_id: str
    category: str
    description: str
    source_type: Literal["imported", "user", "profile", "document"] = "imported"
    enforcement_status: Literal["MANDATORY", "ADVISORY"] = "ADVISORY"
    approval_status: Literal["PROPOSED", "APPROVED", "REJECTED", "MODIFIED"] = "PROPOSED"


class ValidationFindingRef(BaseModel):
    """Reference to a layered validation finding."""

    rule_id: str
    level: int
    status: Literal["PASS", "FAIL", "WARNING", "NOT_EVALUATED", "NOT_APPLICABLE"]
    target: str
    message: str


_GROUND_RE = re.compile(r"(^|[^A-Z0-9])(GND|VSS|AGND|DGND|PGND|VSSM)([^A-Z0-9]|$)", re.IGNORECASE)
_POWER_RE = re.compile(r"(^|[^A-Z0-9])(VCC|VDD|VDDP|VEXT|VBAT|VBUS|3V3|5V|12V|1V8|1V25)([^A-Z0-9]|$)", re.IGNORECASE)
_CLOCK_RE = re.compile(r"(CLK|XTAL|OSC|HSE|LSE|MCO)", re.IGNORECASE)
_RESET_RE = re.compile(r"(RST|RESET|PORST|NRST|ESR\d)", re.IGNORECASE)
_COMM_RE = re.compile(r"(CAN|LIN|UART|USART|SPI|I2C|SDA|SCL|MOSI|MISO|SCK|ETH|USB|TXD|RXD)", re.IGNORECASE)
_DEBUG_RE = re.compile(r"(SWD|JTAG|DAP|TMS|TCK|TDI|TDO|SWDIO|SWCLK)", re.IGNORECASE)


def classify_net_group(net_name: str) -> FunctionalNetGroup:
    """Heuristically classify a net into a manufacturer-independent functional group."""
    if not net_name:
        return "unclassified"
    if _GROUND_RE.search(net_name):
        return "ground"
    if _POWER_RE.search(net_name):
        return "power"
    if _CLOCK_RE.search(net_name):
        return "clock"
    if _RESET_RE.search(net_name):
        return "reset"
    if _DEBUG_RE.search(net_name):
        return "debug"
    if _COMM_RE.search(net_name):
        return "communication"
    return "signal"


def _extract_package(footprint: str) -> str:
    if not footprint:
        return ""
    part = footprint.split(":")[-1]
    return part.strip()


class UnifiedPCBModel(BaseModel):
    """Unified PCB Engineering Model (UPEM) for both PCB-only and Document-Aware workflows."""

    board_id: str
    filename: str
    copper_layers: List[str] = Field(default_factory=list)
    components: List[UnifiedComponent] = Field(default_factory=list)
    nets: List[UnifiedNet] = Field(default_factory=list)
    documents: List[EngineeringDocumentRef] = Field(default_factory=list)
    component_mappings: List[ComponentDocMapping] = Field(default_factory=list)
    rules: List[EngineeringRuleRef] = Field(default_factory=list)
    findings: List[ValidationFindingRef] = Field(default_factory=list)
    revisions: List[str] = Field(default_factory=list)

    @classmethod
    def from_board(
        cls,
        board_id: str,
        board: Any,
        setup_config: Optional[Any] = None,
        documents: Optional[List[EngineeringDocumentRef]] = None,
    ) -> "UnifiedPCBModel":
        """Build a UnifiedPCBModel from a parsed PCBBoard and optional setup/documents."""
        copper_layers = list(getattr(board, "copper_layers", []) or [])
        net_assignments = getattr(setup_config, "net_assignments", {}) if setup_config else {}

        components: List[UnifiedComponent] = []
        mappings: List[ComponentDocMapping] = []
        for fp in getattr(board, "footprints", []):
            ref = getattr(fp, "reference", "")
            val = getattr(fp, "value", "")
            fp_name = getattr(fp, "footprint_name", "") or getattr(fp, "footprint", "")
            pads = getattr(fp, "pads", [])
            components.append(
                UnifiedComponent(
                    refdes=ref,
                    value=val,
                    footprint=fp_name,
                    package=_extract_package(fp_name),
                    pad_count=len(pads),
                    x_mm=float(getattr(fp, "x_mm", 0.0)),
                    y_mm=float(getattr(fp, "y_mm", 0.0)),
                    layer=getattr(fp, "layer", "F.Cu"),
                    mapping_status="UNMAPPED",
                )
            )
            mappings.append(
                ComponentDocMapping(
                    refdes=ref,
                    doc_id=None,
                    status="UNMAPPED",
                    confidence=0.0,
                    reason="No matching engineering document attached",
                )
            )

        nets: List[UnifiedNet] = []
        for net_id, net_name in (getattr(board, "nets", {}) or {}).items():
            if net_id == 0 and not net_name:
                continue
            nets.append(
                UnifiedNet(
                    net_id=int(net_id),
                    name=str(net_name),
                    net_class=net_assignments.get(str(net_name), "Default"),
                    functional_group=classify_net_group(str(net_name)),
                )
            )

        return cls(
            board_id=board_id,
            filename=getattr(board, "filename", ""),
            copper_layers=copper_layers,
            components=components,
            nets=nets,
            documents=list(documents or []),
            component_mappings=mappings,
        )
