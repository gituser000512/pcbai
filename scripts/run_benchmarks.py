"""Fresh routing benchmark runner for PCBai sample boards.

Runs Quick (20s/2M/200), Balanced (60s/6M/400), and Quality (120s/12M/800)
budgets without modifying original sample board files.
"""
from __future__ import annotations

import json
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.pcb.drc import DRCEngine
from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board
from backend.app.pcb.setup_config import BoardSetupConfig

SAMPLE_BOARDS = [
    ("Trackball", ROOT / "sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb"),
    ("Eurosynth", ROOT / "sample_boards/mzuelch__CATs-Eurosynth__Slimline_Clock_Divider_SMD_Main/unrouted.kicad_pcb"),
    ("USB2Speakon", ROOT / "sample_boards/RainbowLabsDE__USB2Speakon__USB2Speakon_PCB/unrouted.kicad_pcb"),
    ("ZX-Sizif", ROOT / "sample_boards/UzixLS__zx-sizif-512-ext__sizif512ext/unrouted.kicad_pcb"),
]

PROFILES = {
    "Quick": dict(max_time_seconds=20.0),
    "Balanced": dict(max_time_seconds=60.0),
    "Quality": dict(max_time_seconds=120.0),
}


def run_one(name: str, pcb_path: Path, profile_name: str, budget_kwargs: dict) -> dict:
    board = PCBParser.from_file(pcb_path)
    pro_path = pcb_path.with_name("board.kicad_pro")
    dru_path = pcb_path.with_name("board.kicad_dru")
    setup = BoardSetupConfig.from_board(
        name,
        board,
        project_path=pro_path if pro_path.is_file() else None,
        dru_path=dru_path if dru_path.is_file() else None,
    )
    cfg = RouteConfig(
        trace_width_mm=setup.track_width_mm,
        clearance_mm=setup.clearance_mm,
        via_size_mm=setup.via_diameter_mm,
        via_drill_mm=setup.via_drill_mm,
        edge_clearance_mm=setup.edge_clearance_mm,
        allowed_layers=setup.allowed_layers,
        **budget_kwargs,
    )
    pre_drc = DRCEngine.check_board(board)

    tracemalloc.start()
    t0 = time.perf_counter()
    res = route_board(board, cfg)
    elapsed = time.perf_counter() - t0
    _, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    cb = res.connectivity_before or {}
    ca = res.connectivity_after or {}
    return {
        "board": name,
        "profile": profile_name,
        "elapsed_s": round(elapsed, 3),
        "peak_mem_mb": round(peak_mem / (1024 * 1024), 2),
        "eligible_nets": cb.get("total_nets"),
        "initially_incomplete_nets": cb.get("incomplete_nets"),
        "finally_incomplete_nets": res.nets_still_incomplete,
        "fully_connected_nets": res.nets_completed,
        "net_completion_pct": ca.get("completion_pct"),
        "routes_attempted": res.routes_attempted,
        "routes_succeeded": res.routes_succeeded,
        "routes_failed": res.routes_failed,
        "generated_tracks": res.tracks_generated,
        "generated_vias": res.vias_generated,
        "pre_drc_violations": len(pre_drc.violations),
        "applied_rules": {
            "track_width_mm": cfg.trace_width_mm,
            "clearance_mm": cfg.clearance_mm,
            "via_size_mm": cfg.via_size_mm,
            "via_drill_mm": cfg.via_drill_mm,
        },
    }


if __name__ == "__main__":
    results = []
    for name, path in SAMPLE_BOARDS:
        if not path.is_file():
            continue
        res = run_one(name, path, "Quick", PROFILES["Quick"])
        results.append(res)
        print(json.dumps(res))
    out = ROOT / "docs/engineering/benchmark_results_quick.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
