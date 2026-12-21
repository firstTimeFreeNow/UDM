#!/usr/bin/env python3
"""Convert the packed TaleWiki knowledge data into a snapshot directory.

Input (current Git-bundled format, read-only):
  apps/web/public/talewiki-data/knowledge-index.txt   base64+gzip JSON index
  apps/web/public/talewiki-data/knowledge/bundle-*.txt base64+gzip bodies
  apps/web/public/talewiki-data/index.txt             article index (optional)

Output: a snapshot directory (manifest.json + JSONL, see
snapshot-format.md). The generated snapshot is data, not code: write it
outside the repository (e.g. /tmp) and upload it to object storage; never
commit it.

Knowledge views become public entities with a structured view document,
section chunks, categories, aliases and `related` relations extracted from
internal view links. The optional article index adds thin search_only /
archive entities (no views or chunks) so old and archive pages stay out of
public visibility. Structured facts/variants are not present in the packed
HTML, so facts.jsonl and variants.jsonl are emitted empty by this converter.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import re
import sys
import tarfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from talewiki_snapshot import (  # noqa: E402
    content_hash, normalize, relation_natural_key, slugify,
    validate_snapshot, write_snapshot,
)

KIND_TO_TYPE = {
    "レシピ": "recipe", "アイテム": "item", "NPC": "npc", "場所": "place",
    "モンスター": "monster", "クエスト": "quest", "コンテンツ": "content",
    "システム": "system", "キャラクター": "character",
    "ライセンススキル": "skill", "スキル": "skill",
}
CATEGORY_TO_TYPE = {
    "アイテム・装備": "item", "モンスター": "monster", "NPC・好感度": "npc",
    "イベント": "content", "システム・仕組み": "system", "場所": "place",
    "クエスト・ストーリー": "quest", "スキル・育成": "skill",
    "旧情報（資料）": "system",
}
SUBCATEGORY_PATH = {"ライセンススキル": "skill/license"}
FRESHNESS_MAP = {
    "現行": "current", "準現行": "near_current", "時期不明": "unknown",
    "旧情報": "old", "旧情報（資料）": "archive",
}
REACH_MAP = {"主流層": "mainstream", "最上位層": "top", "汎用": "general"}
INTERNAL_LINK = re.compile(r"^/talewiki/view/\?p=([A-Za-z0-9]+)$")
INTERNAL_LINK_SEARCH = re.compile(r"/talewiki/view/\?p=([A-Za-z0-9]+)")
CHUNK_MAX_CHARS = 2400


def freshness_of(value):
    if value in FRESHNESS_MAP:
        return FRESHNESS_MAP[value]
    if value and value.startswith("資料"):
        return "archive"
    return "unknown"


def reach_of(value):
    return REACH_MAP.get(value, "general")


def load_packed(path: Path):
    return json.loads(gzip.decompress(base64.b64decode(path.read_bytes().strip())))


# --- minimal HTML tree -------------------------------------------------------

class Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag, attrs):
        self.tag = tag
        self.attrs = dict(attrs)
        self.children = []  # Node | str


class TreeParser(HTMLParser):
    VOID = {"br", "img", "hr", "input", "meta", "link"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", [])
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def node_text(node) -> str:
    if isinstance(node, str):
        return node
    if "badge" in (node.attrs.get("class") or ""):
        return ""
    if node.tag == "br":
        return "\n"
    parts = [node_text(child) for child in node.children]
    text = "".join(parts)
    if node.tag in ("p", "li", "tr", "h1", "h2", "h3", "h4", "div"):
        text += "\n"
    return text


def clean_text(text: str) -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def link_refs(node, id_to_key):
    refs = []

    def walk(item):
        if isinstance(item, str):
            return
        if item.tag == "a":
            match = INTERNAL_LINK.match(item.attrs.get("href") or "")
            if match and match.group(1) in id_to_key:
                key = id_to_key[match.group(1)]
                if key not in refs:
                    refs.append(key)
        for child in item.children:
            walk(child)

    walk(node)
    return refs


def table_rows(node):
    rows = []

    def walk(item):
        if isinstance(item, str):
            return
        if item.tag == "tr":
            cells = [clean_text(node_text(cell)) for cell in item.children
                     if isinstance(cell, Node) and cell.tag in ("th", "td")]
            if any(cells):
                rows.append(cells)
            return
        for child in item.children:
            walk(child)

    walk(node)
    return rows


def blocks_from(node, id_to_key):
    """Yield (kind, payload) where kind is heading2/heading3/block."""
    for child in node.children:
        if isinstance(child, str):
            if child.strip():
                yield "block", {"type": "paragraph", "text": clean_text(child)}
            continue
        if "badge" in (child.attrs.get("class") or ""):
            continue
        if child.tag == "h1":
            continue
        if child.tag in ("h2", "h3", "h4"):
            heading = clean_text(node_text(child))
            if heading:
                yield ("heading2" if child.tag == "h2" else "heading3"), heading
        elif child.tag == "p":
            text = clean_text(node_text(child))
            if text:
                block = {"type": "paragraph", "text": text}
                refs = link_refs(child, id_to_key)
                if refs:
                    block["entityIds"] = refs
                yield "block", block
        elif child.tag in ("ul", "ol"):
            items = [clean_text(node_text(li)) for li in child.children
                     if isinstance(li, Node) and li.tag == "li"]
            items = [item for item in items if item]
            if items:
                block = {"type": "list", "items": items}
                refs = link_refs(child, id_to_key)
                if refs:
                    block["entityIds"] = refs
                yield "block", block
        elif child.tag == "table":
            rows = table_rows(child)
            if rows:
                block = {"type": "table", "rows": rows}
                refs = link_refs(child, id_to_key)
                if refs:
                    block["entityIds"] = refs
                yield "block", block
        else:  # div/section/etc: recurse
            yield from blocks_from(child, id_to_key)


def document_from_html(body_html, id_to_key, fallback_text):
    parser = TreeParser()
    parser.feed(body_html or "")
    sections = []
    current = {"heading": "概要", "blocks": []}
    parent_heading = ""
    for kind, payload in blocks_from(parser.root, id_to_key):
        if kind == "heading2":
            if current["blocks"]:
                sections.append(current)
            parent_heading = payload
            current = {"heading": payload, "blocks": []}
        elif kind == "heading3":
            if current["blocks"]:
                sections.append(current)
            heading = f"{parent_heading} / {payload}" if parent_heading else payload
            current = {"heading": heading, "blocks": []}
        else:
            current["blocks"].append(payload)
    if current["blocks"]:
        sections.append(current)
    # Source/freshness notes are metadata, not view content.
    sections = [s for s in sections if not s["heading"].startswith("出典")]
    if not sections and fallback_text:
        sections = [{"heading": "概要",
                     "blocks": [{"type": "paragraph", "text": fallback_text}]}]
    return {"schemaVersion": 1, "sections": sections}


def block_text(block) -> str:
    if block["type"] in ("paragraph", "note"):
        return block.get("text", "")
    if block["type"] == "list":
        return "\n".join(block.get("items", []))
    if block["type"] == "table":
        return "\n".join(" | ".join(row) for row in block.get("rows", []))
    return ""


def chunk_kind(heading: str, blocks) -> str:
    if heading == "概要":
        return "summary"
    if any(word in heading for word in ("式", "計算", "倍率")):
        return "formula"
    if any(word in heading for word in ("手順", "ロードマップ", "取得", "条件", "進化", "入手")):
        return "procedure"
    if blocks and all(block["type"] == "table" for block in blocks):
        return "table"
    return "note"


def chunks_from_document(entity, document, source_key):
    chunks = []
    order = 0
    for section in document["sections"]:
        body = "\n".join(filter(None, [section["heading"]] +
                                 [block_text(b) for b in section["blocks"]]))
        pieces = []
        while len(body) > CHUNK_MAX_CHARS:
            cut = body.rfind("\n", 0, CHUNK_MAX_CHARS)
            if cut < CHUNK_MAX_CHARS // 2:
                cut = CHUNK_MAX_CHARS
            pieces.append(body[:cut].strip())
            body = body[cut:].strip()
        pieces.append(body)
        for piece in pieces:
            if not piece:
                continue
            chunks.append({
                "entity_key": entity["stable_key"],
                "variant_key": None,
                "section_path": section["heading"],
                "kind": chunk_kind(section["heading"], section["blocks"]),
                "title": section["heading"],
                "body": piece,
                "search_text": normalize(entity["name"] + " " + piece),
                "freshness": entity["freshness"],
                "reach": entity["reach"],
                "source_key": source_key,
                "content_hash": content_hash(piece),
                "sort_order": order,
            })
            order += 1
    return chunks


# --- conversion --------------------------------------------------------------

class SlugRegistry:
    def __init__(self):
        self.used = set()

    def claim(self, entity_type, title, legacy_id):
        base = slugify(title) or slugify(legacy_id) or "entity"
        slug, suffix = base, 2
        while (entity_type, slug) in self.used:
            slug = f"{base}-{suffix}"
            suffix += 1
        self.used.add((entity_type, slug))
        return slug


def source_for_url(url, sources):
    host = urlparse(url).netloc
    if "nexon.co.jp" in host:
        source_type = "official"
    elif "talewiki.com" in host:
        source_type = "talewiki"
    else:
        source_type = "community"
    key = "url:" + content_hash(url)[:24]
    if key not in sources:
        sources[key] = {
            "source_key": key, "source_type": source_type,
            "title": url, "url": url, "retrieved_at": None,
            "published_at": None, "content_hash": None,
            "snapshot_uri": None, "metadata": {},
        }
    return key


def aliases_for(entity, page):
    aliases = []
    candidates = []
    title = entity["name"]
    if title.startswith("†"):
        candidates.append((title.lstrip("†"), "variant"))
    stripped = re.sub(r"[（(].*?[）)]", "", title).strip()
    if stripped and stripped != title:
        candidates.append((stripped, "alias"))
    name_tail = (page.get("name") or "").rsplit("/", 1)[-1].strip()
    if name_tail and name_tail != title:
        candidates.append((name_tail, "alias"))
    seen = {normalize(title)}
    for alias, alias_type in candidates:
        normalized = normalize(alias)
        if normalized and normalized not in seen:
            seen.add(normalized)
            aliases.append({
                "entity_key": entity["stable_key"], "alias": alias,
                "normalized_alias": normalized, "alias_type": alias_type,
            })
    return aliases


def vocabulary_records(path: Path, sources: dict):
    """Read a search-vocabulary JSON file into snapshot records.

    Input shape: {"sources": {id: {name, url, observed}},
    "vocabulary": [{term, expansion, confidence, sources: [id]}]}.
    Provenance sources are merged into the snapshot sources so every
    vocabulary row keeps resolvable source_keys.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    source_key_by_id = {}
    for source_id, info in sorted((data.get("sources") or {}).items()):
        key = f"search-vocabulary:{source_id}"
        source_key_by_id[source_id] = key
        if key in sources:
            continue
        name = info.get("name") or source_id
        observed = info.get("observed")
        sources[key] = {
            "source_key": key,
            "source_type": "official" if name.startswith("公式")
            else "community",
            "title": name, "url": info.get("url"),
            "retrieved_at": f"{observed}T00:00:00+00:00" if observed else None,
            "published_at": None, "content_hash": None,
            "snapshot_uri": None,
            "metadata": {"observed": observed},
        }
    rows = []
    for entry in data.get("vocabulary") or []:
        rows.append({
            "term": entry["term"],
            "normalized_term": normalize(entry["term"]),
            "expansion": entry["expansion"],
            "confidence": entry.get("confidence") or "multi",
            "source_keys": [source_key_by_id[s]
                            for s in entry.get("sources") or []],
        })
    return sorted(rows, key=lambda r: r["normalized_term"])


