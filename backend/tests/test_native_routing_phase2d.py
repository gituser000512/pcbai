"""Phase 2D regression tests: 0.125mm local fine-grid escape, impossible channels, budget fairness."""
from __future__ import annotations

from types import SimpleNamespace

from backend.app.pcb.parser import BoardBoundary, Footprint, Pad, PCBBoard
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.pad_escape import _local_fine_escape
from backend.app.pcb.routing.router import route_board


def _make_board(fps: list[Footprint]) -> PCBBoard:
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
        nets={1: SimpleNamespace(code=1, name="SIG1"), 2: SimpleNamespace(code=2, name="SIG2")},
    )


def test_local_fine_grid_escape_finds_channel():
    p1 = Pad(pad_id="1", x_mm=5.12, y_mm=10.13, width_mm=0.5, height_mm=0.4, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    b = _make_board([Footprint(reference="U1", value="IC", library_id="IC", x_mm=5.12, y_mm=10.13, layer="F.Cu", rotation_deg=0.0, pads=[p1])])
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    res = _local_fine_escape(b, grid, p1, net_code=1, pad_layers=["F.Cu"], trace_width_mm=0.25, clearance_mm=0.2, edge_clearance_mm=0.3)
    assert len(res) >= 1


def test_physically_impossible_narrow_channel_rejected():
    # Two adjacent pads with 0.1mm gap (cannot fit 0.25mm trace + 0.2mm clearance on both sides)
    p1 = Pad(pad_id="1", x_mm=5.0, y_mm=10.0, width_mm=0.8, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p_blk1 = Pad(pad_id="2", x_mm=6.0, y_mm=9.6, width_mm=0.8, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="SIG2", drill_mm=0.0, rotation_deg=0.0)
    p_blk2 = Pad(pad_id="3", x_mm=6.0, y_mm=10.4, width_mm=0.8, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="SIG2", drill_mm=0.0, rotation_deg=0.0)
    b = _make_board([Footprint(reference="U1", value="IC", library_id="IC", x_mm=5.5, y_mm=10.0, layer="F.Cu", rotation_deg=0.0, pads=[p1, p_blk1, p_blk2])])
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    # Channel between p_blk1 and p_blk2 is 0.2mm, which is < 0.25 + 2*0.2 = 0.65mm
    res = _local_fine_escape(b, grid, p1, net_code=1, pad_layers=["F.Cu"], trace_width_mm=0.25, clearance_mm=0.2, edge_clearance_mm=0.3)
    for c in res:
        assert all(t.x2_mm <= 5.5 for t in c.tracks)


def test_local_fine_escape_preserves_generated_vias():
    p1 = Pad(pad_id="1", x_mm=5.12, y_mm=10.13, width_mm=0.6, height_mm=0.4, shape="rect", pad_type="smd", layers=["F.Cu", "B.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    b = _make_board([Footprint(reference="U1", value="IC", library_id="IC", x_mm=5.12, y_mm=10.13, layer="F.Cu", rotation_deg=0.0, pads=[p1])])
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    res = _local_fine_escape(b, grid, p1, net_code=1, pad_layers=["F.Cu", "B.Cu"], max_candidates=8)
    assert res
    for candidate in res:
        if len({track.layer for track in candidate.tracks}) > 1:
            assert candidate.vias


def test_work_budget_fairness_and_determinism():
    p1 = Pad(pad_id="1", x_mm=5.0, y_mm=5.0, width_mm=0.8, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p2 = Pad(pad_id="1", x_mm=15.0, y_mm=5.0, width_mm=0.8, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    b = _make_board([
        Footprint(reference="R1", value="10k", library_id="R", x_mm=5.0, y_mm=5.0, layer="F.Cu", rotation_deg=0.0, pads=[p1]),
        Footprint(reference="R2", value="10k", library_id="R", x_mm=15.0, y_mm=5.0, layer="F.Cu", rotation_deg=0.0, pads=[p2]),
    ])
    r1 = route_board(b, RouteConfig(max_routes=10, max_time_seconds=5.0))
    r2 = route_board(b, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert r1.routes_succeeded == 1
    assert r1.tracks_generated == r2.tracks_generated
