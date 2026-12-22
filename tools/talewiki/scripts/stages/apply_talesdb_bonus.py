#!/usr/bin/env python3
"""talesdb.xyz の付加オプション526件の構造を知識ビューへ反映する（冪等）。

観測日2026-12-21。
- 526件＝一般496件＋スクロール30件（スクロールは全てスペシャル、
  装備レベル〜310、No.561〜590）。
- 最小／最大はオプション文に埋め込まれ、出現確率の列はない。
  talesdbに個別出現確率%は掲載されていないため、推測で作らない。
- 既存の一般論「等級が上がるほど出現確率は下がる」
  「期待試行回数（1÷出現確率）」（apply_talesdb_context.py の
  付加オプション節）は個別確率が取得できない前提と食い違うため、
  本スクリプトがその節を取り除いて置き換える。
  apply_talesdb_tables.py の「付加オプションの区分」節（部位9区分・等級4区分・
  同一カテゴリ重複なし・範囲内均一）は本節が上位互換のため合わせて置き換える。
  build_single_file_viewer.py から apply_talesdb_context の後に呼ばれる。
- 既存の日本版データが正。talesdbの件数・区分は本家韓国の構造として
  区別して表示する。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_bonus"]
STEM = "system-8d4613a0b6"  # ランダムオプション
URL = "https://talesdb.xyz/equipment/bonus/"

SECTION = _EMBEDDED["SECTION"]

GAP = _EMBEDDED["GAP"]


def main():
    html_path = HERE / "views" / "system" / f"{STEM}-view.html"
    text = html_path.read_text(encoding="utf-8")
    # 旧・一般論の節（apply_talesdb_context が入れる）と前回分を取り除く
    text = re.sub(r"<!-- talesdb:start --><h2>付加オプションの確率の見方</h2>.*?"
                  r"<!-- talesdb:end -->", "", text, flags=re.S)
    text = re.sub(r"<!-- talesdb-bonus:start -->.*?"
                  r"<!-- talesdb-bonus:end -->", "", text, flags=re.S)
    for marker in ("<!-- cross-links:start -->", '<p class="src">出典',
                   "</div></body>"):
        if marker in text:
            text = text.replace(marker, SECTION + marker, 1)
            break
    html_path.write_text(text, encoding="utf-8")

    json_path = HERE / "views" / "system" / f"{STEM}.json"
    d = json.loads(json_path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    note = ("韓国版ファンサイト。付加オプション526件（一般496＋スクロール30）の"
            "部位・等級・カテゴリ構造。個別出現確率%は掲載されておらず取得できない。"
            "件数・区分は本家韓国の構造として区別し、既存の日本版データを優先する。")
    existing = [s for s in sources
                if isinstance(s, dict) and s.get("url") == URL]
    if existing:
        for s in existing:
            s["name"] = "付加オプション一覧（テイルズDB）"
            s["note"] = note
    else:
        sources.append({
            "name": "付加オプション一覧（テイルズDB）", "type": "external",
            "url": URL, "observedAt": "2026-12-21", "note": note})
    gaps = d["entity"].setdefault("gaps", [])
    if GAP not in gaps:
        gaps.append(GAP)
    json_path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("talesdb bonus applied")


if __name__ == "__main__":
    main()
