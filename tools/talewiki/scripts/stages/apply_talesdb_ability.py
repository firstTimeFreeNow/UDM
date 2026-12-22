#!/usr/bin/env python3
"""talesdb.xyz のアビリティ71件を知識ビューへ反映する（冪等）。観測日2026-12-21。

取得結果の要点:
- 7種71件（古代精霊14・深淵14・喪失14・野性14・最上級ルーン石7・
  不死4・安息4）。
- 1〜10段階の段階別表は存在しない。基本効果が固定値か範囲表示で、
  追加効果は候補から各1つ付く形式。
- 既存の一般論「段階が上がるほど効果数値が大きくなる」
  （apply_talesdb_context.py のアビリティ節）はこの取得結果と
  食い違うため、本スクリプトがその節を取り除いて置き換える。
  build_single_file_viewer.py から apply_talesdb_context の後に呼ばれる。
- 日本版で名称が確認できるのは既存ビュー記載の「深淵のアビリティ」
  「喪失のアビリティ」まで。個別71件の日本版名称は対応が確定できない
  ため作らず、種別単位で置く。
- 既存の日本版表（部位別の名称・効果・費用）が正。talesdbの数値は
  本家韓国の値として区別して表示する。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_ability"]
STEM = "system-b9b396e600"  # アビリティ
URL = "https://talesdb.xyz/equipment/ability/"

SECTION = _EMBEDDED["SECTION"]

GAP = _EMBEDDED["GAP"]


def main():
    html_path = HERE / "views" / "system" / f"{STEM}-view.html"
    text = html_path.read_text(encoding="utf-8")
    # 旧・一般論の節（apply_talesdb_context が入れる）と前回分を取り除く
    text = re.sub(r"<!-- talesdb:start --><h2>アビリティの段階</h2>.*?"
                  r"<!-- talesdb:end -->", "", text, flags=re.S)
    text = re.sub(r"<!-- talesdb-ability:start -->.*?"
                  r"<!-- talesdb-ability:end -->", "", text, flags=re.S)
    for marker in ("<!-- cross-links:start -->", '<p class="src">出典',
                   "</div></body>"):
        if marker in text:
            text = text.replace(marker, SECTION + marker, 1)
            break
    html_path.write_text(text, encoding="utf-8")

    json_path = HERE / "views" / "system" / f"{STEM}.json"
    d = json.loads(json_path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    note = ("韓国版ファンサイト。アビリティ7種71件の基本効果・追加効果候補。"
            "1〜10段階の段階別表はない。数値は本家韓国の値として区別し、"
            "既存の日本版表を優先する。")
    existing = [s for s in sources
                if isinstance(s, dict) and s.get("url") == URL]
    if existing:
        for s in existing:
            s["name"] = "アビリティ一覧（テイルズDB）"
            s["note"] = note
    else:
        sources.append({
            "name": "アビリティ一覧（テイルズDB）", "type": "external",
            "url": URL, "observedAt": "2026-12-21", "note": note})
    gaps = d["entity"].setdefault("gaps", [])
    if GAP not in gaps:
        gaps.append(GAP)
    json_path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("talesdb ability applied")


if __name__ == "__main__":
    main()
