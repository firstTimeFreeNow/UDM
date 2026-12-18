#!/usr/bin/env python3
"""Validate a TaleWiki snapshot directory and print a JSON report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from talewiki_snapshot import validate_snapshot  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", help="snapshot directory")
    parser.add_argument("--warn-bytes", type=int, default=250 * 1024 * 1024)
    parser.add_argument("--fail-bytes", type=int, default=800 * 1024 * 1024)
    args = parser.parse_args(argv)
    report = validate_snapshot(args.snapshot, args.warn_bytes, args.fail_bytes)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
