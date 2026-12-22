#!/usr/bin/env python3
"""talesdb.xyz の装備376件の構造を知識ビューへ反映する（冪等）。観測日2026-12-21。

取得結果の要点:
- 376件、6区分（武器155・手首55・鎧61・装備セット25・
  アーティファクト60・効果20）、分類60種。
- ステータス表は固定9行（突き、斬り、物理防御、魔法攻撃、魔法防御、
  命中、回避、敏捷、クリティカル）、列はMIN/MAX/LIMIT/限界（LIMIT-MAX）。
- 数値パターン：武器・手首・鎧は主ステータスのMIN-MAX幅10、
  補助ステータス幅2〜3、LIMITはMAXより大きく離れる。
  装備セットは主5ステータス60-70/100等。
  アーティファクト・効果は原則MIN=MAXの固定値、LIMIT255等。
- 係数は系列セレクタ4種または6種で、基本（MAX時構成）・中間行・
  +限界行の最大3行。材料は材料名（個数）の列挙で代表4種構成、
  アーティファクト・効果は材料なし。
- 全376件の個別値は列挙されていないため、構造・区分・代表・
  パターンとして入れる。個別値は推測で作らない。
- 既存itemビュー327件の日本版数値が正。主ステータス幅10は既存の
  日本版数値（例：アクィルスアックス斬り238-248、
  アクィルスアーマー物理防御197-207）とも一致する。
  talesdbの区分・LIMIT・係数は本家韓国の値として区別して表示する。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_equipment"]
STEM = "system-f62877af60"  # 装備システム
URL = "https://talesdb.xyz/equipment/"

SECTION = _EMBEDDED["SECTION"]

GAP = _EMBEDDED["GAP"]


def main():
    html_path = HERE / "views" / "system" / f"{STEM}-view.html"
    text = html_path.read_text(encoding="utf-8")
    text = re.sub(r"<!-- talesdb-equipment:start -->.*?"
                  r"<!-- talesdb-equipment:end -->", "", text, flags=re.S)
    for marker in ("<!-- causal-events:start -->",
                   "<!-- cross-links:start -->",
                   '<p class="src">出典', "</div></body>"):
        if marker in text:
            text = text.replace(marker, SECTION + marker, 1)
            break
    html_path.write_text(text, encoding="utf-8")

    json_path = HERE / "views" / "system" / f"{STEM}.json"
    d = json.loads(json_path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    note = ("韓国版ファンサイト。装備376件・6区分・分類60種の構造、"
            "MIN/MAX/LIMIT/限界の表、係数と材料の付き方。"
            "全件の個別値は列挙されていないため構造として反映し、"
            "既存itemビューの日本版数値を優先する。")
    existing = [s for s in sources
                if isinstance(s, dict) and s.get("url") == URL]
    if existing:
        for s in existing:
            s["name"] = "装備一覧（テイルズDB）"
            s["note"] = note
    else:
        sources.append({
            "name": "装備一覧（テイルズDB）", "type": "external",
            "url": URL, "observedAt": "2026-12-21", "note": note})
    gaps = d.setdefault("gaps", [])
    if GAP not in gaps:
        gaps.append(GAP)
    json_path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("talesdb equipment applied")


if __name__ == "__main__":
    main()
