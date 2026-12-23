#!/usr/bin/env python3
"""Read and validate all calculation parameter sets before view supplementation."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from calc_parameters import read_parameters

if __name__ == "__main__":
    tool = HERE.parent
    data = Path(os.environ.get("TALWIKI_DATA_DIR", tool / "data"))
    root = Path(os.environ.get("TALWIKI_ROOT_DIR", tool / "build"))
    specs = read_parameters(data, root)
    print(json.dumps({"parameter_sets": len(specs)}))
