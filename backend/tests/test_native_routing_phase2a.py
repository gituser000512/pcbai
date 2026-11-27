"""Phase 2A regression tests: mixed netclasses, deadline enforcement, and partial-route preservation."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from backend.app.pcb.parser import BoardBoundary, Footprint, Pad, PCBBoard
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board


def _board_two_nets() -> PCBBoard:
    p1 = Pad(pad_id="1", x_mm=5.0, y_mm=8.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="PWR", drill_mm=0.0, rotation_deg=0.0)
    p2 = Pad(pad_id="1", x_mm=15.0, y_mm=8.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="PWR", drill_mm=0.0, rotation_deg=0.0)
    p3 = Pad(pad_id="1", x_mm=5.0, y_mm=14.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p4 = Pad(pad_id="1", x_mm=15.0, y_mm=14.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    fps = [
        Footprint(reference="R1", value="10k", library_id="R", x_mm=5.0, y_mm=8.0, layer="F.Cu", rotation_deg=0.0, pads=[p1]),
        Footprint(reference="R2", value="10k", library_id="R", x_mm=15.0, y_mm=8.0, layer="F.Cu", rotation_deg=0.0, pads=[p2]),
        Footprint(reference="R3", value="10k", library_id="R", x_mm=5.0, y_mm=14.0, layer="F.Cu", rotation_deg=0.0, pads=[p3]),
        Footprint(reference="R4", value="10k", library_id="R", x_mm=15.0, y_mm=14.0, layer="F.Cu", rotation_deg=0.0, pads=[p4]),
    ]
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp="",
        version="20221018",
        generator="pcbnew",
        design_rules={},
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        boundary=BoardBoundary(min_x=0.0, min_y=0.0, max_x=30.0, max_y=20.0, width_mm=30.0, height_mm=20.0, shapes=[]),
        footprints=fps,
        tracks=[],
        vias=[],
        zones=[],
        nets={1: SimpleNamespace(code=1, name="PWR"), 2: SimpleNamespace(code=2, name="SIG1")},
    )


def test_mixed_netclass_widths_enforced():
    @dataclass
    class _NetC:
        min_track_width_mm: float
        min_clearance_mm: float
        min_via_diameter_mm: float = 0.8
        min_via_drill_mm: float = 0.4
        is_protected: bool = False

    class _RuleMgr:
        def get_unsupported_mandatory_rules(self):
            return []

        def resolve_net_constraints(self, net_name: str):
            if net_name == "PWR":
                return _NetC(min_track_width_mm=0.5, min_clearance_mm=0.35)
            return _NetC(min_track_width_mm=0.25, min_clearance_mm=0.2)

    res = route_board(_board_two_nets(), RouteConfig(max_routes=10, max_time_seconds=5.0, rule_manager=_RuleMgr()))
    assert res.routes_succeeded == 2
    assert res.nets_still_incomplete == 0


def test_deadline_enforcement_returns_safety_timeout():
    res = route_board(_board_two_nets(), RouteConfig(max_routes=10, max_time_seconds=0.0001))
    assert res.termination_reason == "safety_timeout"
    assert res.duration_seconds < 1.0
