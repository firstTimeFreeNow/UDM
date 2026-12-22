#!/usr/bin/env python3
"""インクリプト（ビアヌ／エタインクリ）成功確率仕様を知識ビューへ反映する（冪等）。

出典: https://talesdb.xyz/calculator/encrypt/ （韓国版ファンサイト、観測日2026-12-21。
2026-12-31サービス終了予定のため取得済み内容を正データとして保持する）
PixelWatch判断（2026-12-21）: 確率仕様は日本版と同一として扱う。
費用プリセットはウォン建てのため日本版費用として採用しない。
期待費用は日本版の入力値（1回あたり費用・注文書価格）で概算する前提で式のみ示す。
再生成で戻らないよう build_single_file_viewer.py から polish 前に呼ばれる。
"""
import json
import re
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
_EMBEDDED = json.loads((_DATA_DIR / "context" / "talesdb-embedded.json")
                       .read_text(encoding="utf-8"))["apply_encrypt_probability"]
SYSTEM = HERE / "views" / "system"
INKURI = SYSTEM / "system-e6e28b7552-view.html"
INKURI_JSON = SYSTEM / "system-e6e28b7552.json"
FORMULAS = SYSTEM / "system-9663016c02-view.html"
FORMULAS_JSON = SYSTEM / "system-9663016c02.json"

SOURCE = _EMBEDDED["SOURCE"]


def rows():
    out = []
    for n in range(0, 14):
        p = 0.070 - 0.005 * n  # %
        trials = round(100 / p)
        out.append(f"<tr><td>{n}</td><td>{p:.3f}%</td><td>約{trials:,}回</td></tr>")
    return "".join(out)


SECTION = _EMBEDDED["SECTION"]

FORMULA_SECTION = _EMBEDDED["FORMULA_SECTION"]


def insert(path: Path, section: str):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!-- encrypt-probability:start -->.*?<!-- encrypt-probability:end -->",
                  "", text, flags=re.S)
    for marker in ("<!-- cross-links:start -->", '<p class="src">出典', "</div></body>"):
        if marker in text:
            text = text.replace(marker, section + marker, 1)
            break
    path.write_text(text, encoding="utf-8")


def record(path: Path):
    d = json.loads(path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    if not any(s.get("url") == SOURCE["url"] for s in sources if isinstance(s, dict)):
        sources.append(SOURCE)
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    insert(INKURI, SECTION)
    insert(FORMULAS, FORMULA_SECTION)
    record(INKURI_JSON)
    record(FORMULAS_JSON)
    print("encrypt probability applied")


if __name__ == "__main__":
    main()
