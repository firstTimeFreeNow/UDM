#!/usr/bin/env python3
"""talesdb.xyz 実ブラウザ取得の数値表を知識ビューへ反映する（冪等）。

観測日2026-12-21。韓国語は日本版表記へ翻訳・再構成した。
週間SEED上限は日本版公式（コンテンツクリアSEED報酬について、2026-11-18更新）
で一般枠の基本60億・個別枠28億を確認した。talesdbの一般66億・合計94億は、
ルミナの回廊の回廊効果「週間SEED上限増加」（消費回廊ポイント300、最大10レベル、
1レベル当たり+6000万、最大+6億、2週間リセットの影響を受けず永続適用）で
基本60億を最大まで上げた66億（個別枠28億と合わせて94億）と一致するため、
基本60億＋回廊効果で最大66億という文脈で表示する（PixelWatch指摘2026-12-21）。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_tables"]
SYSTEM = HERE / "views" / "system"
CONTENT = HERE / "views" / "content"


def src(url, label):
    return (f'<p class="src">出典：<a href="{url}">{label}</a>'
            f'（2026-12-21観測）</p>')


def table(headers, rows):
    th = "".join(f"<th>{h}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{th}</tr>{trs}</table>"


HIT_ROWS = _EMBEDDED["HIT_ROWS"]

SECTIONS = _EMBEDDED["SECTIONS"]

# ルミナの回廊（content）側にも週間SEED上限の文脈を置き、Elsoと相互接続する
CONTENT_SECTIONS = _EMBEDDED["CONTENT_SECTIONS"]

URLS = _EMBEDDED["URLS"]


def insert(path: Path, section: str):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!-- talesdb-tables:start -->.*?<!-- talesdb-tables:end -->", "", text, flags=re.S)
    for marker in ("<!-- cross-links:start -->", '<p class="src">出典', "</div></body>"):
        if marker in text:
            text = text.replace(marker, section + marker, 1)
            break
    path.write_text(text, encoding="utf-8")


def record(stem: str, url: str, label: str):
    path = SYSTEM / f"{stem}.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    sources = d["entity"].setdefault("sources", [])
    if not any(s.get("url") == url for s in sources if isinstance(s, dict)):
        sources.append({"name": f"{label}（テイルズDB）", "type": "external",
                        "url": url, "observedAt": "2026-12-21",
                        "note": "韓国版ファンサイト。日本版表記へ翻訳して反映。"})
    if stem == "system-9918a26827":
        gaps = d["entity"].setdefault("gaps", [])
        old_note = ("talesdbの週間シード上限は一般66億・ルビコナ28億・合計94億だが、"
                    "日本版公式（2026-11-18更新）は一般60億・個別28億のため、"
                    "66億/94億は韓国版仕様として採用していない。")
        if old_note in gaps:
            gaps.remove(old_note)
        note = ("talesdbの週間シード上限（一般66億・個別28億・合計94億）は、"
                "日本版公式（2026-11-18更新）の基本60億に、ルミナの回廊の回廊効果"
                "「週間SEED上限増加」（最大+6億）を最大まで上げた値と一致する"
                "（PixelWatch指摘2026-12-21）。基本60億＋回廊効果で最大66億として表示する。")
        if note not in gaps:
            gaps.append(note)
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def patch_elso_context():
    """Elso本文中の基本60億表記にも回廊効果の文脈を添える（冪等）。"""
    path = SYSTEM / "system-9918a26827-view.html"
    text = path.read_text(encoding="utf-8")
    text = text.replace(
        "コンテンツクリアSEED週間最大60億SEED",
        "コンテンツクリアSEED週間上限は基本60億SEED（ルミナの回廊の回廊効果で最大66億SEED）")
    text = text.replace(
        "週間60億上限に含まれない個別報酬",
        "週間上限（基本60億SEED、回廊効果で最大66億SEED）に含まれない個別報酬")
    path.write_text(text, encoding="utf-8")


def main():
    patch_elso_context()
    for stem, section in SECTIONS.items():
        insert(SYSTEM / f"{stem}-view.html", section)
        record(stem, *URLS[stem])
    for stem, section in CONTENT_SECTIONS.items():
        insert(CONTENT / f"{stem}-view.html", section)
    print("talesdb tables applied")


if __name__ == "__main__":
    main()
