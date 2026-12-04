"""Profile, export, and independently check deterministic native routing runs."""

from __future__ import annotations

import argparse
from collections import Counter
import cProfile
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import platform
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.pcb.connectivity import analyze_board_connectivity
from backend.app.pcb.drc import detect_kicad_cli
from backend.app.pcb.parser import PCBParser
from backend.app.pcb.routing.models import RouteConfig
from backend.app.pcb.routing.router import route_board
from backend.app.pcb.setup_config import BoardSetupConfig


def copper_digest(board):
    tracks = sorted(
        (t.net_code, t.layer, t.width_mm, *sorted(((t.x1_mm, t.y1_mm), (t.x2_mm, t.y2_mm))))
        for t in board.tracks
    )
    vias = sorted((v.net_code, tuple(sorted(v.layers)), v.x_mm, v.y_mm, v.size_mm, v.drill_mm) for v in board.vias)
    return hashlib.sha256(json.dumps((tracks, vias)).encode()).hexdigest()


def violation_counts(report):
    return Counter(
        (
            violation["type"], violation["severity"], violation["description"],
            tuple(sorted(
                (item["description"], item["pos"]["x"], item["pos"]["y"])
                for item in violation.get("items", [])
            )),
        )
        for violation in report["violations"]
    )


def write_json(path, report):
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def check_kicad(executable, board, report, refill_zones, timeout_seconds=300.0):
    zone_options = ["--refill-zones"] if refill_zones else []
    subprocess.run(
        [executable, "pcb", "drc", "--format", "json", *zone_options, "--output",
         str(report.resolve()), str(board.resolve())],
        capture_output=True, text=True, timeout=timeout_seconds, check=True,
    )
    return json.loads(report.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seconds", type=float, nargs="+", default=[15, 120])
    parser.add_argument("--work-budget", type=int)
    parser.add_argument("--grid-res", type=float, default=0.25)
    parser.add_argument("--layers", nargs="+")
    parser.add_argument("--profile", choices=["quick", "balanced", "quality"], default="balanced")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--cprofile", action="store_true")
    parser.add_argument("--refill-zones", action="store_true", help="Refill zones in KiCad for DRC without saving the board")
    parser.add_argument("--native-only", action="store_true", help="Run native routing and reparse checks without requiring KiCad CLI")
    parser.add_argument("--seed", type=int, default=0, help="Recorded deterministic seed (native router is deterministic)")
    parser.add_argument("--run-timeout", type=float, default=300.0, help="Per-run wall-clock budget; routing also enforces its own deadline")
    args = parser.parse_args()
    if args.grid_res <= 0 or args.repeat < 1 or any(seconds <= 0 for seconds in args.seconds):
        parser.error("Grid resolution, repetition count, and routing budgets must be positive")
    kicad, version = detect_kicad_cli()
    if args.native_only:
        kicad, version = None, None
    if not kicad and not args.native_only:
        parser.error("KiCad CLI is required unless --native-only is specified")
    args.output_dir.mkdir(parents=True, exist_ok=True)

    context = [path for suffix in (".kicad_pro", ".kicad_dru") if (path := args.board.with_suffix(suffix)).is_file()]
    original_text = args.board.read_text(encoding="utf-8")
    board = PCBParser.from_string(original_text, filename=args.board.name)
    setup = BoardSetupConfig.from_board(
        args.board.stem, board,
        project_path=next((path for path in context if path.suffix == ".kicad_pro"), None),
        dru_path=next((path for path in context if path.suffix == ".kicad_dru"), None),
    )
    source_drc = check_kicad(kicad, args.board, args.output_dir / "input.drc.json", args.refill_zones, args.run_timeout) if kicad else None

    def run_route():
        return route_board(board, config, original_text)

    for seconds in args.seconds:
        for repetition in range(1, args.repeat + 1):
            prefix = f"{seconds:g}s-{repetition}"
            config = RouteConfig.from_profile(
                args.profile, max_time_seconds=seconds, max_work_budget=args.work_budget,
                grid_res_mm=args.grid_res,
                allowed_layers=args.layers or setup.allowed_layers, trace_width_mm=setup.track_width_mm,
                clearance_mm=setup.clearance_mm, edge_clearance_mm=setup.edge_clearance_mm,
                via_size_mm=setup.via_diameter_mm, via_drill_mm=setup.via_drill_mm,
            )
            if args.cprofile:
                profiler = cProfile.Profile()
                result = profiler.runcall(run_route)
                profiler.dump_stats(str(args.output_dir / f"{prefix}.prof"))
            else:
                started = time.perf_counter()
                result = run_route()
                wall_seconds = time.perf_counter() - started
            output = args.output_dir / f"{prefix}.kicad_pcb"
            output.write_text(result.output_kicad_pcb or original_text, encoding="utf-8")
            for path in context:
                shutil.copy2(path, output.with_suffix(path.suffix))
            routed = PCBParser.from_file(output)
            connectivity = analyze_board_connectivity(routed)
            routed_drc = check_kicad(kicad, output, output.with_suffix(".drc.json"), args.refill_zones, args.run_timeout) if kicad else None
            delta = violation_counts(routed_drc) - violation_counts(source_drc) if routed_drc and source_drc else Counter()
            telemetry = getattr(result, "telemetry", {})
            report = {
                "git_commit_sha": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
                "board_sha256": hashlib.sha256(args.board.read_bytes()).hexdigest(),
                "config": vars(config),
                "seed": args.seed,
                "environment": {"python": sys.version, "platform": platform.platform()},
                "seconds": result.duration_seconds,
                "wall_seconds": locals().get("wall_seconds", result.duration_seconds),
                "run_timeout_seconds": args.run_timeout,
                "run_within_timeout": locals().get("wall_seconds", result.duration_seconds) <= args.run_timeout,
                "expansions": result.work_used,
                "termination": result.termination_reason,
                "successful_attempts": result.routes_succeeded,
                "input_missing_connections": len(result.connectivity_before["missing_connection_candidates"]),
                "missing_connections": len(connectivity["missing_connection_candidates"]),
                "incomplete_nets": connectivity["incomplete_nets"],
                "tracks": len(routed.tracks),
                "vias": len(routed.vias),
                "trace_length_mm": round(routed.total_track_length_mm, 4),
                "grid_rebuilds": result.grid_rebuild_count,
                "ripup_transactions": result.ripup_transaction_count,
                "telemetry": telemetry,
                "copper_sha256": copper_digest(routed),
                "kicad_version": version,
                "kicad_refilled_zones": args.refill_zones,
                "kicad_available": bool(kicad),
                "kicad_unconnected": len(routed_drc.get("unconnected_items", [])) if routed_drc else None,
                "kicad_violations": len(routed_drc["violations"]) if routed_drc else None,
                "kicad_new_violations": [[*key, count] for key, count in sorted(delta.items())],
                "remaining_connections": connectivity["missing_connection_candidates"],
                "failed_attempts": [vars(a) for a in result.attempts if not a.success],
            }
            write_json(output.with_suffix(".json"), report)
            print(prefix, json.dumps({k: v for k, v in report.items() if k not in {"config", "remaining_connections", "failed_attempts"}}), flush=True)


if __name__ == "__main__":
    main()
