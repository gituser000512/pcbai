"""Phase 7 tests: Multi-vendor Device Profile Registry & Level 4 Validation."""
from __future__ import annotations

from app.models.upem import UnifiedComponent, UnifiedNet, UnifiedPCBModel
from app.profiles.automotive.aurix_tc375 import AurixTC375Profile
from app.profiles.automotive.stm32_generic import STM32GenericProfile
from app.profiles.registry import DeviceProfileRegistry


def test_multi_vendor_profiles_on_single_pcb():
    upem = UnifiedPCBModel(
        board_id="multi_1",
        filename="multi_mcu.kicad_pcb",
        components=[
            UnifiedComponent(refdes="U1", value="SAK-TC375TP-96F300W", footprint="LQFP-176"),
            UnifiedComponent(refdes="U2", value="STM32F407VGT6", footprint="LQFP-100"),
            UnifiedComponent(refdes="U3", value="UNKNOWN_ASIC_99", footprint="QFN-32"),
        ],
        nets=[
            UnifiedNet(net_id=1, name="VCC_3V3", functional_group="power"),
            UnifiedNet(net_id=2, name="GND", functional_group="ground"),
        ],
    )

    reg = DeviceProfileRegistry()
    reg.register(AurixTC375Profile())
    reg.register(STM32GenericProfile())

    identified = reg.identify_devices(upem)
    assert identified["U1"].manufacturer == "Infineon"
    assert identified["U2"].manufacturer == "STMicroelectronics"
    assert identified["U3"] is None  # Unknown device explicitly unhandled

    findings = reg.validate_board(upem)
    assert any(f.rule_id == "TC375-PWR-001" and f.status == "PASS" for f in findings)
    assert any(f.rule_id == "TC375-CLK-001" and f.status == "NOT_EVALUATED" for f in findings)
    assert any(f.rule_id == "STM32-PWR-001" and f.status == "PASS" for f in findings)
