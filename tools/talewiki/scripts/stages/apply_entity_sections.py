#!/usr/bin/env python3
"""Apply structured entity sections (data/context/entity-sections.json).

This replaces the legacy apply_talesdb_* HTML-insertion stages: the same
knowledge now lives as structured blocks in the entity document sections,
which is the chunk/RAG source, instead of marker-delimited HTML strings.
Sources and gaps recorded by the old stages are preserved per entry.
Idempotent: blocks written here carry sub="entity-sections:<heading>" and
are replaced on re-run; authored sections are left untouched. Legacy HTML
marker sections left in seed view files are removed so the old HTML does
not freeze alongside the structured sections.
"""
import json
import os
import re
from pathlib import Path

_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
DATA = json.loads((_DATA_DIR / "context" / "entity-sections.json")
                  .read_text(encoding="utf-8"))

LEGACY_MARKERS = (
    "talesdb", "talesdb-tables", "talesdb-pages", "talesdb-ability",
    "talesdb-equipment", "talesdb-bonus", "talesdb-skill",
    "talesdb-simulators",
)


def strip_legacy_html(path: Path):
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    original = text
    for marker in LEGACY_MARKERS:
        text = re.sub(rf"<!--\s*{marker}:start\s*-->.*?<!--\s*{marker}:end\s*-->",
                      "", text, flags=re.S)
    text = re.sub(r"<!--tp-->.*?<!--/tp-->", "", text, flags=re.S)
    if text != original:
        path.write_text(text, encoding="utf-8")


def apply_entry(kind: str, stem: str, heading, blocks, sources, gaps):
    json_path = _KNOWLEDGE_DIR / "views" / kind / f"{stem}.json"
    d = json.loads(json_path.read_text(encoding="utf-8"))
    if heading and blocks:
        sections = d.setdefault("sections", {})
        if not isinstance(sections, dict):
            raise SystemExit(f"sections is not a mapping: {json_path}")
        marker = f"entity-sections:{heading}"
        existing = sections.get(heading)
        kept = [b for b in existing
                if not (isinstance(b, dict) and b.get("sub") == marker)] \
            if isinstance(existing, list) else []
        sections[heading] = kept + [dict(block, sub=marker) for block in blocks]
    entity_sources = d["entity"].setdefault("sources", [])
    for source in sources:
        existing = [s for s in entity_sources
                    if isinstance(s, dict) and s.get("url") == source["url"]]
        if existing:
            for s in existing:
                s["name"] = source["name"]
                s["note"] = source["note"]
        else:
            entity_sources.append(source)
    entity_gaps = d["entity"].setdefault("gaps", [])
    for gap in gaps:
        if gap not in entity_gaps:
            entity_gaps.append(gap)
    json_path.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    strip_legacy_html(json_path.with_name(stem + "-view.html"))


def main():
    applied = 0
    for entry in DATA["entries"]:
        apply_entry(entry["kind"], entry["stem"], entry["heading"],
                    entry["blocks"], entry["sources"], entry["gaps"])
        applied += 1
    skill = DATA["characterSkill"]
    characters = 0
    for json_path in sorted((_KNOWLEDGE_DIR / "views" / "character")
                            .glob("character-*.json")):
        d = json.loads(json_path.read_text(encoding="utf-8"))
        name = d["entity"]["name"]
        count = skill["counts"].get(name)
        count_text = (f"本家韓国では{name}のスキルは{count}とされています。"
                      if count else
                      "本家韓国ではキャラクター19件を切り替えてスキルを確認する形です。")
        blocks = []
        for block in skill["templateBlocks"]:
            block = dict(block)
            if "text" in block:
                block["text"] = block["text"].replace("{count_text}", count_text)
            blocks.append(block)
        apply_entry("character", json_path.stem, skill["heading"], blocks,
                    skill["sources"], skill["gaps"])
        characters += 1
    if characters != 19:
        raise SystemExit(f"character views: {characters}")
    print(json.dumps({"entity_sections_matched": applied + characters},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
