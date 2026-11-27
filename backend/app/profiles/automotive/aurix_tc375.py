"""Infineon AURIX TC375 Reference Device Profile (plugin, not core logic)."""
from __future__ import annotations

import re
from typing import List

from app.models.upem import UnifiedComponent, UnifiedPCBModel
from app.profiles.registry import DeviceProfile, DeviceValidationFinding

_TC375_RE = re.compile(r"(TC375|SAK-TC375|AURIX.*TC37)", re.IGNORECASE)


class AurixTC375Profile(DeviceProfile):
    """Reference engineering profile for Infineon AURIX TC375."""

    manufacturer = "Infineon"
    device_family = "AURIX TC375"
    version = "1.0"

    def matches(self, component: UnifiedComponent) -> bool:
        text = f"{component.mpn or ''} {component.value} {component.footprint}"
        return bool(_TC375_RE.search(text))

    def validate(self, upem: UnifiedPCBModel, component: UnifiedComponent) -> List[DeviceValidationFinding]:
        findings: List[DeviceValidationFinding] = []
        power_nets = [n for n in upem.nets if n.functional_group == "power"]
        clock_nets = [n for n in upem.nets if n.functional_group == "clock"]

        findings.append(
            DeviceValidationFinding(
                rule_id="TC375-PWR-001",
                severity="info" if power_nets else "warning",
                status="PASS" if power_nets else "NOT_EVALUATED",
                manufacturer=self.manufacturer,
                device_family=self.device_family,
                target=component.refdes,
                expected=">= 1 classified power net",
                measured=f"{len(power_nets)} power nets",
                source_document="AP32479 (LQFP-176 PCB Design Guidelines)",
                message="Power domain nets identified" if power_nets else "No power nets classified; cannot evaluate supply domain rules",
            )
        )
        findings.append(
            DeviceValidationFinding(
                rule_id="TC375-CLK-001",
                severity="info" if clock_nets else "warning",
                status="NOT_EVALUATED",
                manufacturer=self.manufacturer,
                device_family=self.device_family,
                target=component.refdes,
                expected="Crystal loop area & guard-ring check",
                measured="Geometry check not yet attached",
                source_document="AP32479 (LQFP-176 PCB Design Guidelines)",
                message="Oscillator loop-area measurement requires schematic/pin-level net mapping",
            )
        )
        return findings
