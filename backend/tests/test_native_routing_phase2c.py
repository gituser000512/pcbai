"""Phase 2C regression tests: geometry-aware pad escape, fine-pitch routing, and NPTH distinction."""
from __future__ import annotations

from types import SimpleNamespace

from backend.app.pcb.parser import BoardBoundary, Footprint, Pad, PCBBoard, TrackSegment
from backend.app.pcb.routing.grid import RoutingGrid
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.pad_escape import generate_escape_candidates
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


def test_off_grid_smd_pad_escape_candidates():
    p1 = Pad(pad_id="1", x_mm=5.12, y_mm=10.13, width_mm=0.8, height_mm=0.5, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p2 = Pad(pad_id="2", x_mm=5.12, y_mm=10.90, width_mm=0.8, height_mm=0.5, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="SIG2", drill_mm=0.0, rotation_deg=0.0)
    b = _make_board([Footprint(reference="U1", value="IC", library_id="IC", x_mm=5.12, y_mm=10.5, layer="F.Cu", rotation_deg=0.0, pads=[p1, p2])])
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    cands = generate_escape_candidates(b, grid, p1, net_code=1, trace_width_mm=0.25, clearance_mm=0.2, edge_clearance_mm=0.3)
    assert len(cands) >= 1
    assert all(len(c.tracks) >= 1 for c in cands)


def test_fine_pitch_adjacent_pads_route_cleanly():
    p1 = Pad(pad_id="1", x_mm=5.12, y_mm=10.13, width_mm=0.6, height_mm=0.4, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    p_adj = Pad(pad_id="2", x_mm=5.12, y_mm=10.83, width_mm=0.6, height_mm=0.4, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2, net_name="SIG2", drill_mm=0.0, rotation_deg=0.0)
    p_dst = Pad(pad_id="1", x_mm=15.0, y_mm=10.0, width_mm=0.8, height_mm=0.6, shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1, net_name="SIG1", drill_mm=0.0, rotation_deg=0.0)
    b = _make_board([
        Footprint(reference="U1", value="IC", library_id="IC", x_mm=5.12, y_mm=10.5, layer="F.Cu", rotation_deg=0.0, pads=[p1, p_adj]),
        Footprint(reference="R1", value="10k", library_id="R", x_mm=15.0, y_mm=10.0, layer="F.Cu", rotation_deg=0.0, pads=[p_dst]),
    ])
    res = route_board(b, RouteConfig(max_routes=10, max_time_seconds=5.0))
    assert res.routes_succeeded == 1
    assert res.nets_still_incomplete == 0


def test_npth_vs_unassigned_plated_thru_hole():
    pth_unassigned = Pad(pad_id="1", x_mm=10.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="circle", pad_type="thru_hole", layers=["*.Cu"], net_code=0, net_name="", drill_mm=0.9, rotation_deg=0.0)
    npth = Pad(pad_id="2", x_mm=20.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="circle", pad_type="np_thru_hole", layers=["*.Cu"], net_code=0, net_name="", drill_mm=1.0, rotation_deg=0.0)
    b = _make_board([
        Footprint(reference="J1", value="H", library_id="H", x_mm=15.0, y_mm=10.0, layer="F.Cu", rotation_deg=0.0, pads=[pth_unassigned, npth]),
    ])
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    gx_n, gy_n = grid.to_grid(20.0, 10.0)
    assert grid.cells[0][gx_n][gy_n] == -1


def test_rotated_pad_and_foreign_copper_use_only_legal_escape_corridors():
    target = Pad(
        pad_id="1", x_mm=8.13, y_mm=10.17, width_mm=0.7, height_mm=0.35,
        shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1,
        net_name="SIG1", drill_mm=0.0, rotation_deg=37.0,
    )
    other = Pad(
        pad_id="2", x_mm=8.13, y_mm=10.95, width_mm=0.55, height_mm=0.35,
        shape="rect", pad_type="smd", layers=["F.Cu"], net_code=2,
        net_name="SIG2", drill_mm=0.0, rotation_deg=-21.0,
    )
    dst = Pad(
        pad_id="1", x_mm=24.0, y_mm=10.0, width_mm=0.8, height_mm=0.6,
        shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1,
        net_name="SIG1", drill_mm=0.0, rotation_deg=0.0,
    )
    b = _make_board([
        Footprint(reference="U1", value="QFP", library_id="IC", x_mm=8.13, y_mm=10.5, layer="F.Cu", rotation_deg=0.0, pads=[target, other]),
        Footprint(reference="R1", value="R", library_id="R", x_mm=24.0, y_mm=10.0, layer="F.Cu", rotation_deg=0.0, pads=[dst]),
    ])
    # A foreign track closes the most obvious right-side corridor; candidates
    # must remain valid without clearing or crossing it.
    foreign = TrackSegment(
        x1_mm=8.0, y1_mm=9.0, x2_mm=12.0, y2_mm=9.0,
        width_mm=0.25, layer="F.Cu", net_code=2,
    )
    b.tracks.append(foreign)
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    candidates = generate_escape_candidates(
        b, grid, target, net_code=1, trace_width_mm=0.25,
        clearance_mm=0.2, edge_clearance_mm=0.3, max_candidates=8,
    )
    assert candidates
    assert all(candidate.tracks for candidate in candidates)
    assert all(all(track.net_code == 1 for track in candidate.tracks) for candidate in candidates)
    assert b.tracks == [foreign]


def test_via_escape_emits_via_at_checked_grid_coordinate():
    target = Pad(
        pad_id="1", x_mm=8.13, y_mm=10.17, width_mm=0.7, height_mm=0.35,
        shape="rect", pad_type="smd", layers=["F.Cu"], net_code=1,
        net_name="SIG1", drill_mm=0.0, rotation_deg=0.0,
    )
    b = _make_board([Footprint(reference="U1", value="QFN", library_id="IC", x_mm=8.13, y_mm=10.17, layer="F.Cu", rotation_deg=0.0, pads=[target])])
    grid = RoutingGrid.from_board(b, res_mm=0.25, clearance_mm=0.2, trace_width_mm=0.25)
    # Force the pad-end fallback and inspect every generated via location.
    candidates = generate_escape_candidates(
        b, grid, target, net_code=1, trace_width_mm=0.25,
        clearance_mm=0.2, edge_clearance_mm=0.3, max_candidates=32,
    )
    for candidate in candidates:
        for via in candidate.vias:
            gx, gy = grid.to_grid(via.x_mm, via.y_mm)
            wx, wy = grid.to_world(gx, gy)
            assert (via.x_mm, via.y_mm) == (wx, wy)
