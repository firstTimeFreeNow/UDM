#!/usr/bin/env python3
"""Validate the calculation registry before knowledge-view supplementation."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from calc_registry import validate_registry

if __name__ == "__main__":
    tool = HERE.parent
    data = Path(os.environ.get("TALWIKI_DATA_DIR", tool / "data"))
    knowledge = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR", tool / "build/knowledge"))
    print(json.dumps(validate_registry(data, knowledge), ensure_ascii=False))
