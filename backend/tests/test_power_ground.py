"""Tests for power and ground plane/zone engineering."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pcb.parser import KiCadPCB
from app.pcb.power_ground import (
    configure_ground_plane,
    configure_power_plane,
    validate_zone_connectivity,
    zone_to_kicad_sexp,
)
from tests.test_diff_pair_and_length import SYNTHETIC_TWO_PAIR_KICAD_PCB


def test_unfilled_vs_filled_zone_connectivity_and_export(tmp_path):
    p = tmp_path / "pg.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))

    # Unfilled ground plane: must NOT claim electrical connectivity
    b_unfilled, gnd_zone = configure_ground_plane(
        board, net_code=1, net_name="USB_DP", layers=["F.Cu"], fill_copper=False
    )
    val_unfilled = validate_zone_connectivity(b_unfilled, gnd_zone)
    assert val_unfilled["is_filled"] is False
    assert val_unfilled["electrically_connected"] is False

    # Filled power plane with keepout: must verify filled copper and export S-exp
    b_filled, pwr_zone = configure_power_plane(
        board,
        net_code=1,
        net_name="USB_DP",
        layers=["F.Cu"],
        fill_copper=True,
        keepout_rects=[(15.0, 15.0, 18.0, 18.0)],
    )
    val_filled = validate_zone_connectivity(b_filled, pwr_zone)
    assert val_filled["is_filled"] is True
    assert val_filled["electrically_connected"] is True
    assert len(pwr_zone.filled_polygons[0].holes) == 1

    sexp = zone_to_kicad_sexp(pwr_zone)
    assert '(zone (net 1) (net_name "USB_DP")' in sexp
    assert "(filled_polygon" in sexp
