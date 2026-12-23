#!/usr/bin/env python3
"""略語alias・検索語彙・情勢情報を知識ビューへ反映する（冪等）。

- 正データ: abbreviations-context-data.json（出典・精度区分・観測日・期限付き）
- alias: 対象実体JSONの entity.aliases へ追加し、views/aliases-abbreviations.json
  をスナップショット再生成時に aliases.jsonl へマージする正として出力する。
- 語彙: 単一実体に紐づかない略語（N/H/EX/通貨等）は views/search-vocabulary.json
  へ出力し、検索・質問の語抽出で正式名へ展開する受け皿にする。
- 情勢情報: 対象ビューのHTMLへ <!-- context-notes:start --> ブロックで
  「現行の情勢」セクションを入れ、JSONの entity.contextNotes にも保持する。
  期限（expires）を過ぎた観測は表示しない。
再生成で戻らないよう、build_single_file_viewer.py から polish 前に呼ばれる。
"""
import glob
import html as html_mod
import json
import re
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
DATA = json.loads((_DATA_DIR / "context" / "abbreviations-context-data.json").read_text(encoding="utf-8"))
TODAY = os.environ.get("TALWIKI_REFERENCE_DATE", "2026-12-22")


def load_entities():
    """実体名 -> (jsonパス, htmlパス, dict) 。entity.name を持つJSONが対象。"""
    out = {}
    for f in glob.glob(str(VIEWS / "*" / "*.json")):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except Exception:
            continue
        e = d.get("entity") if isinstance(d, dict) else None
        if isinstance(e, dict) and e.get("name"):
            html_path = Path(f).with_suffix(".html")
            if not html_path.exists():
                # system/content等は -view.html 形式
                cand = Path(str(f).replace(".json", "-view.html"))
                html_path = cand if cand.exists() else html_path
            out.setdefault(e["name"], []).append((Path(f), html_path, d))
    return out


def main():
    entities = load_entities()
    missing = []

    # --- alias ---
    applied_aliases = []
    for a in DATA["aliases"]:
        hits = [h for h in entities.get(a["target"], [])
                if h[2]["entity"].get("type") == a["targetType"]] or entities.get(a["target"], [])
        if not hits:
            missing.append(f"alias {a['alias']} -> {a['target']}（実体なし）")
            continue
        for jf, _hf, d in hits[:1]:
            aliases = d["entity"].setdefault("aliases", [])
            if a["alias"] not in aliases:
                aliases.append(a["alias"])
            jf.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        applied_aliases.append(a)

    (VIEWS / "aliases-abbreviations.json").write_text(json.dumps({
        "generatedAt": DATA["generatedAt"],
        "note": "略語alias。スナップショット再生成時に aliases.jsonl へマージすること。"
                "confidence=single は単一出典のため参考扱い。",
        "sources": DATA["sources"],
        "aliases": applied_aliases,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    (VIEWS / "search-vocabulary.json").write_text(json.dumps({
        "generatedAt": DATA["generatedAt"],
        "note": "単一実体に紐づかない略語・概念語。検索・質問の語抽出で expansion へ展開する。",
        "sources": DATA["sources"],
        "vocabulary": DATA["vocabulary"],
        "held": DATA["held"],
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    # --- 情勢情報 ---
    notes_by_target = {}
    for n in DATA["contextNotes"]:
        if n["expires"] >= TODAY:
            notes_by_target.setdefault((n["target"], n["targetType"]), []).append(n)
    applied_notes = 0
    for (target, ttype), notes in notes_by_target.items():
        hits = [h for h in entities.get(target, [])
                if h[2]["entity"].get("type") == ttype] or entities.get(target, [])
        if not hits:
            missing.append(f"context {target}（実体なし）")
            continue
        jf, hf, d = hits[0]
        d["entity"]["contextNotes"] = notes
        jf.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        if hf.exists():
            cards = "".join(
                f"<h3>{html_mod.escape(n['title'])}</h3><p>{html_mod.escape(n['body'])}</p>"
                f"<p class=\"src\">観測：{n['observed']}／出典："
                + "、".join(f"<a href=\"{u}\">公式告知</a>" for u in n["sourceUrls"])
                + ("（参考観測）" if n["confidence"] == "single" else "") + "</p>"
                for n in notes)
            block = ("<!-- context-notes:start -->\n<h2>現行の情勢</h2>\n"
                     f"<div class=\"card\">{cards}</div>\n<!-- context-notes:end -->\n")
            text = hf.read_text(encoding="utf-8")
            text = re.sub(r"<!-- context-notes:start -->.*?<!-- context-notes:end -->\n?",
                          "", text, flags=re.S)
            anchor = "<!-- cross-links:start -->"
            if anchor in text:
                text = text.replace(anchor, block + anchor, 1)
            elif "</div></body>" in text:
                text = text.replace("</div></body>", block + "</div></body>", 1)
            hf.write_text(text, encoding="utf-8")
        applied_notes += len(notes)

    print(f"aliases applied: {len(applied_aliases)} / {len(DATA['aliases'])}")
    print(f"vocabulary: {len(DATA['vocabulary'])}, held: {len(DATA['held'])}")
    print(f"context notes applied: {applied_notes}")
    for m in missing:
        print("MISSING:", m)


if __name__ == "__main__":
    main()
