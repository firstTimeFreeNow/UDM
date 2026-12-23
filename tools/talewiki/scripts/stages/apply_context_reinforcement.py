#!/usr/bin/env python3
"""情勢・相場・難易度・コンテンツ評価を文脈に自然に混ぜて補強する（冪等）。

正データ: context-reinforcement-data.json
主語はテイルズウィーバー。「現場の声」とは書かず、事実と観測を
セクションで分断しない。精度は断定の強さで表す。
既存の「現行の情勢」見出しは「実際のゲームでは」へ寄せる。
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
DATA = json.loads((_DATA_DIR / "context" / "context-reinforcement-data.json").read_text(encoding="utf-8"))
TODAY = os.environ.get("TALWIKI_REFERENCE_DATE", "2026-12-22")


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


def main():
    entities = load_entities()
    applied = 0
    missing = []
    # 既存情勢セクションの見出しを文脈寄りにする
    for hf in glob.glob(str(VIEWS / "*" / "*.html")):
        p = Path(hf)
        text = p.read_text(encoding="utf-8")
        if "<h2>現行の情勢</h2>" in text:
            p.write_text(text.replace("<h2>現行の情勢</h2>", "<h2>実際のゲームでは</h2>"),
                         encoding="utf-8")
    for n in DATA["notes"]:
        if n["expires"] < TODAY:
            continue
        hits = [h for h in entities.get(n["target"], [])
                if h[2]["entity"].get("type") == n["targetType"]] or entities.get(n["target"], [])
        if not hits:
            missing.append(n["target"])
            continue
        jf, hf, d = hits[0]
        notes = d["entity"].setdefault("contextNotes", [])
        notes = [x for x in notes if x.get("title") != n["title"]]
        notes.append(n)
        d["entity"]["contextNotes"] = notes
        d["entity"]["priceYardstick"] = DATA["priceYardstick"]
        jf.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        if hf.exists():
            src = "、".join(f'<a href="{u}">出典</a>' for u in n["sourceUrls"])
            block = (f'<!-- context-reinforcement:{html_mod.escape(n["title"])}:start -->'
                     f'<div class="card"><p>{html_mod.escape(n["body"])}</p>'
                     f'<p class="src">観測：{n["observed"]}／{src}</p></div>'
                     f'<!-- context-reinforcement:{html_mod.escape(n["title"])}:end -->')
            text = hf.read_text(encoding="utf-8")
            text = re.sub(r"<!-- context-reinforcement:" + re.escape(html_mod.escape(n["title"]))
                          + r":start -->.*?<!-- context-reinforcement:"
                          + re.escape(html_mod.escape(n["title"])) + r":end -->", "", text, flags=re.S)
            anchor = "<!-- cross-links:start -->"
            if anchor in text:
                text = text.replace(anchor, block + anchor, 1)
            elif "</div></body>" in text:
                text = text.replace("</div></body>", block + "</div></body>", 1)
            hf.write_text(text, encoding="utf-8")
        applied += 1
    print(f"context reinforcement applied: {applied}")
    for m in missing:
        print("MISSING:", m)


if __name__ == "__main__":
    main()
