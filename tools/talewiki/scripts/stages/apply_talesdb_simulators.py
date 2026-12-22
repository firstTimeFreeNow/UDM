#!/usr/bin/env python3
"""talesdb.xyz シミュレーター表を知識ビューへ反映する（冪等）。

観測日2026-12-21。韓国語は日本版表記へ翻訳・再構成した。
「シエナ気運」は日本版の呼び方ではないため使わず、「シエナのオーラ」の
追加オプションとして書く。ウォン建て価格は採用しない。

競合の扱い（既存データを優先）:
- シエナのオーラ増幅とテシスコアのコア強化は、talesdbの成功率・材料が
  既存ビューの日本版表と異なる。本家韓国のシミュレーション値として
  区別して置き、日本版の数値としては扱わない。
- 装備強化+12〜+15の成功率は既存表と一致する。SEED費用は既存表の
  日本版費用（Lv310で930万/1,007.5万/1,085万）の80%で、
  韓国サーバー費用として区別する。
- シエナのオーラ追加オプションの確率・数値範囲は既存表と一致する。
  再設定費用は既存表を正とし、還流の書は100万SEEDまたは150ELSO、
  精還の書は1億SEEDまたは15,000ELSOとする。
- 染色のRGB指定は本家韓国のシミュレーションの色合わせ方式であり、
  日本版の染色剤による染色とは区別して置く。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_simulators"]
SYSTEM = HERE / "views" / "system"


def src(url, label):
    return (f'<p class="src">出典：<a href="{url}">{label}</a>'
            f'（2026-12-21観測）</p>')


def table(headers, rows):
    th = "".join(f"<th>{h}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>"
                  for r in rows)
    return f"<table><tr>{th}</tr>{trs}</table>"


SECTIONS = _EMBEDDED["SECTIONS"]

URLS = _EMBEDDED["URLS"]

GAPS = _EMBEDDED["GAPS"]


def insert(path: Path, section: str):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!-- talesdb-simulators:start -->.*?"
                  r"<!-- talesdb-simulators:end -->", "", text, flags=re.S)
    for marker in ("<!-- cross-links:start -->", '<p class="src">出典',
                   "</div></body>"):
        if marker in text:
            text = text.replace(marker, section + marker, 1)
            break
    path.write_text(text, encoding="utf-8")


def record(stem: str):
    path = SYSTEM / f"{stem}.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    for url, label in URLS[stem]:
        if not any(s.get("url") == url for s in sources
                   if isinstance(s, dict)):
            sources.append({
                "name": f"{label}（テイルズDB）", "type": "external",
                "url": url, "observedAt": "2026-12-21",
                "note": "韓国版ファンサイト。日本版表記へ翻訳して反映。"})
    if stem in GAPS:
        gaps = d["entity"].setdefault("gaps", [])
        if GAPS[stem] not in gaps:
            gaps.append(GAPS[stem])
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                    encoding="utf-8")


def main():
    for stem, section in SECTIONS.items():
        insert(SYSTEM / f"{stem}-view.html", section)
        record(stem)
    print("talesdb simulators applied")


if __name__ == "__main__":
    main()
