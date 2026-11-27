"""Phase 1 regression tests for the native deterministic PCB routing engine."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Optional

from backend.app.pcb.connectivity import analyze_board_connectivity
from backend.app.pcb.parser import (
    BoardBoundary,
    Footprint,
    Pad,
    PCBBoard,
    PCBParser,
    TrackSegment,
    Via,
)
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board
from backend.app.pcb.routing.validator import validate_route


def _make_board(
    footprints: list[Footprint],
    tracks: Optional[list[TrackSegment]] = None,
    vias: Optional[list[Via]] = None,
    zones: Optional[list] = None,
    layers: Optional[list[str]] = None,
    shapes: Optional[list[dict]] = None,
) -> PCBBoard:
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp="",
        version="20221018",
        generator="pcbnew",
        design_rules={},
        layers=[{"name": l, "type": "signal"} for l in (layers or ["F.Cu", "B.Cu"])],
        boundary=BoardBoundary(min_x=0.0, min_y=0.0, max_x=30.0, max_y=20.0, width_mm=30.0, height_mm=20.0, shapes=shapes or []),
        footprints=footprints,
        tracks=tracks or [],
        vias=vias or [],
        zones=zones or [],
        nets={1: SimpleNamespace(code=1, name="SIG1"), 2: SimpleNamespace(code=2, name="SIG2")},
    )


def _fp(reference: str, x_mm: float, y_mm: float, pads: list[Pad]) -> Footprint:
    return Footprint(reference=reference, value='10k', library_id='R', x_mm=x_mm, y_mm=y_mm, layer='F.Cu', rotation_deg=0.0, pads=pads)

def _smd_pad(pad_id: str, x: float, y: float, net_code: int, net_name: str, angle: float = 0.0) -> Pad:
    return Pad(
        pad_id=pad_id,
        x_mm=x,
        y_mm=y,
        width_mm=1.0,
        height_mm=0.6,
        shape="rect",
        pad_type="smd",
        layers=["F.Cu"],
        net_code=net_code,
        net_name=net_name,
        drill_mm=0.0,
        rotation_deg=angle,
    )


def test_simple_two_pad_net_and_export_connectivity():
    board = _make_board([
        _fp(reference="R1", x_mm=5.0, y_mm=10.0, pads=[_smd_pad("1", 5.0, 10.0, 1, "SIG1")]),
        _fp(reference="R2", x_mm=15.0, y_mm=10.0, pads=[_smd_pad("1", 15.0, 10.0, 1, "SIG1")]),
    ])
    raw = """(kicad_pcb (version 20221018) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "SIG1")
  (footprint "R_0603" (layer "F.Cu") (at 5 10)
    (pad "1" smd rect (at 0 0) (size 1.0 0.6) (layers "F.Cu") (net 1 "SIG1")))
  (footprint "R_0603" (layer "F.Cu") (at 15 10)
    (pad "1" smd rect (at 0 0) (size 1.0 0.6) (layers "F.Cu") (net 1 "SIG1")))
)"""
    res = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0), original_text=raw)
    assert res.routes_succeeded == 1
    assert res.nets_still_incomplete == 0
    assert res.output_kicad_pcb is not None
    reparsed = PCBParser.from_string(res.output_kicad_pcb)
    assert analyze_board_connectivity(reparsed)["incomplete_nets"] == 0


def test_multi_pad_net():
    board = _make_board([
        _fp(reference="U1", x_mm=5.0, y_mm=10.0, pads=[_smd_pad("1", 5.0, 10.0, 1, "SIG1")]),
        _fp(reference="U2", x_mm=12.0, y_mm=10.0, pads=[_smd_pad("1", 12.0, 10.0, 1, "SIG1")]),
        _fp(reference="U3", x_mm=20.0, y_mm=10.0, pads=[_smd_pad("1", 20.0, 10.0, 1, "SIG1")]),
    ])
    res = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert res.routes_succeeded >= 2
    assert res.nets_still_incomplete == 0


def test_rotated_pad_obstacle_marking():
    board = _make_board([
        _fp(reference="R1", x_mm=10.0, y_mm=10.0, pads=[_smd_pad("1", 10.0, 10.0, 2, "SIG2", angle=45.0)]),
    ])
    grid = RoutingGrid.from_board(board, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    gx, gy = grid.to_grid(10.0, 10.0)
    assert grid.cells[0][gx][gy] == 2
    assert not grid.is_passable(0, gx, gy, net_code=1)


def test_board_edge_clearance_enforced():
    board = _make_board([
        _fp(reference="R1", x_mm=5.0, y_mm=10.0, pads=[_smd_pad("1", 5.0, 10.0, 1, "SIG1")]),
    ])
    bad_track = TrackSegment(x1_mm=5.0, y1_mm=0.25, x2_mm=15.0, y2_mm=0.25, width_mm=0.25, layer="F.Cu", net_code=1)
    ok, err = validate_route(board, [bad_track], [], net_code=1, clearance_mm=0.2, edge_clearance_mm=0.30)
    assert not ok
    assert "edge clearance" in err.lower()


def test_internal_board_cutout_respected():
    cutout = [{"type": "gr_rect", "start": {"x": 11.0, "y": 8.0}, "end": {"x": 14.0, "y": 12.0}}]
    board = _make_board(
        [
            _fp(reference="R1", x_mm=6.0, y_mm=10.0, pads=[_smd_pad("1", 6.0, 10.0, 1, "SIG1")]),
            _fp(reference="R2", x_mm=20.0, y_mm=10.0, pads=[_smd_pad("1", 20.0, 10.0, 1, "SIG1")]),
        ],
        shapes=cutout,
    )
    res = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert res.routes_succeeded == 1
    assert res.nets_still_incomplete == 0


def test_keepout_region_respected():
    keepout = SimpleNamespace(net_code=0, net_name="", layers=["F.Cu", "B.Cu"], outline=[(11.0, 7.0), (14.0, 7.0), (14.0, 13.0), (11.0, 13.0)], is_keepout=True)
    board = _make_board(
        [
            _fp(reference="R1", x_mm=6.0, y_mm=10.0, pads=[_smd_pad("1", 6.0, 10.0, 1, "SIG1")]),
            _fp(reference="R2", x_mm=20.0, y_mm=10.0, pads=[_smd_pad("1", 20.0, 10.0, 1, "SIG1")]),
        ],
        zones=[keepout],
    )
    res = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert res.routes_succeeded == 1
    assert res.nets_still_incomplete == 0


def test_per_netclass_width_and_clearance():
    @dataclass
    class _NetC:
        min_track_width_mm: float = 0.5
        min_clearance_mm: float = 0.35
        min_via_diameter_mm: float = 0.8
        min_via_drill_mm: float = 0.4
        is_protected: bool = False

    class _RuleMgr:
        def get_unsupported_mandatory_rules(self):
            return []

        def resolve_net_constraints(self, net_name: str):
            return _NetC()

    board = _make_board([
        _fp(reference="R1", x_mm=5.0, y_mm=10.0, pads=[_smd_pad("1", 5.0, 10.0, 1, "PWR")]),
        _fp(reference="R2", x_mm=15.0, y_mm=10.0, pads=[_smd_pad("1", 15.0, 10.0, 1, "PWR")]),
    ])
    board.nets = {1: SimpleNamespace(code=1, name="PWR")}
    res = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0, rule_manager=_RuleMgr()))
    assert res.routes_succeeded == 1
    assert res.tracks_generated >= 1


def test_existing_copper_preservation_and_multilayer_via_clearance():
    existing = [TrackSegment(x1_mm=10.0, y1_mm=2.0, x2_mm=10.0, y2_mm=18.0, width_mm=0.25, layer="In1.Cu", net_code=2)]
    board = _make_board(
        [
            _fp(reference="R1", x_mm=5.0, y_mm=10.0, pads=[_smd_pad("1", 5.0, 10.0, 1, "SIG1")]),
            _fp(reference="R2", x_mm=15.0, y_mm=10.0, pads=[_smd_pad("1", 15.0, 10.0, 1, "SIG1")]),
        ],
        tracks=existing,
        layers=["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
    )
    # Via at (10.0, 10.0) on net 1 must be rejected because through-via hits In1.Cu track on net 2
    ok, err = validate_route(board, [], [Via(x_mm=10.0, y_mm=10.0, size_mm=0.6, drill_mm=0.3, layers=("F.Cu", "B.Cu"), net_code=1)], net_code=1)
    assert not ok
    assert "short circuit" in err.lower() or "clearance" in err.lower()


def test_impossible_routing_and_timeout_handling():
    # Completely boxed in by keepout
    keepout = SimpleNamespace(net_code=0, net_name="", layers=["F.Cu", "B.Cu"], outline=[(8.0, 0.0), (12.0, 0.0), (12.0, 20.0), (8.0, 20.0)], is_keepout=True)
    board = _make_board(
        [
            _fp(reference="R1", x_mm=5.0, y_mm=10.0, pads=[_smd_pad("1", 5.0, 10.0, 1, "SIG1")]),
            _fp(reference="R2", x_mm=15.0, y_mm=10.0, pads=[_smd_pad("1", 15.0, 10.0, 1, "SIG1")]),
        ],
        zones=[keepout],
    )
    res_imp = route_board(board, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert res_imp.routes_failed == 1
    assert res_imp.tracks_generated == 0

    res_to = route_board(board, RouteConfig(max_routes=10, max_time_seconds=0.0))
    assert res_to.termination_reason == "safety_timeout"
