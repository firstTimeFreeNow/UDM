#!/usr/bin/env python3
"""感情隔離室の確定仕様と新規実体5件を反映する（冪等）。

正データは data/context/kanjo-entities-data.json。
出典は公式「感情隔離室」実装のお知らせ（2026-12-22）。
"""
import html as html_mod
import json
import os
from pathlib import Path

_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
VIEWS = _KNOWLEDGE_DIR / "views"
DATA = json.loads((_DATA_DIR / "context" / "kanjo-entities-data.json")
                  .read_text(encoding="utf-8"))


def render_html(entity, sections):
    body = ""
    for heading, blocks in sections.items():
        body += f'<div class="card"><h2>{html_mod.escape(heading)}</h2>'
        for b in blocks:
            if b.get("sub"):
                body += f"<h3>{html_mod.escape(b['sub'])}</h3>"
            if b.get("text"):
                body += f"<p>{html_mod.escape(b['text'])}</p>"
            if b.get("list"):
                body += "<ul>" + "".join(
                    f"<li>{html_mod.escape(str(x))}</li>" for x in b["list"]) + "</ul>"
            if b.get("table"):
                rows = ""
                for i, r in enumerate(b["table"]):
                    tag = "th" if i == 0 else "td"
                    rows += "<tr>" + "".join(
                        f"<{tag}>{html_mod.escape(str(c))}</{tag}>"
                        for c in r) + "</tr>"
                body += f"<table>{rows}</table>"
        body += "</div>"
    src = ""
    for s in entity.get("sources") or []:
        if s.get("url"):
            src += (f'<li><a href="{html_mod.escape(s["url"])}">'
                    f'{html_mod.escape(s["name"])}</a></li>')
        else:
            src += f"<li>{html_mod.escape(s['name'])}</li>"
    if src:
        body += f'<div class="card"><h2>出典</h2><ul>{src}</ul></div>'
    return ('<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html_mod.escape(entity['name'])}</title></head><body>"
            f'<div class="wrap"><h1>{html_mod.escape(entity["name"])}</h1>'
            f"<p>{html_mod.escape(entity.get('summary') or '')}</p>{body}"
            "</div></body></html>\n")


def load_views():
    by = {}
    for jf in sorted(VIEWS.glob("*/*.json")):
        try:
            d = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        e = d.get("entity") or {}
        if e.get("name"):
            by.setdefault((e.get("type"), e["name"]), (jf, d))
    return by


def main():
    by = load_views()
    changed = 0
    for spec in DATA["newEntities"]:
        entity = spec["entity"]
        key = (entity["type"], entity["name"])
        if key in by:
            jf, d = by[key]
        else:
            jf = VIEWS / entity["type"] / f"{spec['slug']}.json"
            jf.parent.mkdir(parents=True, exist_ok=True)
            d = {}
        new_d = {"entity": entity, "sections": spec["sections"],
                 "acquisition": spec.get("acquisition") or [],
                 "relations": spec.get("relations") or [],
                 "gaps": spec.get("gaps") or []}
        if d != new_d:
            jf.write_text(json.dumps(new_d, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            changed += 1
        hf = jf.with_suffix(".html")
        rendered = render_html(entity, spec["sections"])
        if not hf.exists():
            hf.write_text(rendered, encoding="utf-8")
            changed += 1
        by[key] = (jf, new_d)
    for spec in DATA["updates"]:
        hit = by.get((spec["type"], spec["name"]))
        if not hit:
            continue
        jf, d = hit
        before = json.dumps(d, ensure_ascii=False, sort_keys=True)
        if spec.get("summary"):
            d.setdefault("entity", {})["summary"] = spec["summary"]
        sections = d.setdefault("sections", {})
        for heading, blocks in (spec.get("sections") or {}).items():
            sections[heading] = blocks
        removes = spec.get("removeGapContains") or []
        gaps = [g for g in d.get("gaps") or []
                if not any(r in g for r in removes)]
        for g in spec.get("gaps") or []:
            if g not in gaps:
                gaps.append(g)
        d["gaps"] = gaps
        sources = d.setdefault("entity", {}).setdefault("sources", [])
        for s in spec.get("sources") or []:
            if not any(x.get("url") == s.get("url") for x in sources):
                sources.append(s)
        if json.dumps(d, ensure_ascii=False, sort_keys=True) != before:
            jf.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            changed += 1
    print(f"kanjo entities: {changed} updated")


if __name__ == "__main__":
    main()
