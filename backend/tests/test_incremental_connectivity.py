from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.pcb.connectivity import analyze_board_connectivity, refresh_net_connectivity
from backend.app.pcb.parser import Footprint, Net, PCBBoard, Pad, TrackSegment


def _make_board() -> PCBBoard:
    nets = {
        1: Net(code=1, name="NET1"),
        2: Net(code=2, name="NET2"),
        3: Net(code=3, name="NET3"),
    }
    fp1 = Footprint(
        reference="R1",
        value="10k",
        library_id="R_0603",
        x_mm=10.0,
        y_mm=10.0,
        rotation_deg=0.0,
        layer="F.Cu",
        pads=[
            Pad(pad_id="1", x_mm=10.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", layers=["F.Cu"], drill_mm=0.0, net_code=1, net_name="NET1"),
            Pad(pad_id="2", x_mm=15.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", layers=["F.Cu"], drill_mm=0.0, net_code=2, net_name="NET2"),
        ],
    )
    fp2 = Footprint(
        reference="R2",
        value="10k",
        library_id="R_0603",
        x_mm=20.0,
        y_mm=10.0,
        rotation_deg=0.0,
        layer="F.Cu",
        pads=[
            Pad(pad_id="1", x_mm=20.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", layers=["F.Cu"], drill_mm=0.0, net_code=1, net_name="NET1"),
            Pad(pad_id="2", x_mm=25.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", layers=["F.Cu"], drill_mm=0.0, net_code=2, net_name="NET2"),
        ],
    )
    fp3 = Footprint(
        reference="R3",
        value="10k",
        library_id="R_0603",
        x_mm=30.0,
        y_mm=10.0,
        rotation_deg=0.0,
        layer="F.Cu",
        pads=[
            Pad(pad_id="1", x_mm=30.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", layers=["F.Cu"], drill_mm=0.0, net_code=1, net_name="NET1"),
            Pad(pad_id="2", x_mm=35.0, y_mm=10.0, width_mm=1.0, height_mm=1.0, shape="rect", pad_type="smd", layers=["F.Cu"], drill_mm=0.0, net_code=3, net_name="NET3"),
        ],
    )
    return PCBBoard(
        filename="test.kicad_pcb",
        raw_sexp=[],
        version=20211014,
        generator="pcbnew",
        layers=[],
        boundary=None,
        design_rules=None,
        nets=nets,
        footprints=[fp1, fp2, fp3],
        tracks=[],
        vias=[],
    )


def _assert_conn_equal(inc: dict, full: dict) -> None:
    assert inc["total_nets"] == full["total_nets"]
    assert inc["fully_connected_nets"] == full["fully_connected_nets"]
    assert inc["incomplete_nets"] == full["incomplete_nets"]
    assert inc["nets"] == full["nets"]
    assert inc["missing_connection_candidates"] == full["missing_connection_candidates"]


def test_refresh_net_connectivity_matches_full_analysis() -> None:
    board = _make_board()
    inc_conn = copy.deepcopy(analyze_board_connectivity(board))

    # Partially connect NET1 (3 pads -> 2 components)
    board.tracks.append(
        TrackSegment(x1_mm=10.0, y1_mm=10.0, x2_mm=20.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1)
    )
    inc_conn = refresh_net_connectivity(board, inc_conn, 1)
    full_conn = analyze_board_connectivity(board)
    _assert_conn_equal(inc_conn, full_conn)

    # Connect NET2
    board.tracks.append(
        TrackSegment(x1_mm=15.0, y1_mm=10.0, x2_mm=25.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=2)
    )
    inc_conn = refresh_net_connectivity(board, inc_conn, 2)
    full_conn = analyze_board_connectivity(board)
    _assert_conn_equal(inc_conn, full_conn)


    # Fully connect NET1 (2 components -> 1 component)
    board.tracks.append(
        TrackSegment(x1_mm=20.0, y1_mm=10.0, x2_mm=30.0, y2_mm=10.0, width_mm=0.25, layer="F.Cu", net_code=1)
    )
    inc_conn = refresh_net_connectivity(board, inc_conn, 1)
    full_conn = analyze_board_connectivity(board)
    _assert_conn_equal(inc_conn, full_conn)


def test_missing_candidates_have_stable_geometric_order() -> None:
    board = _make_board()
    conn = analyze_board_connectivity(board)
    candidates = conn["missing_connection_candidates"]
    assert candidates == sorted(
        candidates,
        key=lambda c: (
            c["net_id"], c["distance_mm"], c["from_ref"], c["from_pad"],
            c["to_ref"], c["to_pad"],
        ),
    )

