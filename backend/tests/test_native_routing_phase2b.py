"""Phase 2B regression tests: congestion-aware routing, protected nets, determinism, and full-board DRC."""
from __future__ import annotations

from types import SimpleNamespace

from backend.app.pcb.parser import BoardBoundary, Footprint, Pad, PCBBoard
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.pathfinder import find_path
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.router import route_board


def _board_two_nets() -> PCBBoard:
    p1 = Pad(pad_id="1", x_mm=5.0, y_mm=8.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p2 = Pad(pad_id="1", x_mm=15.0, y_mm=8.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p3 = Pad(pad_id="1", x_mm=5.0, y_mm=14.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="PROT", drill_mm=0.0, rotation_deg=0.0)
    p4 = Pad(pad_id="1", x_mm=15.0, y_mm=14.0, width_mm=1.0, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="PROT", drill_mm=0.0, rotation_deg=0.0)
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
        nets={1: SimpleNamespace(code=1, name="SIG1"), 2: SimpleNamespace(code=2, name="PROT")},
    )


def test_congestion_history_cost_steers_path():
    grid = RoutingGrid(0.0, 0.0, 20.0, 20.0, res_mm=1.0, layers=["F.Cu"])
    # Penalize y=10 straight line heavily
    history = {(0, x, 10): 50.0 for x in range(6, 15)}
    path = find_path(grid, 5.0, 10.0, ["F.Cu"], 15.0, 10.0, ["F.Cu"], net_code=1, history_cost=history)
    assert path is not None
    assert any(gy != 10 for _, _, gy in path)


def test_protected_net_preserved_and_deterministic():
    b = _board_two_nets()
    cfg = RouteConfig(max_routes=10, max_time_seconds=5.0, protected_net_names=["PROT"])
    r1 = route_board(b, cfg)
    r2 = route_board(b, cfg)
    assert r1.routes_succeeded == 1
    assert r1.tracks_generated == r2.tracks_generated
    assert r1.nets_still_incomplete == 1  # PROT untouched


def test_full_board_internal_drc_clean():
    b = _board_two_nets()
    res = route_board(b, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert res.routes_succeeded == 2
    assert len(res.validation_errors) == 0
