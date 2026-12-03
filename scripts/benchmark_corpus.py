"""Automated benchmark harness for `punkfab/pcb-corpus` and local validation boards.

Evaluates deterministic PathFinder + Multi-Seed Revision Optimizer against
unrouted/original KiCad board pairs and compares wirelength, via count,
completion percentage, and DRC compliance.

Usage:
    python scripts/benchmark_corpus.py --corpus-dir data/validation_dataset
    python scripts/benchmark_corpus.py --corpus-dir /path/to/pcb-corpus --multi-seed
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
from typing import Any, Dict, List, Optional

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.pcb.drc import DRCEngine
from app.pcb.parser import PCBParser
from app.pcb.routing.models import RouteConfig
from app.pcb.routing.multi_seed import run_multi_seed_optimization
from app.pcb.routing.router import route_board


def _discover_boards(corpus_dir: pathlib.Path, limit: Optional[int] = None) -> List[Dict[str, Optional[pathlib.Path]]]:
    entries: List[Dict[str, Optional[pathlib.Path]]] = []
    # Match either `**/unrouted/*.kicad_pcb` or any `*.kicad_pcb` not inside `solutions/`
    unrouted_files = sorted(corpus_dir.rglob("*unrouted*.kicad_pcb"))
    if not unrouted_files:
        unrouted_files = sorted(
            p for p in corpus_dir.rglob("*.kicad_pcb") if "solutions" not in p.parts
        )

    for up in unrouted_files:
        if "solutions" in up.parts:
            continue
        orig_cand: Optional[pathlib.Path] = None
        if "unrouted" in up.parts:
            idx = up.parts.index("unrouted")
            orig_dir = pathlib.Path(*up.parts[:idx]) / "original"
            if orig_dir.is_dir():
                matches = sorted(orig_dir.glob("*.kicad_pcb"))
                if matches:
                    orig_cand = matches[0]
        entries.append({"name": up.parent.parent.name if "unrouted" in up.parts else up.stem, "unrouted": up, "original": orig_cand})
        if limit and len(entries) >= limit:
            break
    return entries


def benchmark_board(
    name: str,
    unrouted_path: pathlib.Path,
    original_path: Optional[pathlib.Path] = None,
    use_multi_seed: bool = True,
    timeout_s: float = 20.0,
) -> Dict[str, Any]:
    text = unrouted_path.read_text(encoding="utf-8", errors="replace")
    board = PCBParser.from_string(text, filename=unrouted_path.name)
    drc_before = DRCEngine.check_board(board)

    cfg = RouteConfig(
        trace_width_mm=board.design_rules.trace_width_mm,
        clearance_mm=board.design_rules.clearance_mm,
        via_size_mm=board.design_rules.via_dia_mm,
        via_drill_mm=board.design_rules.via_drill_mm,
        max_time_seconds=timeout_s,
    )

    t0 = time.perf_counter()
    if use_multi_seed:
        ms = run_multi_seed_optimization(
            board, base_cfg=cfg, original_text=text, per_strategy_timeout_seconds=timeout_s
        )
        winner = ms.winner
        if winner is None:
            fallback = ms.candidates[0] if ms.candidates else None
            strategy_used = "NO_SAFE_REVISION_AVAILABLE"
            drc_after = drc_before
            res = fallback.result if fallback else route_board(board, config=RouteConfig(max_routes=0), original_text=text)
            revisions_count = len(ms.candidates)
            safety_status = ms.status
        else:
            strategy_used = winner.strategy_name
            drc_after = winner.drc_report
            res = winner.result
            revisions_count = len(ms.candidates)
            safety_status = ms.status
    else:
        res = route_board(board, config=cfg, original_text=text)
        eval_b = PCBParser.from_string(res.output_kicad_pcb, filename="routed.kicad_pcb") if res.output_kicad_pcb else board
        drc_after = DRCEngine.check_board(eval_b)
        strategy_used = res.strategy_name
        revisions_count = 1
        safety_status = "OK"
    elapsed = round(time.perf_counter() - t0, 3)

    orig_len = None
    orig_vias = None
    if original_path and original_path.is_file():
        ob = PCBParser.from_file(original_path)
        orig_len = round(ob.total_track_length_mm, 2)
        orig_vias = len(ob.vias)

    routed_len = round(
        PCBParser.from_string(res.output_kicad_pcb, filename="eval.kicad_pcb").total_track_length_mm
        if (res.output_kicad_pcb and strategy_used != "NO_SAFE_REVISION_AVAILABLE")
        else board.total_track_length_mm,
        2,
    )

    return {
        "board": name,
        "strategy": strategy_used,
        "safety_status": safety_status,
        "revisions_generated": revisions_count,
        "completion_before": drc_before.completion_percentage,
        "completion_after": drc_after.completion_percentage,
        "unconnected_before": drc_before.unconnected_count,
        "unconnected_after": drc_after.unconnected_count,
        "routes_succeeded": res.routes_succeeded,
        "routes_failed": res.routes_failed,
        "vias_generated": res.vias_generated,
        "routed_wirelength_mm": routed_len,
        "original_wirelength_mm": orig_len,
        "original_vias": orig_vias,
        "shorts": drc_after.short_circuit_count,
        "clearance_violations": drc_after.clearance_violation_count,
        "duration_s": elapsed,
        "failed_reasons": [a.reason for a in res.attempts if not a.success],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark PCBai router across a KiCad PCB corpus.")
    parser.add_argument("--corpus-dir", type=str, default=str(REPO_ROOT / "data" / "validation_dataset"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=15.0, help="Per-strategy timeout seconds")
    parser.add_argument("--single-strategy", action="store_true", help="Run only balanced instead of multi-seed optimizer")
    parser.add_argument("--json-out", type=str, default=None)
    args = parser.parse_args()

    corpus_path = pathlib.Path(args.corpus_dir)
    if not corpus_path.is_dir():
        print(f"Error: corpus directory not found: {corpus_path}", file=sys.stderr)
        return 1

    boards = _discover_boards(corpus_path, limit=args.limit)
    if not boards:
        print(f"No .kicad_pcb boards found in {corpus_path}", file=sys.stderr)
        return 1

    results: List[Dict[str, Any]] = []
    for item in boards:
        row = benchmark_board(
            name=str(item["name"]),
            unrouted_path=item["unrouted"],  # type: ignore[arg-type]
            original_path=item["original"],
            use_multi_seed=not args.single_strategy,
            timeout_s=args.timeout,
        )
        results.append(row)
        print(
            f"[{row['board']}] strat={row['strategy']} revs={row['revisions_generated']} "
            f"comp={row['completion_before']}%->{row['completion_after']}% "
            f"unconn={row['unconnected_before']}->{row['unconnected_after']} "
            f"vias=+{row['vias_generated']} len={row['routed_wirelength_mm']}mm "
            f"shorts={row['shorts']} ({row['duration_s']}s)",
            flush=True,
        )

    avg_comp = round(sum(r["completion_after"] for r in results) / len(results), 2)
    perfect = sum(1 for r in results if r["unconnected_after"] == 0 and r["shorts"] == 0)
    print(f"\nSummary: {len(results)} boards | 100% DRC-clean={perfect}/{len(results)} | Avg completion={avg_comp}%")

    if args.json_out:
        pathlib.Path(args.json_out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
