"""STMicroelectronics STM32 Reference Device Profile (proves manufacturer independence)."""
from __future__ import annotations

import re
from typing import List

from app.models.upem import UnifiedComponent, UnifiedPCBModel
from app.profiles.registry import DeviceProfile, DeviceValidationFinding

_STM32_RE = re.compile(r"STM32[FGHLMUW]\d", re.IGNORECASE)


class STM32GenericProfile(DeviceProfile):
    """Reference engineering profile for STMicroelectronics STM32 MCUs."""

    manufacturer = "STMicroelectronics"
    device_family = "STM32"
    version = "1.0"

    def matches(self, component: UnifiedComponent) -> bool:
        text = f"{component.mpn or ''} {component.value} {component.footprint}"
        return bool(_STM32_RE.search(text))

    def validate(self, upem: UnifiedPCBModel, component: UnifiedComponent) -> List[DeviceValidationFinding]:
        power_nets = [n for n in upem.nets if n.functional_group == "power"]
        return [
            DeviceValidationFinding(
                rule_id="STM32-PWR-001",
                severity="info" if power_nets else "warning",
                status="PASS" if power_nets else "NOT_EVALUATED",
                manufacturer=self.manufacturer,
                device_family=self.device_family,
                target=component.refdes,
                expected=">= 1 classified power net",
                measured=f"{len(power_nets)} power nets",
                source_document="AN4488 / STM32 Hardware Getting Started",
                message="Power domain nets identified" if power_nets else "No power nets classified",
            )
        ]
