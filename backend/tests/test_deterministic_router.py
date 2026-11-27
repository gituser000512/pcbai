"""Automated tests for the deterministic PCB copper routing engine."""
from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.pcb.parser import (
    BoardBoundary,
    CopperZone,
    DesignRules,
    Footprint,
    Net,
    PCBBoard,
    PCBParser,
    Pad,
    TrackSegment,
    Via,
)
from app.pcb.routing.grid import RoutingGrid
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.pathfinder import find_path
from app.pcb.routing.router import route_board


def _make_board(footprints=None, tracks=None, vias=None, zones=None) -> PCBBoard:
    return PCBBoard(
        filename="synthetic.kicad_pcb",
        raw_sexp=[],
        version="20240108",
        generator="pcbnew",
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        boundary=BoardBoundary(0, 40, 0, 40, 40, 40),
        nets={0: Net(code=0, name=""), 1: Net(code=1, name="N1"), 2: Net(code=2, name="N2")},
        footprints=footprints or [],
        tracks=tracks or [],
        vias=vias or [],
        design_rules=DesignRules(),
        zones=zones or [],
    )


def _pad(ref: str, x: float, y: float, net_code: int = 1, layers=None) -> Footprint:
    p = Pad(
        pad_id="1",
        net_code=net_code,
        net_name=f"N{net_code}",
        pad_type="smd",
        shape="rect",
        x_mm=x,
        y_mm=y,
        width_mm=1.0,
        height_mm=1.0,
        drill_mm=0.0,
        layers=layers or ["F.Cu"],
        footprint_ref=ref,
    )
    return Footprint(reference=ref, value="R", library_id="R", layer="F.Cu", x_mm=x, y_mm=y, rotation_deg=0.0, pads=[p])


def test_astar_simple_path():
    board = _make_board(footprints=[_pad("R1", 5, 5, 1), _pad("R2", 15, 5, 1)])
    res = route_board(board, RouteConfig(max_routes=5))
    assert res.routes_succeeded == 1
    assert res.nets_completed == 1
    assert res.tracks_generated >= 1


def test_astar_no_path_when_blocked():
    # Wall of net 2 tracks blocking F.Cu and B.Cu
    wall = [
        TrackSegment(10, 0, 10, 40, 1.0, "F.Cu", 2),
        TrackSegment(10, 0, 10, 40, 1.0, "B.Cu", 2),
    ]
    board = _make_board(footprints=[_pad("R1", 5, 20, 1), _pad("R2", 15, 20, 1)], tracks=wall)
    res = route_board(board, RouteConfig(max_routes=5))
    assert res.routes_failed >= 1
    assert res.nets_still_incomplete == 1


def test_via_transition_between_layers():
    board = _make_board(footprints=[_pad("R1", 5, 5, 1, ["F.Cu"]), _pad("R2", 15, 5, 1, ["B.Cu"])])
    res = route_board(board, RouteConfig(max_routes=5))
    assert res.routes_succeeded == 1
    assert res.vias_generated >= 1
    assert res.nets_completed == 1


def test_same_layer_preferred_over_via():
    board = _make_board(footprints=[_pad("R1", 5, 5, 1, ["F.Cu"]), _pad("R2", 15, 5, 1, ["F.Cu"])])
    res = route_board(board, RouteConfig(max_routes=5))
    assert res.routes_succeeded == 1
    assert res.vias_generated == 0


def test_keepout_respected():
    keepout = CopperZone(
        zone_id="ko",
        net_code=0,
        net_name="",
        layers=["F.Cu", "B.Cu"],
        outline=[(9, 0), (11, 0), (11, 40), (9, 40)],
        is_keepout=True,
    )
    board = _make_board(footprints=[_pad("R1", 5, 20, 1), _pad("R2", 15, 20, 1)], zones=[keepout])
    res = route_board(board, RouteConfig(max_routes=5))
    assert res.routes_failed >= 1


def test_multi_component_net_routing():
    board = _make_board(footprints=[_pad("R1", 5, 5, 1), _pad("R2", 15, 5, 1), _pad("R3", 25, 5, 1)])
    res = route_board(board, RouteConfig(max_routes=10))
    assert res.routes_succeeded == 2
    assert res.nets_completed == 1


def test_deterministic_output():
    board = _make_board(footprints=[_pad("R1", 5, 5, 1), _pad("R2", 20, 15, 1)])
    r1 = route_board(board, RouteConfig(max_routes=5))
    r2 = route_board(board, RouteConfig(max_routes=5))
    assert r1.tracks_generated == r2.tracks_generated
    assert r1.vias_generated == r2.vias_generated


def test_real_trackball_unrouted_integration():
    p = pathlib.Path("sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb")
    text = p.read_text(encoding="utf-8", errors="replace")
    board = PCBParser.from_string(text, filename=p.name)
    res = route_board(board, RouteConfig(max_routes=10, max_time_seconds=10.0), original_text=text)
    assert res.routes_succeeded >= 1
    assert res.tracks_generated >= 1
    assert res.output_kicad_pcb is not None
    reparsed = PCBParser.from_string(res.output_kicad_pcb, filename="routed.kicad_pcb")
    assert len(reparsed.tracks) == len(board.tracks) + res.tracks_generated
