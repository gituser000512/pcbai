"""Focused automated tests for KiCad copper-zone parsing and zone-aware connectivity."""
from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.pcb.connectivity import analyze_board_connectivity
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
    ZonePolygon,
)


def _make_board(
    footprints=None,
    tracks=None,
    vias=None,
    zones=None,
    nets=None,
) -> PCBBoard:
    if nets is None:
        nets = {
            0: Net(code=0, name=""),
            1: Net(code=1, name="GND"),
            2: Net(code=2, name="VCC"),
        }
    return PCBBoard(
        filename="synthetic.kicad_pcb",
        raw_sexp=[],
        version="20240108",
        generator="pcbnew",
        layers=[
            {"name": "F.Cu", "type": "signal"},
            {"name": "B.Cu", "type": "signal"},
        ],
        boundary=BoardBoundary(0, 100, 0, 100, 100, 100),
        nets=nets,
        footprints=footprints or [],
        tracks=tracks or [],
        vias=vias or [],
        design_rules=DesignRules(),
        zones=zones or [],
    )


def _make_pad(ref: str, pad_id: str, x: float, y: float, net_code: int = 1, layers=None, pad_type="smd") -> Footprint:
    net_name = "GND" if net_code == 1 else ("VCC" if net_code == 2 else f"NET_{net_code}")
    pad = Pad(
        pad_id=pad_id,
        net_code=net_code,
        net_name=net_name,
        pad_type=pad_type,
        shape="rect",
        x_mm=x,
        y_mm=y,
        width_mm=1.0,
        height_mm=1.0,
        drill_mm=0.5 if pad_type == "thru_hole" else 0.0,
        layers=layers or ["F.Cu"],
        footprint_ref=ref,
    )
    return Footprint(
        reference=ref,
        value="R",
        library_id="R_0603",
        layer="F.Cu",
        x_mm=x,
        y_mm=y,
        rotation_deg=0.0,
        pads=[pad],
    )


def test_1_pad_connected_directly_to_filled_zone():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        outline=[(0, 0), (30, 0), (30, 20), (0, 20)],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["fully_connected_nets"] == 1
    assert res["incomplete_nets"] == 0
    assert res["pads_connected_through_zones"] == 2
    assert res["unsupported_geometry"] == []


def test_2_pad_inside_zone_outline_but_outside_filled_copper():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 25, 10, net_code=1)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        outline=[(0, 0), (30, 0), (30, 20), (0, 20)],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (15, 0), (15, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["incomplete_nets"] == 1
    assert res["pads_connected_through_zones"] == 1


def test_3_track_connected_to_zone():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 40, 10, net_code=1)
    tr = TrackSegment(x1_mm=20, y1_mm=10, x2_mm=40, y2_mm=10, width_mm=0.25, layer="F.Cu", net_code=1)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (22, 0), (22, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], tracks=[tr], zones=[zone]))
    assert res["fully_connected_nets"] == 1
    assert res["tracks_connected_through_zones"] == 1


def test_4_via_connecting_compatible_zone_layers():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1, layers=["F.Cu"])
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1, layers=["B.Cu"])
    via = Via(x_mm=15, y_mm=10, size_mm=0.8, drill_mm=0.4, layers=["F.Cu", "B.Cu"], net_code=1)
    z_f = CopperZone(
        zone_id="zf",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)])],
    )
    z_b = CopperZone(
        zone_id="zb",
        net_code=1,
        net_name="GND",
        layers=["B.Cu"],
        filled_polygons=[ZonePolygon(layer="B.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], vias=[via], zones=[z_f, z_b]))
    assert res["fully_connected_nets"] == 1


def test_5_different_net_zone_isolation():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 10, 10, net_code=2)
    z1 = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (20, 0), (20, 20), (0, 20)])],
    )
    z2 = CopperZone(
        zone_id="z2",
        net_code=2,
        net_name="VCC",
        layers=["F.Cu"],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (20, 0), (20, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[z1, z2]))
    assert res["total_nets"] == 2
    assert res["fully_connected_nets"] == 2


def test_6_same_net_zones_different_layers_without_via():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1, layers=["F.Cu"])
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1, layers=["B.Cu"])
    z_f = CopperZone(
        zone_id="zf",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)])],
    )
    z_b = CopperZone(
        zone_id="zb",
        net_code=1,
        net_name="GND",
        layers=["B.Cu"],
        filled_polygons=[ZonePolygon(layer="B.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[z_f, z_b]))
    assert res["incomplete_nets"] == 1


def test_7_thermal_relief_pad_connection():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1)
    # Thermal spoke polygon touching pad at (10, 10)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        pad_connection="thermal",
        filled_polygons=[
            ZonePolygon(layer="F.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)], holes=[[(8, 8), (12, 8), (12, 12), (8, 12)]]),
            ZonePolygon(layer="F.Cu", points=[(9.7, 8), (10.3, 8), (10.3, 12), (9.7, 12)]),
        ],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["fully_connected_nets"] == 1


def test_8_solid_pad_connection():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        pad_connection="solid",
        filled_polygons=[ZonePolygon(layer="F.Cu", points=[(0, 0), (30, 0), (30, 20), (0, 20)])],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["fully_connected_nets"] == 1


def test_9_multiple_disconnected_zone_islands():
    fp1 = _make_pad("R1", "1", 5, 5, net_code=1)
    fp2 = _make_pad("R2", "1", 25, 5, net_code=1)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[
            ZonePolygon(layer="F.Cu", points=[(0, 0), (10, 0), (10, 10), (0, 10)]),
            ZonePolygon(layer="F.Cu", points=[(20, 0), (30, 0), (30, 10), (20, 10)]),
        ],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["incomplete_nets"] == 1
    assert res["connected_zone_components"] == 2


def test_10_zone_clearance_around_pads():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1)
    # Zone has a clearance cutout around R1 with no thermal spokes
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[
            ZonePolygon(
                layer="F.Cu",
                points=[(0, 0), (30, 0), (30, 20), (0, 20)],
                holes=[[(8, 8), (12, 8), (12, 12), (8, 12)]],
            )
        ],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["incomplete_nets"] == 1


def test_11_polygon_holes_and_cutouts():
    fp1 = _make_pad("R1", "1", 15, 15, net_code=1)
    fp2 = _make_pad("R2", "1", 25, 15, net_code=1)
    zone = CopperZone(
        zone_id="z1",
        net_code=1,
        net_name="GND",
        layers=["F.Cu"],
        filled_polygons=[
            ZonePolygon(
                layer="F.Cu",
                points=[(0, 0), (30, 0), (30, 30), (0, 30)],
                holes=[[(10, 10), (20, 10), (20, 20), (10, 20)]],
            )
        ],
    )
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], zones=[zone]))
    assert res["incomplete_nets"] == 1
    assert res["pads_connected_through_zones"] == 1


def test_12_board_with_no_copper_zones():
    fp1 = _make_pad("R1", "1", 10, 10, net_code=1)
    fp2 = _make_pad("R2", "1", 20, 10, net_code=1)
    tr = TrackSegment(x1_mm=10, y1_mm=10, x2_mm=20, y2_mm=10, width_mm=0.25, layer="F.Cu", net_code=1)
    res = analyze_board_connectivity(_make_board(footprints=[fp1, fp2], tracks=[tr], zones=[]))
    assert res["total_zones"] == 0
    assert res["filled_polygon_count"] == 0
    assert res["fully_connected_nets"] == 1
    assert res["unsupported_geometry"] == []