def convert(data_dir: Path, include_article_index: bool,
            vocabulary_path: Path | None = None):
    knowledge_index = load_packed(data_dir / "knowledge-index.txt")
    bodies = {}
    for bundle in sorted((data_dir / "knowledge").glob("bundle-*.txt")):
        bodies.update(load_packed(bundle)["pages"])
    pages = knowledge_index["pages"]
    snapshot_date = knowledge_index.get("snapshot")

    registry = SlugRegistry()
    sources = {}
    generated_key = f"generated:knowledge-views-{snapshot_date or 'unknown'}"
    sources[generated_key] = {
        "source_key": generated_key, "source_type": "generated",
        "title": f"TaleWiki knowledge views (packed snapshot {snapshot_date})",
        "url": None, "retrieved_at": None, "published_at": None,
        "content_hash": None, "snapshot_uri": None,
        "metadata": {"packed_snapshot": snapshot_date},
    }

    entities, id_to_key, page_by_key = [], {}, {}
    for page in sorted(pages, key=lambda p: p["id"]):
        entity_type = KIND_TO_TYPE.get(page.get("kind") or page.get("subcategory"))
        if entity_type is None:
            raise ValueError(f"unknown knowledge kind: {page.get('kind')!r}")
        slug = registry.claim(entity_type, page["title"], page["id"])
        stable_key = f"{entity_type}:{slug}"
        id_to_key[page["id"]] = stable_key
        page_by_key[stable_key] = page
        freshness = freshness_of(page.get("freshness"))
        visibility = "archive" if freshness in ("old", "archive") else "public"
        summary = (page.get("description") or "").strip() or \
            (page.get("excerpt") or "").strip()[:200]
        body = bodies.get(page["id"], {})
        source_url = page.get("sourceUrl") or body.get("sourceUrl")
        entity = {
            "stable_key": stable_key, "type": entity_type, "slug": slug,
            "name": page["title"].strip(),
            "normalized_name": normalize(page["title"]) or normalize(slug),
            "summary": summary, "description": summary,
            "freshness": freshness, "reach": reach_of(page.get("reach")),
            "visibility": visibility,
            "attributes": {
                "legacy_id": page["id"], "legacy_name": page.get("name"),
                "kind": page.get("kind"), "region": page.get("region"),
                "lv_band": page.get("lvBand"),
            },
            "primary_source_key": source_for_url(source_url, sources)
            if source_url else generated_key,
            "content_hash": content_hash(body.get("bodyHtml") or summary),
            "updated_at": None,
        }
        entities.append(entity)

    aliases, categories, relations, chunks, views = [], [], [], [], []
    relation_seen = set()
    for entity in entities:
        page = page_by_key[entity["stable_key"]]
        aliases.extend(aliases_for(entity, page))
        subcategory = page.get("subcategory") or ""
        category_path = SUBCATEGORY_PATH.get(subcategory, entity["type"])
        categories.append({"entity_key": entity["stable_key"],
                           "category_path": category_path, "sort_order": 0})
        if page.get("region"):
            categories.append({"entity_key": entity["stable_key"],
                               "category_path": f"region/{page['region']}",
                               "sort_order": 1})
        if entity["visibility"] != "public":
            continue
        body_html = bodies.get(page["id"], {}).get("bodyHtml") or ""
        document = document_from_html(body_html, id_to_key, entity["summary"])
        views.append({
            "entity_key": entity["stable_key"], "schema_version": 1,
            "document": document, "content_hash": content_hash(document),
        })
        chunks.extend(chunks_from_document(
            entity, document, entity["primary_source_key"]))
        for legacy_id in INTERNAL_LINK_SEARCH.findall(body_html):
            target = id_to_key.get(legacy_id)
            if not target or target == entity["stable_key"]:
                continue
            pair = (entity["stable_key"], target)
            if pair in relation_seen:
                continue
            relation_seen.add(pair)
            record = {
                "from_key": entity["stable_key"], "to_key": target,
                "kind": "related", "quantity": None, "quantity_text": None,
                "conditions": {}, "freshness": entity["freshness"],
                "valid_from": None, "valid_until": None,
                "source_key": entity["primary_source_key"],
            }
            record["natural_key_hash"] = relation_natural_key(record)
            record["content_hash"] = content_hash(record)
            relations.append(record)

    if include_article_index:
        article_index = load_packed(data_dir / "index.txt")
        article_source = f"generated:article-index-{article_index.get('snapshot')}"
        sources[article_source] = {
            "source_key": article_source, "source_type": "generated",
            "title": f"TaleWiki article index (packed snapshot "
                     f"{article_index.get('snapshot')})",
            "url": None, "retrieved_at": None, "published_at": None,
            "content_hash": None, "snapshot_uri": None,
            "metadata": {"packed_snapshot": article_index.get("snapshot")},
        }
        for page in sorted(article_index["pages"], key=lambda p: p["id"]):
            entity_type = CATEGORY_TO_TYPE.get(page.get("category"), "system")
            title = (page.get("title") or "").strip() or page["id"]
            slug = registry.claim(entity_type, title, page["id"])
            freshness = freshness_of(page.get("freshness"))
            archive = freshness in ("old", "archive") or \
                page.get("category") in ("イベント", "旧情報（資料）")
            entity = {
                "stable_key": f"{entity_type}:{slug}", "type": entity_type,
                "slug": slug, "name": title,
                "normalized_name": normalize(title) or normalize(slug),
                "summary": (page.get("description") or "").strip(),
                "description": (page.get("description") or "").strip(),
                "freshness": freshness, "reach": reach_of(page.get("reach")),
                "visibility": "archive" if archive else "search_only",
                "attributes": {
                    "legacy_id": page["id"], "legacy_name": page.get("name"),
                    "category": page.get("category"),
                    "subcategory": page.get("subcategory"),
                    "region": page.get("region"), "lv_band": page.get("lvBand"),
                    "article_index": True,
                },
                "primary_source_key": article_source,
                "content_hash": content_hash(page.get("excerpt") or title),
                "updated_at": None,
            }
            entities.append(entity)
            aliases.extend(aliases_for(entity, page))
            categories.append({"entity_key": entity["stable_key"],
                               "category_path": entity_type, "sort_order": 0})

    # Vocabulary first: its provenance sources merge into `sources`.
    vocabulary = vocabulary_records(vocabulary_path, sources) \
        if vocabulary_path else []
    records = {
        "sources.jsonl": sorted(sources.values(), key=lambda r: r["source_key"]),
        "entities.jsonl": sorted(entities, key=lambda r: r["stable_key"]),
        "aliases.jsonl": sorted(aliases, key=lambda r: (r["entity_key"], r["normalized_alias"])),
        "categories.jsonl": sorted(categories, key=lambda r: (r["entity_key"], r["category_path"])),
        "variants.jsonl": [],
        "relations.jsonl": sorted(relations, key=lambda r: (r["from_key"], r["to_key"])),
        "facts.jsonl": [],
        "chunks.jsonl": sorted(chunks, key=lambda r: (r["entity_key"], r["sort_order"])),
        "views.jsonl": sorted(views, key=lambda r: r["entity_key"]),
        "vocabulary.jsonl": vocabulary,
    }
    return records, snapshot_date


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="apps/web/public/talewiki-data",
                        help="packed data directory (default: %(default)s)")
    parser.add_argument("--out", required=True, help="snapshot output directory")
    parser.add_argument("--dataset-version",
                        help="default: <packed snapshot date>.1")
    parser.add_argument("--vocabulary",
                        help="search-vocabulary JSON file to embed as "
                             "vocabulary.jsonl (default: none, empty)")
    parser.add_argument("--include-article-index", action="store_true",
                        help="also emit thin search_only/archive article entities")
    parser.add_argument("--archive", help="also write a .tar.gz of the snapshot")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing snapshot in --out")
    args = parser.parse_args(argv)

    out = Path(args.out)
    if (out / "manifest.json").exists() and not args.force:
        parser.error(f"{out} already contains a snapshot; pass --force to overwrite")
    records, snapshot_date = convert(
        Path(args.data_dir), args.include_article_index,
        Path(args.vocabulary) if args.vocabulary else None)
    manifest = write_snapshot(out, records, {
        "dataset_version": args.dataset_version or f"{snapshot_date}.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "kind": "packed-knowledge-data",
            "packed_snapshot": snapshot_date,
            "include_article_index": args.include_article_index,
        },
    })
    if args.archive:
        with tarfile.open(args.archive, "w:gz") as archive:
            for path in sorted(out.iterdir()):
                archive.add(path, arcname=path.name)
    report = validate_snapshot(out)
    print(json.dumps({
        "dataset_version": manifest["dataset_version"],
        "counts": manifest["counts"],
        "valid": report["ok"],
        "errors": report["errors"][:20],
        "warnings": report["warnings"][:20],
        "total_bytes": report["total_bytes"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
