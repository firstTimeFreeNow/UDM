#!/usr/bin/env python3
"""talesdb.xyz のスキル情報の構造を知識ビューへ反映する（冪等）。観測日2026-12-21。

取得結果の要点（全19キャラ全件列挙ではないため、構造・パターンとして入れる。
個別値は推測で作らない）:
- キャラ選択19件で切り替わる。出典はNexon CDNスキル案内（2026-10-22更新）。
  件数例：ルシアン威力あり21/全33、ティチエル30/55、ジョシュア16/35。
- スキルカード：名前、変更バッジ、参照ステータスタグ
  [MR][INT][STAB][HACK][STAB+HACK][DEF]、種別パッシブ/トグル/アクティブ、
  対象・射程・効果範囲。
- 数値表：攻撃基本形はレベル/習得レベル/威力(%)/打撃回数/
  クリティカル倍率(%)/係数(%)/中ディレイ(s)の7列、原則極限N1行。
  係数=威力×クリティカル倍率で、打撃回数は含まれない。
- 非攻撃は3列＋副表、パッシブは表なし固定値、マスタリーは番号行ごとに
  3択で数値表なし。

既存の日本版スキル性能一覧表（倍率×段数・Cri倍）が正。talesdbの係数は
打撃回数を含まない点で既存表の総倍率と定義が異なるため、本家韓国の
表の見方として区別して表示し、日本版の数値としては採用しない。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_skill"]
URL = "https://talesdb.xyz/info/skill/"
FORMULA_STEM = "system-9663016c02"  # 計算式まとめ

# 件数が確認できたキャラのみ（威力あり/全件）。他キャラは作らない。
COUNTS = _EMBEDDED["COUNTS"]

GAP = _EMBEDDED["GAP"]

SOURCE_NOTE = _EMBEDDED["SOURCE_NOTE"]


def character_section(name):
    count = COUNTS.get(name)
    count_text = (
        f"本家韓国では{name}のスキルは{count}とされています。"
        if count else
        "本家韓国ではキャラクター19件を切り替えてスキルを確認する形です。"
    )
    return _EMBEDDED["CHARACTER_SECTION_TEMPLATE"].format(
        count_text=count_text, URL=URL)


FORMULA_SECTION = _EMBEDDED["FORMULA_SECTION"]


def apply_to(html_path, json_path, section):
    text = html_path.read_text(encoding="utf-8")
    text = re.sub(r"<!-- talesdb-skill:start -->.*?<!-- talesdb-skill:end -->",
                  "", text, flags=re.S)
    for marker in ("<!-- cross-links:start -->", "<h2>出典・鮮度</h2>",
                   '<p class="src">出典', "</div></body>"):
        if marker in text:
            text = text.replace(marker, section + marker, 1)
            break
    else:
        raise SystemExit(f"insertion marker not found: {html_path}")
    html_path.write_text(text, encoding="utf-8")

    d = json.loads(json_path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    existing = [s for s in sources
                if isinstance(s, dict) and s.get("url") == URL]
    if existing:
        for s in existing:
            s["name"] = "スキル情報（テイルズDB）"
            s["note"] = SOURCE_NOTE
    else:
        sources.append({
            "name": "スキル情報（テイルズDB）", "type": "external",
            "url": URL, "observedAt": "2026-12-21", "note": SOURCE_NOTE})
    gaps = d["entity"].setdefault("gaps", [])
    if GAP not in gaps:
        gaps.append(GAP)
    json_path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")


def main():
    char_dir = HERE / "views" / "character"
    applied = []
    for json_path in sorted(char_dir.glob("character-*.json")):
        d = json.loads(json_path.read_text(encoding="utf-8"))
        name = d["entity"]["name"]
        html_path = json_path.with_name(json_path.stem + "-view.html")
        apply_to(html_path, json_path, character_section(name))
        applied.append(name)
    assert len(applied) == 19, f"character views: {len(applied)}"

    apply_to(HERE / "views" / "system" / f"{FORMULA_STEM}-view.html",
             HERE / "views" / "system" / f"{FORMULA_STEM}.json",
             FORMULA_SECTION)
    print(f"talesdb skill applied: character {len(applied)}, formula 1")


if __name__ == "__main__":
    main()
