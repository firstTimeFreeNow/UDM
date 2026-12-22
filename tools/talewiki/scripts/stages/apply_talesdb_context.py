#!/usr/bin/env python3
"""talesdb.xyz（韓国版ファンサイト）の仕様情報を知識ビューへ反映する（冪等）。

観測日2026-12-21。サービス終了予定は2027-01-31（当初の2026-12-31から変更の案内）。
サイトは人間確認を要求しテキスト取得では405になるため、実ブラウザ巡回で
取得できた範囲（カテゴリ構成・仕様の骨格・確定した式）のみを反映する。
数値表本文が取得できない項目は推測で入れず、talesdb-context-data.json の
held に分けて記録する。ウォン建て価格、韓国版固有の日程・イベントは採用しない。
既存データと数値が競合する場合は既存データを優先する（今回の照合で競合なし）。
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
                       .read_text(encoding="utf-8"))["apply_talesdb_context"]
SYSTEM = HERE / "views" / "system"
DATA = json.loads((_DATA_DIR / "context" / "talesdb-context-data.json").read_text(encoding="utf-8"))


def src(url, label):
    return (f'<p class="src">出典：<a href="{url}">{label}</a>'
            f'（2026-12-21観測）</p>')


SECTIONS = _EMBEDDED["SECTIONS"]

# 出典記録のみ追加するビュー（既存本文と照合し競合なし）
SOURCE_ONLY = _EMBEDDED["SOURCE_ONLY"]


def insert(path: Path, section: str):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!-- talesdb:start -->.*?<!-- talesdb:end -->", "", text, flags=re.S)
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
        sources.append({
            "name": f"{label}（テイルズDB）",
            "type": "external",
            "url": url,
            "observedAt": "2026-12-21",
            "note": DATA["source"]["note"],
        })
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


URLS = _EMBEDDED["URLS"]


def main():
    for stem, section in SECTIONS.items():
        insert(SYSTEM / f"{stem}-view.html", section)
        record(stem, *URLS[stem])
    for stem, (url, label) in SOURCE_ONLY.items():
        record(stem, url, label)
    print("talesdb context applied")


if __name__ == "__main__":
    main()
