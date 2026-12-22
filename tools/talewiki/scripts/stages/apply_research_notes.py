#!/usr/bin/env python3
"""調査記録ノートを知識ビューへ取り込む（冪等）。

正データ: research-notes-data.json
統合ドキュメントの調査記録から結論・根拠・観測日・確度だけを抽出した
ノートを、対象実体のHTMLへセクション「調査記録」として描画する。
LLMが読むのはpacked→snapshotのチャンク（HTML本文由来）だけであり、
ビューJSONの構造化フィールドはpack段階で落ちるため、確度と根拠も
HTML本文に含める。JSON側には entity.researchNotes として同じ内容を残す。
再実行しても同じ結果になる（マーカー区間を置き換える）。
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
DATA = json.loads((_DATA_DIR / "context" / "research-notes-data.json").read_text(encoding="utf-8"))
MARK_START = "<!-- research-notes:start -->"
MARK_END = "<!-- research-notes:end -->"


def load_entities():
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
                cand = Path(str(f).replace(".json", "-view.html"))
                html_path = cand if cand.exists() else html_path
            out.setdefault(e["name"], []).append((Path(f), html_path, d))
    return out


def render(notes):
    labels = DATA["confidenceLabels"]
    parts = [MARK_START, "<h2>調査記録</h2>"]
    for n in notes:
        parts.append(f"<h3>{html_mod.escape(n['title'])}</h3>")
        parts.append(f"<p>{html_mod.escape(n['body'])}</p>")
        parts.append(
            f"<p class=\"src\">根拠：{html_mod.escape(n['basis'])}"
            f"（観測：{n['observed']}／確度：{labels[n['confidence']]}）</p>")
    parts.append(MARK_END)
    return "".join(parts)


def main():
    entities = load_entities()
    by_target = {}
    for n in DATA["notes"]:
        by_target.setdefault((n["target"], n["targetType"]), []).append(n)
    applied, missing = 0, []
    for (target, target_type), notes in by_target.items():
        hits = [h for h in entities.get(target, [])
                if h[2]["entity"].get("type") == target_type] \
            or entities.get(target, [])
        if not hits:
            missing.append(target)
            continue
        jf, hf, d = hits[0]
        d["entity"]["researchNotes"] = notes
        jf.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                      encoding="utf-8")
        if hf.exists():
            text = hf.read_text(encoding="utf-8")
            block = render(notes)
            if MARK_START in text:
                text = re.sub(re.escape(MARK_START) + r".*?" + re.escape(MARK_END),
                              lambda _: block, text, flags=re.S)
            elif "<!-- cross-links:start -->" in text:
                text = text.replace("<!-- cross-links:start -->",
                                    block + "<!-- cross-links:start -->", 1)
            elif "</div></body>" in text:
                text = text.replace("</div></body>", block + "</div></body>", 1)
            else:
                missing.append(target + "（HTML挿入先なし）")
                continue
            hf.write_text(text, encoding="utf-8")
        applied += len(notes)
    print(f"research notes applied: {applied} notes, "
          f"{len(by_target) - len(missing)} targets")
    if missing:
        print("MISSING:", missing)


if __name__ == "__main__":
    main()
