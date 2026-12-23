#!/usr/bin/env python3
"""Attach Japanese parameter data to existing entities after supplementation."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from calc_parameters import apply_parameters

if __name__ == "__main__":
    tool = HERE.parent
    data = Path(os.environ.get("TALWIKI_DATA_DIR", tool / "data"))
    knowledge = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR", tool / "build/knowledge"))
    root = Path(os.environ.get("TALWIKI_ROOT_DIR", tool / "build"))
    print(json.dumps(apply_parameters(data, knowledge, root), ensure_ascii=False))
