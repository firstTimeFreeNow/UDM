#!/usr/bin/env python3
"""仕様変更の事象と影響関係を知識ビューへ反映する（冪等）。

正データ: causal-events-data.json
確度は confirmed（断定）／inferred（弱める）／planned（因果を断定しない）。
根拠の無い因果は書かない。主語はテイルズウィーバー。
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
DATA = json.loads((_DATA_DIR / "context" / "causal-events-data.json").read_text(encoding="utf-8"))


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
    # 影響先ごとに集約（日付順）
    by_target = {}
    for ev in DATA["events"]:
        for imp in ev["impacts"]:
            by_target.setdefault((imp["target"], imp["targetType"]), []).append((ev, imp))
    applied = 0
    missing = []
    for (target, ttype), items in by_target.items():
        items.sort(key=lambda x: x[0]["date"])
        hits = [h for h in entities.get(target, [])
                if h[2]["entity"].get("type") == ttype] or entities.get(target, [])
        if not hits:
            missing.append(target)
            continue
        jf, hf, d = hits[0]
        records = [{
            "eventId": ev["id"], "date": ev["date"], "title": ev["title"],
            "confidence": imp["confidence"], "statement": imp["statement"],
            "alternative": imp.get("alternative"),
            "sourceUrls": ev["sourceUrls"],
        } for ev, imp in items]
        d["entity"]["causalEvents"] = records
        jf.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        if hf.exists():
            body = "".join(html_mod.escape(r["statement"]) for r in records)
            srcs = []
            for r in records:
                for u in r["sourceUrls"]:
                    if u not in srcs:
                        srcs.append(u)
            src = "、".join(f'<a href="{u}">出典</a>' for u in srcs)
            block = (f'<!-- causal-events:start -->'
                     f'<div class="card"><p>{body}</p>'
                     f'<p class="src">{src}</p></div>'
                     f'<!-- causal-events:end -->')
            text = hf.read_text(encoding="utf-8")
            text = re.sub(r"<!-- causal-events:start -->.*?<!-- causal-events:end -->",
                          "", text, flags=re.S)
            anchor = "<!-- cross-links:start -->"
            if anchor in text:
                text = text.replace(anchor, block + anchor, 1)
            elif "</div></body>" in text:
                text = text.replace("</div></body>", block + "</div></body>", 1)
            hf.write_text(text, encoding="utf-8")
        applied += 1
    print(f"causal events applied: {applied} targets, {len(DATA['events'])} events")
    for m in missing:
        print("MISSING:", m)


if __name__ == "__main__":
    main()
