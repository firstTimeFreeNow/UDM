#!/usr/bin/env python3
"""Validate all declarative rules before existing view supplementation."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from calc_rules import verify_rules

if __name__ == "__main__":
    tool = HERE.parent
    data = Path(os.environ.get("TALWIKI_DATA_DIR", tool / "data"))
    root = Path(os.environ.get("TALWIKI_ROOT_DIR", tool / "build"))
    print(json.dumps(verify_rules(data, root), ensure_ascii=False))
