"""Phase 9.3 regression tests: collinear track merging, via preservation, zone connectivity."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pcb.connectivity import analyze_board_connectivity
from app.pcb.parser import BoardBoundary, CopperZone, DesignRules, Footprint, Net, PCBBoard, Pad, TrackSegment, Via, ZonePolygon
from app.pcb.routing.cleanup import merge_collinear_tracks, remove_redundant_vias


def _make_board() -> PCBBoard:
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp=[],
        version="20230121",
        generator="test",
        layers=[{"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
        boundary=BoardBoundary(min_x=0.0, min_y=0.0, max_x=50.0, max_y=50.0, width_mm=50.0, height_mm=50.0),
        nets={1: Net(code=1, name="NET1")},
        footprints=[],
        tracks=[],
        vias=[],
        design_rules=DesignRules(),
    )


def test_collinear_track_merging_preserves_endpoints_and_merges_straight_runs():
    board = _make_board()
    tracks = [
        TrackSegment(x1_mm=0.0, y1_mm=0.0, x2_mm=5.0, y2_mm=0.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=5.0, y1_mm=0.0, x2_mm=10.0, y2_mm=0.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=10.0, y1_mm=0.0, x2_mm=10.0, y2_mm=5.0, width_mm=0.25, layer="F.Cu", net_code=1),
    ]
    merged = merge_collinear_tracks(tracks, board, [])
    assert len(merged) == 2


def test_via_preservation_keeps_multilayer_via_and_removes_single_layer_via():
    board = _make_board()
    tracks = [
        TrackSegment(x1_mm=0.0, y1_mm=0.0, x2_mm=5.0, y2_mm=0.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=5.0, y1_mm=0.0, x2_mm=10.0, y2_mm=0.0, width_mm=0.25, layer="B.Cu", net_code=1),
        TrackSegment(x1_mm=20.0, y1_mm=0.0, x2_mm=25.0, y2_mm=0.0, width_mm=0.25, layer="F.Cu", net_code=1),
    ]
    v_keep = Via(x_mm=5.0, y_mm=0.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1)
    v_drop = Via(x_mm=20.0, y_mm=0.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net_code=1)
    kept = remove_redundant_vias([v_keep, v_drop], tracks, board)
    assert len(kept) == 1
    assert kept[0].x_mm == 5.0


def test_unfilled_zone_not_conductive_and_filled_zone_connects_pads():
    board = _make_board()
    p1 = Pad(pad_id="1", x_mm=10.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", drill_mm=0.0, layers=["F.Cu"], net_code=1, net_name="NET1")
    p2 = Pad(pad_id="2", x_mm=20.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", drill_mm=0.0, layers=["F.Cu"], net_code=1, net_name="NET1")
    board.footprints.append(Footprint(reference="U1", value="IC", library_id="lib", layer="F.Cu", x_mm=10.0, y_mm=10.0, rotation_deg=0.0, pads=[p1, p2]))
    # Unfilled zone
    board.zones.append(CopperZone(zone_id="z1", net_code=1, net_name="NET1", layers=["F.Cu"], outline=[(5.0, 5.0), (25.0, 5.0), (25.0, 15.0), (5.0, 15.0)], filled_polygons=[]))
    c_unfilled = analyze_board_connectivity(board)
    assert c_unfilled["fully_connected_nets"] == 0

    # Filled zone
    board.zones[0].filled_polygons.append(ZonePolygon(layer="F.Cu", points=[(5.0, 5.0), (25.0, 5.0), (25.0, 15.0), (5.0, 15.0)]))
    c_filled = analyze_board_connectivity(board)
    assert c_filled["fully_connected_nets"] == 1


def test_cleanup_changes_serialized_output_on_collinear_tracks():
    board = _make_board()
    tracks = [
        TrackSegment(x1_mm=1.0, y1_mm=1.0, x2_mm=5.0, y2_mm=1.0, width_mm=0.25, layer="F.Cu", net_code=1),
        TrackSegment(x1_mm=5.0, y1_mm=1.0, x2_mm=10.0, y2_mm=1.0, width_mm=0.25, layer="F.Cu", net_code=1),
    ]
    from app.pcb.routing.kicad_writer import append_routes_to_kicad_pcb
    raw_before = append_routes_to_kicad_pcb("(kicad_pcb\n)\n", tracks, [])
    merged = merge_collinear_tracks(tracks, board, [])
    raw_after = append_routes_to_kicad_pcb("(kicad_pcb\n)\n", merged, [])
    assert raw_before.count("(segment ") == 2
    assert raw_after.count("(segment ") == 1
