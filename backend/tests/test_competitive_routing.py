"""Regression tests for selective net routing and route locking."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.pcb.parser import (
    BoardBoundary,
    DesignRules,
    Footprint,
    Net,
    PCBBoard,
    Pad,
    TrackSegment,
)
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.router import route_board


def _make_board(footprints=None, tracks=None, vias=None) -> PCBBoard:
    return PCBBoard(
        filename="synthetic.kicad_pcb",
        raw_sexp=[],
        version="20240108",
        generator="pcbnew",
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        boundary=BoardBoundary(0, 40, 0, 40, 40, 40),
        nets={
            0: Net(code=0, name=""),
            1: Net(code=1, name="SIG1"),
            2: Net(code=2, name="SIG2"),
        },
        footprints=footprints or [],
        tracks=tracks or [],
        vias=vias or [],
        design_rules=DesignRules(),
        zones=[],
    )


def _pad(ref: str, x: float, y: float, net_code: int, net_name: str) -> Footprint:
    p = Pad(
        pad_id="1",
        net_code=net_code,
        net_name=net_name,
        pad_type="smd",
        shape="rect",
        x_mm=x,
        y_mm=y,
        width_mm=1.0,
        height_mm=1.0,
        drill_mm=0.0,
        layers=["F.Cu"],
        footprint_ref=ref,
    )
    return Footprint(
        reference=ref,
        value="R",
        library_id="R",
        layer="F.Cu",
        x_mm=x,
        y_mm=y,
        rotation_deg=0.0,
        pads=[p],
    )


def test_selective_net_routing_routes_only_selected_net():
    board = _make_board(
        footprints=[
            _pad("R1", 5, 5, 1, "SIG1"),
            _pad("R2", 15, 5, 1, "SIG1"),
            _pad("R3", 5, 15, 2, "SIG2"),
            _pad("R4", 15, 15, 2, "SIG2"),
        ]
    )

    res = route_board(board, RouteConfig(selected_net_ids=[1], max_routes=10))

    assert res.routes_succeeded == 1
    assert res.tracks_generated >= 1
    assert [a.net_id for a in res.attempts] == [1]


def test_route_locking_preserves_protected_net_tracks():
    protected_track = TrackSegment(5.0, 15.0, 15.0, 15.0, 0.25, "F.Cu", 2)
    board = _make_board(
        footprints=[
            _pad("R1", 5, 5, 1, "SIG1"),
            _pad("R2", 15, 5, 1, "SIG1"),
            _pad("R3", 5, 15, 2, "SIG2"),
            _pad("R4", 15, 15, 2, "SIG2"),
        ],
        tracks=[protected_track],
    )

    res = route_board(board, RouteConfig(protected_net_names=["SIG2"], max_routes=10))

    assert res.routes_succeeded == 1
    assert res.tracks_generated >= 1
    assert [a.net_id for a in res.attempts] == [1]
    net2_tracks = [t for t in board.tracks if t.net_code == 2]
    assert net2_tracks == [protected_track]
