#!/usr/bin/env python3
"""talesdb.xyz の6ページ（レリック/ハンマー/箱/クラウン/ソウルリンク/エタ情報）
を知識ビューへ反映する（冪等）。観測日2026-12-21。

日本版表記に合わせ、ウォン建て価格は採用しない。
競合の扱い（既存データを優先）:
- クラウン: 日本版クラウンシステム（評価・ランク・名声交換）を主とし、
  talesdbの1〜20段階・戦闘力%は本家韓国の参考として小さく添える。
  日本版と韓国版を並べて話す形にしない（PixelWatch承認 2026-12-21）。
- エタ: 既存の成長表（必要経験値・SEED・経験の聖水・突破素材）が正。
  talesdbの合計・区間表はその集計として置き、素材名は日本版表記に寄せる。
- 課金箱: 日本版現行の「ゼリーキングボックス Ver.Ⅰ」を正とし、
  確率は日本版では開示されていないため、本家韓国のトゥートゥー箱の
  開示値を、日本版も同じと見られる旨を弱めた断定で置く。
  公式開示としては断定しない。
- 神鳥レリック付加オプション計算方式は公式計算式がなく、
  シミュレーターの仮定である旨を明記する。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_pages"]
SYSTEM = HERE / "views" / "system"


def src(url, label):
    return f'<p class="src"><a href="{url}">{label}</a> 2026-12-21観測</p>'


def table(headers, rows):
    th = "".join(f"<th>{h}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>"
                  for r in rows)
    return f"<table><tr>{th}</tr>{trs}</table>"


SECTIONS = _EMBEDDED["SECTIONS"]

URLS = _EMBEDDED["URLS"]

# 日本版公式の課金箱出典（テイルズDBではないため分けて記録する）
OFFICIAL_URLS = _EMBEDDED["OFFICIAL_URLS"]

GAPS = _EMBEDDED["GAPS"]


def insert(path: Path, section: str):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!--\s*talesdb-pages:start\s*-->.*?"
                  r"<!--\s*talesdb-pages:end\s*-->", "", text, flags=re.S)
    text = re.sub(r"<!--tp-->.*?<!--/tp-->", "", text, flags=re.S)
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
        name = f"{label}（テイルズDB）"
        note = "韓国版ファンサイト。日本版表記へ翻訳して反映。"
        if url.endswith("/info/crown/"):
            note = ("韓国版ファンサイト。本家韓国の段階制クラウンの参考。"
                    "日本版クラウン（評価・ランク・名声交換）が主。")
        if url.endswith("/simulator/kit/"):
            note = ("韓国版ファンサイト。本家韓国のトゥートゥー箱の開示確率。"
                    "日本版の課金箱の確率は開示されておらず、"
                    "同じと見られる旨を弱めた断定で表示した。")
        existing = [s for s in sources
                    if isinstance(s, dict) and s.get("url") == url]
        if existing:
            # 旧表記が残らないよう出典名・注記を更新する
            for s in existing:
                s["name"] = name
                s["note"] = note
        else:
            sources.append({
                "name": name, "type": "external",
                "url": url, "observedAt": "2026-12-21", "note": note})
    for url, name, note in OFFICIAL_URLS.get(stem, []):
        existing = [s for s in sources
                    if isinstance(s, dict) and s.get("url") == url]
        if existing:
            for s in existing:
                s["name"] = name
                s["note"] = note
        else:
            sources.append({
                "name": name, "type": "official",
                "url": url, "observedAt": "2026-12-21", "note": note})
    if stem in GAPS:
        gaps = d["entity"].setdefault("gaps", [])
        # 旧扱いの記録を除く（同じ集計の旧文面は新しい文面へ置き換える）
        gaps[:] = [g for g in gaps
                   if not ((g.startswith("talesdbのエタ必要量集計")
                            or g.startswith("talesdbのクラウン"))
                           and g != GAPS[stem])]
        if GAPS[stem] not in gaps:
            gaps.append(GAPS[stem])
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                    encoding="utf-8")


def main():
    for stem, section in SECTIONS.items():
        insert(SYSTEM / f"{stem}-view.html", section)
        record(stem)
    print("talesdb pages applied")


if __name__ == "__main__":
    main()
