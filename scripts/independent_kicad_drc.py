"""Independent KiCad CLI DRC verification script for PCBai.

Usage:
    python scripts/independent_kicad_drc.py <board.kicad_pcb> [--output report.json]

Requires `kicad-cli` (KiCad 7+ / 8+ / 9+) on PATH or in standard installation directories.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.pcb.drc import detect_kicad_cli, run_kicad_cli_drc


def main() -> int:
    parser = argparse.ArgumentParser(description="Run independent KiCad CLI DRC on a .kicad_pcb file.")
    parser.add_argument("board", type=Path, help="Path to .kicad_pcb file")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args()

    cli_path, version = detect_kicad_cli()
    if not cli_path:
        print(
            "BLOCKED: kicad-cli not found on PATH or standard KiCad install directories.\n"
            "Install KiCad 8+ (https://www.kicad.org/download/) and ensure kicad-cli is on PATH.",
            file=sys.stderr,
        )
        return 2

    if not args.board.is_file():
        print(f"ERROR: Board file not found: {args.board}", file=sys.stderr)
        return 1

    print(f"Using kicad-cli: {cli_path} ({version})")
    result = run_kicad_cli_drc(str(args.board))
    if args.output:
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Report written to {args.output}")
    else:
        print(json.dumps(result, indent=2))
    return 0 if result.get("available") else 1


if __name__ == "__main__":
    raise SystemExit(main())
