"""Fresh routing benchmark runner for PCBai sample boards.

Runs Quick (20s/2M/200), Balanced (60s/6M/400), and Quality (120s/12M/800)
budgets without modifying original sample board files.
"""
from __future__ import annotations

import json
import argparse
import shutil
import sys
import tempfile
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
from backend.app.pcb.connectivity import analyze_board_connectivity
from backend.app.pcb.drc import run_kicad_cli_drc

SAMPLE_BOARDS = [
    ("Trackball", ROOT / "sample_boards/lambdakb__trackball-lt6c__lt6c-pcb/unrouted.kicad_pcb"),
    ("Eurosynth", ROOT / "sample_boards/mzuelch__CATs-Eurosynth__Slimline_Clock_Divider_SMD_Main/unrouted.kicad_pcb"),
    ("USB2Speakon", ROOT / "sample_boards/RainbowLabsDE__USB2Speakon__USB2Speakon_PCB/unrouted.kicad_pcb"),
    ("ZX-Sizif", ROOT / "sample_boards/UzixLS__zx-sizif-512-ext__sizif512ext/unrouted.kicad_pcb"),
]

PROFILES = {"Quick": "quick", "Balanced": "balanced", "Quality": "quality"}


def run_one(name: str, pcb_path: Path, profile_name: str, budget_kwargs: dict, run_independent_drc: bool = True) -> dict:
    board = PCBParser.from_file(pcb_path)
    pro_path = pcb_path.with_name("board.kicad_pro")
    dru_path = pcb_path.with_name("board.kicad_dru")
    setup = BoardSetupConfig.from_board(
        name,
        board,
        project_path=pro_path if pro_path.is_file() else None,
        dru_path=dru_path if dru_path.is_file() else None,
    )
    cfg = RouteConfig.from_profile(
        PROFILES[profile_name],
        trace_width_mm=setup.track_width_mm,
        clearance_mm=setup.clearance_mm,
        via_size_mm=setup.via_diameter_mm,
        via_drill_mm=setup.via_drill_mm,
        edge_clearance_mm=setup.edge_clearance_mm,
        allowed_layers=setup.allowed_layers,
        **budget_kwargs,
    )
    pre_drc = DRCEngine.check_board(board)

    t0 = time.perf_counter()
    # Supply the original text so benchmark results exercise the real export
    # path and can be independently reparsed/DRC-checked.
    res = route_board(board, cfg, original_text=pcb_path.read_text(encoding="utf-8"))
    elapsed = time.perf_counter() - t0

    cb = res.connectivity_before or {}
    ca = res.connectivity_after or {}
    reparsed = PCBParser.from_string(res.output_kicad_pcb, filename=f"{name}-{profile_name}.kicad_pcb") if res.output_kicad_pcb else None
    exported_conn = analyze_board_connectivity(reparsed) if reparsed else {}
    exported_geometry_valid = bool(reparsed and (res.tracks_generated == 0 or len(reparsed.tracks) >= res.tracks_generated))
    missing = exported_conn.get("missing_connection_candidates", [])
    attempted_connections = len(res.attempts)
    initial_candidates = len(cb.get("missing_connection_candidates", []))
    independent_drc = None
    if res.output_kicad_pcb and run_independent_drc:
        with tempfile.TemporaryDirectory(prefix="pcbai-benchmark-") as temp_dir:
            routed_path = Path(temp_dir) / f"{name}-{profile_name}.kicad_pcb"
            routed_path.write_text(res.output_kicad_pcb, encoding="utf-8")
            # KiCad resolves board setup rules from adjacent project files.
            # Keep the routed DRC context identical to the original board;
            # otherwise kicad-cli silently falls back to default constraints.
            for context_path in (pro_path, dru_path):
                if context_path.is_file():
                    shutil.copy2(
                        context_path,
                        routed_path.with_suffix(context_path.suffix),
                    )
            independent_drc = {
                "original": run_kicad_cli_drc(str(pcb_path)),
                "routed": run_kicad_cli_drc(str(routed_path)),
            }
    return {
        "board": name,
        "profile": profile_name,
        "elapsed_s": round(elapsed, 3),
        "peak_mem_mb": None,
        "eligible_nets": cb.get("total_nets"),
        "fully_connected_nets_before": cb.get("fully_connected_nets", cb.get("total_nets", 0) - cb.get("incomplete_nets", 0)),
        "exported_geometry_valid": exported_geometry_valid,
        "fully_connected_nets_after": exported_conn.get("fully_connected_nets", ca.get("fully_connected_nets")) if exported_geometry_valid else ca.get("fully_connected_nets"),
        "electrical_net_completion_pct": round((exported_conn["fully_connected_nets"] / exported_conn["total_nets"] * 100), 1) if exported_geometry_valid and exported_conn.get("total_nets") else None,
        "missing_connections": len(missing) if exported_geometry_valid else len(ca.get("missing_connection_candidates", [])),
        "routes_attempted": res.routes_attempted,
        "routes_succeeded": res.routes_succeeded,
        "routes_failed": res.routes_failed,
        "unattempted_connections": max(0, initial_candidates - attempted_connections),
        "track_count": len(reparsed.tracks) if reparsed and exported_geometry_valid else None,
        "via_count": len(reparsed.vias) if reparsed and exported_geometry_valid else None,
        "total_track_length_mm": round(reparsed.total_track_length_mm, 3) if reparsed and exported_geometry_valid else None,
        "generated_tracks": res.tracks_generated,
        "generated_vias": res.vias_generated,
        "routing_runtime_s": round(res.duration_seconds or elapsed, 3),
        "termination_reason": res.termination_reason,
        "grid_rebuild_count": res.grid_rebuild_count,
        "ripup_transaction_count": res.ripup_transaction_count,
        "pre_drc_violations": len(pre_drc.violations),
        "independent_kicad_drc": independent_drc,
        "applied_rules": {
            "track_width_mm": cfg.trace_width_mm,
            "clearance_mm": cfg.clearance_mm,
            "via_size_mm": cfg.via_size_mm,
            "via_drill_mm": cfg.via_drill_mm,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profiles", nargs="+", choices=list(PROFILES), default=list(PROFILES))
    parser.add_argument("--output", type=Path, default=ROOT / "docs/engineering/benchmark_results.json")
    parser.add_argument("--skip-kicad-drc", action="store_true")
    args = parser.parse_args()
    results = []
    for name, path in SAMPLE_BOARDS:
        if not path.is_file():
            continue
        for profile in args.profiles:
            res = run_one(name, path, profile, {}, run_independent_drc=not args.skip_kicad_drc)
            results.append(res)
            print(json.dumps(res))
    args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
