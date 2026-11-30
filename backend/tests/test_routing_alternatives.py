"""Tests for routing alternatives generation, comparison, and selection."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pcb.parser import KiCadPCB
from app.pcb.routing.alternatives import (
    compare_routing_alternatives,
    generate_routing_alternatives,
    select_routing_revision,
)
from tests.test_diff_pair_and_length import SYNTHETIC_TWO_PAIR_KICAD_PCB


def test_generate_compare_and_select_routing_alternatives(tmp_path):
    p = tmp_path / "alts.kicad_pcb"
    p.write_text(SYNTHETIC_TWO_PAIR_KICAD_PCB, encoding="utf-8")
    board = KiCadPCB.load(str(p))

    revs = generate_routing_alternatives(board)
    assert len(revs) == 3
    assert len({r.revision_id for r in revs}) == 3

    table = compare_routing_alternatives(revs)
    assert table[0]["rank"] == 1
    assert "electrical_completion_pct" in table[0]
    assert "drc_violations" in table[0]
    assert "layers_used" in table[0]
    assert "runtime_s" in table[0]

    chosen_board = select_routing_revision(revs, table[0]["revision_id"])
    assert len(chosen_board.tracks) > 0
