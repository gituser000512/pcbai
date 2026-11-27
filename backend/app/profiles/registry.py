"""Generic, manufacturer-independent Device Profile Registry & Validation Plugin API."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.models.upem import UnifiedComponent, UnifiedPCBModel


ValidationStatus = Literal["PASS", "FAIL", "WARNING", "NOT_EVALUATED", "NOT_APPLICABLE"]


class DeviceValidationFinding(BaseModel):
    """Structured Level 4 device-specific validation finding."""

    rule_id: str
    level: int = 4
    severity: Literal["error", "warning", "info"] = "warning"
    status: ValidationStatus
    manufacturer: str
    device_family: str
    target: str
    expected: Optional[str] = None
    measured: Optional[str] = None
    source_document: Optional[str] = None
    page_number: Optional[int] = None
    message: str


class DeviceProfile(ABC):
    """Abstract base class for manufacturer-independent device engineering profiles."""

    manufacturer: str
    device_family: str
    version: str = "1.0"

    @abstractmethod
    def matches(self, component: UnifiedComponent) -> bool:
        """Return True if this profile applies to the given component."""

    @abstractmethod
    def validate(self, upem: UnifiedPCBModel, component: UnifiedComponent) -> List[DeviceValidationFinding]:
        """Run deterministic Level 4 checks for this component.

        Missing evidence or unsupported measurements MUST return NOT_EVALUATED, never PASS.
        """


class DeviceProfileRegistry:
    """Registry supporting multiple devices and manufacturers on a single PCB."""

    def __init__(self) -> None:
        self._profiles: List[DeviceProfile] = []

    def register(self, profile: DeviceProfile) -> None:
        self._profiles.append(profile)

    def identify_devices(self, upem: UnifiedPCBModel) -> Dict[str, Optional[DeviceProfile]]:
        result: Dict[str, Optional[DeviceProfile]] = {}
        for comp in upem.components:
            matched: Optional[DeviceProfile] = None
            for prof in self._profiles:
                if prof.matches(comp):
                    matched = prof
                    break
            result[comp.refdes] = matched
        return result

    def validate_board(self, upem: UnifiedPCBModel) -> List[DeviceValidationFinding]:
        findings: List[DeviceValidationFinding] = []
        mapping = self.identify_devices(upem)
        for comp in upem.components:
            prof = mapping.get(comp.refdes)
            if prof is None:
                continue
            findings.extend(prof.validate(upem, comp))
        return findings
