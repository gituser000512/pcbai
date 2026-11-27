"""CLI entry point for `python -m app.ai --validate`."""
from __future__ import annotations

import argparse
import json
import sys

from .health import validate_ai_configuration


def main() -> int:
    parser = argparse.ArgumentParser(description="PCBai Centralized AI Configuration Validator")
    parser.add_argument("--validate", action="store_true", help="Validate .env AI provider configuration")
    args = parser.parse_args()

    if args.validate:
        report = validate_ai_configuration()
        print(json.dumps(report, indent=2))
        all_valid = all(report[t]["config_valid"] for t in ("text", "vision", "embedding"))
        return 0 if all_valid else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
