#!/usr/bin/env python3
"""Build a TaleWiki snapshot directly from entity documents.

This is pipeline stage 9 (snapshot generation) in
``docs/pipeline-design-2026-12-22.md`` sections 5 and 6.3: packed data and
the snapshot are both derived from entity documents, and the snapshot is
no longer produced by parsing packed HTML back into structure
(``convert_packed.py``).  Structured fields that used to fall out at pack
time -- facts, relation kinds, confidence, observation dates, expiry --
are carried into ``facts.jsonl`` / ``relations.jsonl`` here.

Input
-----
A directory of entity-document JSON files (searched recursively).  The
canonical shape is one document per entity::

    {
      "entity": {
        "id": "item:...",            // legacy/stable identifier (optional)
        "type": "item",              // or a Japanese kind label, e.g. アイテム
        "name": "†アクィルスアックス",
        "aliases": ["アクィルスアックス"],
        "summary": "...",
        "freshness": "現行",          // or current/near_current/unknown/old/archive
        "reach": "主流層",            // or mainstream/top/general/archive
        "subcategory": "武器",
        "sources": [{"name": "...", "type": "talewiki", "url": "...",
                     "snapshot": "2026-11-04"}]
      },
      "sections": {"基本情報": [{"text": "..."}, {"table": [[...]]},
                                {"list": ["..."]}]},
      "facts": [{"predicate": "entry_level", "value": 310,
                 "value_text": "Lv310以上", "unit": "Lv"}],
      "relations": [{"to": "†アビスアックス", "toType": "item",
                     "kind": "evolves_to", "source": "装備システム/進化"}]
    }

The existing knowledge-view JSON is accepted as-is: ``sections`` as a
``{heading: [block]}`` mapping whose blocks carry ``text`` / ``table`` /
``list`` / ``links`` / ``sub``, Japanese freshness/reach labels, relations
addressed by name (``from``/``to``/``toType``/``file``), and the
structured side fields (``gaps``, ``acquisition``, ``usedAsMaterialFor``,
``extraUses`` at top level; ``contextNotes``, ``causalEvents``,
``researchNotes``, ``officialCheck``, ``priceYardstick``,
``attributes`` ... under ``entity``).  Those side fields become facts --
they are not dropped.  Audit bookkeeping (``proofread``,
``restoredBasis``, ``missing*Restored``, ``priority``,
``accuracyAudit``) is the one exception: it is generation metadata, not
knowledge, and stays out.

Two auxiliary files are recognised anywhere in the input directory (and
the vocabulary file can also be passed with ``--vocabulary``):

* ``search-vocabulary.json`` -- ``{"sources": {id: {...}},
  "vocabulary": [{term, expansion, confidence, sources: [id]}]}``
* ``aliases-*.json`` -- ``{"aliases": [{alias, target, targetType, ...}]}``
* ``cross-links.json`` -- ``{"links": [{from: {type, name, file},
  to: {...}, kind, evidence}]}``; merged into relations with kinds
  preserved.  Transitional: once stage 4 (relation assignment) embeds
  relations in the entity documents themselves, this file goes away.

Any other JSON without an ``entity`` object (indexes, archive shelves,
...) is skipped and counted in the report.

Output
------
A snapshot directory: ``manifest.json`` plus the JSONL tables defined by
``talewiki_snapshot.py`` / ``snapshot-format.md`` (sources, entities,
aliases, categories, variants, relations, facts, chunks, views,
vocabulary).  ``variants.jsonl`` is written from ``variants`` in the
input when present and is otherwise empty: which entities split into
variants (difficulty modes, tradable vs bound, ...) is still undecided
(design section 10), so none are invented here.

Decisions worth knowing
-----------------------
* ``stable_key`` is ``<type>:<slug>`` with the slug derived from the
  name, matching ``convert_packed.py`` so existing keys and view URLs
  survive the migration.  The document ``id`` is preserved in
  ``attributes.legacy_id``.  A document may pin ``entity.stable_key`` or
  ``entity.slug`` explicitly; slug collisions get ``-2``, ``-3`` ... in a
  fixed order (type, base slug, document id, name).
* Relation kinds are preserved verbatim (only ``-`` is canonicalised to
  ``_``); a missing/unknown kind becomes ``related``.  Relations whose
  endpoint cannot be resolved to exactly one input entity are dropped
  and reported, never guessed; ``--strict-relations`` turns that into a
  failure instead.
* Facts keep their full structured payload in ``value`` (including
  confidence/title/basis, for which the facts table has no columns) and
  a readable rendering in ``value_text``.  ``observed``/``expires``/
  ``date`` become ``observed_at``/``expires_at``/``valid_from``.
  An entity that would otherwise have no facts gets one ``summary``
  fact, so ``facts.jsonl`` is never silently empty.
* Public view/chunk text must not contain old-spec markers
  (``talewiki_snapshot.OLD_INFO_MARKERS``); blocks containing them are
  dropped from the view document and counted.  The structured original
  remains available as facts.
* Deterministic: every table is sorted by a fixed key, slug assignment
  does not depend on file order, and no generation timestamp is written
  (``manifest.json`` has no ``generated_at``; ``dataset_version`` is an
  argument).  Dates in the output come only from the input.

Usage
-----
    python3 snapshot_from_entities.py \
        --entities-dir tools/talewiki/build/entities \
        --out /tmp/talewiki-snapshot \
        --dataset-version 2026-12-22.1 \
        [--vocabulary apps/web/public/talewiki-data/search-vocabulary.json] \
        [--force] [--strict-relations] [--no-validate]

Prints a JSON report (counts, dropped/unresolved items, validation) and
exits non-zero when validation fails.  Also importable:
``build_snapshot(entities_dir, out_dir, dataset_version, ...) -> dict``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

# --- snapshot primitives -----------------------------------------------------
# Prefer the canonical implementation in tools/talewiki/talewiki_snapshot.py
# (two levels up from scripts/stages/); fall back to identical local copies
# so the stage also runs standalone, e.g. in a partial checkout.

def _load_snapshot_module():
    try:
        import talewiki_snapshot  # noqa: F401
        return talewiki_snapshot
    except ImportError:
        pass
    here = Path(__file__).resolve().parent
    for candidate in (here, here.parent, here.parent.parent):
        if (candidate / "talewiki_snapshot.py").exists():
            sys.path.insert(0, str(candidate))
            try:
                import talewiki_snapshot
                return talewiki_snapshot
            except ImportError:
                sys.path.remove(str(candidate))
    return None


_SNAP = _load_snapshot_module()

if _SNAP is not None:
    normalize = _SNAP.normalize
    slugify = _SNAP.slugify
    content_hash = _SNAP.content_hash
    relation_natural_key = _SNAP.relation_natural_key
    fact_natural_key = _SNAP.fact_natural_key
    write_snapshot = _SNAP.write_snapshot
    validate_snapshot = _SNAP.validate_snapshot
    ENTITY_TYPES = _SNAP.ENTITY_TYPES
    OLD_INFO_MARKERS = _SNAP.OLD_INFO_MARKERS
else:  # pragma: no cover - exercised only without talewiki_snapshot.py
    ENTITY_TYPES = (
        "item", "monster", "npc", "place", "content",
        "system", "skill", "quest", "recipe", "character",
    )
    OLD_INFO_MARKERS = ("旧仕様", "削除されました", "資料棚", "旧情報",
                        "現行経路ではない")
    validate_snapshot = None

    def normalize(text):
        text = unicodedata.normalize("NFKC", text or "").lower()
        return "".join(ch for ch in text if ch.isalnum())

    def slugify(title):
        text = unicodedata.normalize("NFKC", title or "").strip().lower()
        out, dash = [], False
        for ch in text:
            if ch.isalnum():
                out.append(ch)
                dash = False
            elif out and not dash:
                out.append("-")
                dash = True
        return "".join(out).strip("-")

    def _canonical(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))

    def content_hash(value):
        data = value.encode("utf-8") if isinstance(value, str) \
            else _canonical(value).encode("utf-8")
        return hashlib.sha256(data).hexdigest()

    def relation_natural_key(record):
        return content_hash({
            "from": record.get("from_key"), "to": record.get("to_key"),
            "kind": record.get("kind"),
            "quantity_text": record.get("quantity_text"),
            "conditions": record.get("conditions") or {},
            "source": record.get("source_key"),
        })

    def fact_natural_key(record):
        return content_hash({
            "entity": record.get("entity_key"),
            "variant": record.get("variant_key"),
            "predicate": record.get("predicate"),
            "value": record.get("value"),
            "source": record.get("source_key"),
        })

    _FILES = (
        "sources.jsonl", "entities.jsonl", "aliases.jsonl",
        "categories.jsonl", "variants.jsonl", "relations.jsonl",
        "facts.jsonl", "chunks.jsonl", "views.jsonl", "vocabulary.jsonl",
    )

    def write_snapshot(directory, records, manifest_meta):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        files = {}
        for name in _FILES:
            rows = records.get(name, [])
            data = "".join(
                json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                for row in rows).encode("utf-8")
            (directory / name).write_bytes(data)
            files[name] = {"count": len(rows), "bytes": len(data),
                           "sha256": hashlib.sha256(data).hexdigest()}
        manifest = {"format_version": 1, "embedding": {"dimensions": 768},
                    **manifest_meta, "files": files,
                    "counts": {n.removesuffix(".jsonl"): i["count"]
                               for n, i in files.items()}}
        (directory / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2,
                       sort_keys=True) + "\n", encoding="utf-8")
        return manifest


# --- label mappings (same vocabulary as convert_packed.py) -------------------

KIND_TO_TYPE = {
    "レシピ": "recipe", "アイテム": "item", "NPC": "npc", "場所": "place",
    "モンスター": "monster", "クエスト": "quest", "コンテンツ": "content",
    "システム": "system", "キャラクター": "character",
    "ライセンススキル": "skill", "スキル": "skill",
}
FRESHNESS_MAP = {
    "現行": "current", "準現行": "near_current", "時期不明": "unknown",
    "旧情報": "old", "旧情報（資料）": "archive",
    "current": "current", "near_current": "near_current",
    "unknown": "unknown", "old": "old", "archive": "archive",
}
REACH_MAP = {
    "主流層": "mainstream", "最上位層": "top", "汎用": "general",
    "資料棚": "archive",
    "mainstream": "mainstream", "top": "top", "general": "general",
    "archive": "archive",
}
ALIAS_TYPE_MAP = {
    "alias": "alias", "別名": "alias", "old_name": "old_name",
    "旧名": "old_name", "abbreviation": "abbreviation", "略語": "abbreviation",
    "略称": "abbreviation", "reading": "reading", "読み": "reading",
    "variant": "variant",
}
SOURCE_TYPE_MAP = {
    "talewiki": "talewiki", "official": "official",
    "community": "community", "observation": "observation",
    "generated": "generated", "external": "community",
    "user-provided": "observation", "user_provided": "observation",
}
CHUNK_MAX_CHARS = 2400
GENERATED_SOURCE_KEY = "generated:entity-documents"

# Fields consumed as entity metadata, not re-emitted as facts.
_ENTITY_META_FIELDS = {
    "id", "stable_key", "stableKey", "slug", "type", "kind", "name",
    "title", "aliases", "summary", "description", "freshness", "reach",
    "visibility", "subcategory", "category", "categories", "region",
    "sources", "sections", "facts", "relations", "variants",
    "primary_source_key", "updated_at", "updatedAt", "band", "slot",
    "sourceName",
}
# Generation/audit bookkeeping: not knowledge, never emitted.
_INTERNAL_FIELDS = {
    "proofread", "restoredBasis", "missingItemRestored",
    "missingOtherRestored", "priority", "accuracyAudit", "restored",
    "generatedAt", "generated_at", "reverseCount", "file", "html", "json",
    "removedOldNotes", "rawName", "sourcePageId", "sourcePage", "sourceUrl",
    "pageFreshness", "sourceLine",
}
# Structured side fields turned into facts, with their predicate names.
# Anything else non-internal found on the document/entity is also kept as
# a fact under its own field name, so new structured fields are not lost.
_FACT_FIELDS = {
    "gaps": "gap",
    "contextNotes": "context_note",
    "causalEvents": "causal_event",
    "researchNotes": "research_note",
    "officialCheck": "official_check",
    "acquisition": "acquisition",
    "usedAsMaterialFor": "used_as_material_for",
    "extraUses": "extra_use",
    "bossDefense": "boss_defense",
    "priceYardstick": "price_yardstick",
    "reachNote": "reach_note",
    "difficulties": "difficulty",
}


def _label(value):
    """A freshness/reach/etc. value that may be a string or {value|label}."""
    if isinstance(value, dict):
        value = value.get("value") or value.get("label") or value.get("name")
    return value.strip() if isinstance(value, str) else value


def freshness_of(value):
    value = _label(value)
    if value in FRESHNESS_MAP:
        return FRESHNESS_MAP[value]
    if isinstance(value, str) and value.startswith("資料"):
        return "archive"
    return "unknown"


def reach_of(value):
    return REACH_MAP.get(_label(value), "general")


def type_of(value, fallback=None):
    value = _label(value)
    if value in ENTITY_TYPES:
        return value
    if value in KIND_TO_TYPE:
        return KIND_TO_TYPE[value]
    return fallback


def _jsonable(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _iso_date(value):
    """YYYY-MM-DD (or ISO datetime) -> ISO timestamp; else None."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return f"{value}T00:00:00+00:00"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ].+", value):
        return value.replace(" ", "T", 1)
    return None


def _clean_text(text):
    lines = [re.sub(r"[ \t]+", " ", line).strip()
             for line in str(text).splitlines()]
    return "\n".join(line for line in lines if line)


# --- sources -----------------------------------------------------------------

class SourceRegistry:
    def __init__(self):
        self.sources = {}
        self.by_title = {}
        self.sources[GENERATED_SOURCE_KEY] = {
            "source_key": GENERATED_SOURCE_KEY, "source_type": "generated",
            "title": "TaleWiki entity documents", "url": None,
            "retrieved_at": None, "published_at": None,
            "content_hash": None, "snapshot_uri": None, "metadata": {},
        }

    @staticmethod
    def _source_type(raw_type, name, url):
        if raw_type in SOURCE_TYPE_MAP:
            return SOURCE_TYPE_MAP[raw_type]
        host = urlparse(url).netloc if url else ""
        if "nexon.co.jp" in host or (name or "").startswith("公式"):
            return "official"
        if "talewiki.com" in host:
            return "talewiki"
        if url:
            return "community"
        return "talewiki"

    def add(self, spec):
        """Register one source spec (dict or bare name/url); return its key."""
        if isinstance(spec, str):
            spec = {"url": spec} if spec.startswith(("http://", "https://")) \
                else {"name": spec}
        if not isinstance(spec, dict):
            return GENERATED_SOURCE_KEY
        url = spec.get("url") or None
        name = (spec.get("name") or spec.get("title") or "").strip() or None
        if not url and not name:
            return GENERATED_SOURCE_KEY
        source_type = self._source_type(
            spec.get("type") or spec.get("source_type"), name, url)
        if spec.get("source_key"):
            key = spec["source_key"]
        elif url:
            key = "url:" + content_hash(url)[:24]
        else:
            key = f"{source_type}:" + content_hash(
                {"name": name, "snapshot": spec.get("snapshot")})[:24]
        if key not in self.sources:
            metadata = {}
            for field in ("snapshot", "note", "observed", "basis"):
                if spec.get(field):
                    metadata[field] = spec[field]
            self.sources[key] = {
                "source_key": key, "source_type": source_type,
                "title": name or url, "url": url,
                "retrieved_at": _iso_date(spec.get("observedAt")
                                          or spec.get("observed")
                                          or spec.get("retrieved_at")
                                          or spec.get("snapshot")),
                "published_at": _iso_date(spec.get("published_at")
                                          or spec.get("publishedAt")),
                "content_hash": None, "snapshot_uri": None,
                "metadata": metadata,
            }
            self.by_title.setdefault(self.sources[key]["title"], key)
        return key

    def add_named(self, name, source_type="talewiki"):
        return self.add({"name": name, "type": source_type})

    def sorted_records(self):
        return [self.sources[key] for key in sorted(self.sources)]


# --- input loading -----------------------------------------------------------

class EntityDoc:
    __slots__ = ("doc", "entity", "path", "relpath", "type", "name",
                 "doc_id", "slug", "stable_key", "freshness", "reach",
                 "visibility", "summary", "primary_source_key", "route_slug",
                 "legacy_view_id", "view_path")

    def __init__(self, doc, path, relpath):
        self.doc = doc
        self.entity = doc.get("entity") if isinstance(doc.get("entity"), dict) \
            else doc
        self.path = path
        self.relpath = relpath
        entity = self.entity
        parent_type = path.parent.name if path.parent.name in ENTITY_TYPES \
            else None
        self.type = type_of(entity.get("type") or entity.get("kind"),
                            parent_type)
        self.name = str(entity.get("name") or entity.get("title") or "").strip()
        self.doc_id = entity.get("id") or entity.get("stable_key") \
            or entity.get("stableKey")
        self.freshness = freshness_of(entity.get("freshness"))
        self.reach = reach_of(entity.get("reach"))
        self.summary = str(entity.get("summary")
                           or entity.get("description") or "").strip()
        self.slug = None
        self.stable_key = None
        self.visibility = None
        self.primary_source_key = GENERATED_SOURCE_KEY
        self.route_slug = None
        self.legacy_view_id = None
        self.view_path = None

    def field(self, name, default=None):
        """Look a field up on the document first, then on entity."""
        if name in self.doc:
            return self.doc[name]
        return self.entity.get(name, default)


def _is_entity_doc(value):
    # Only the {entity: {...}, ...} wrapper counts.  Flat {type, name}
    # objects occur in index/list files (e.g. new-item-entities.json)
    # whose entries are already materialised as entity documents;
    # accepting them would duplicate those entities.
    if not isinstance(value, dict):
        return False
    entity = value.get("entity")
    return isinstance(entity, dict) \
        and bool(entity.get("name") or entity.get("title")) \
        and bool(entity.get("type") or entity.get("kind")
                 or entity.get("id"))


def load_input(entities_dir):
    """Return (docs, vocabulary, alias, relation specs, skipped paths)."""
    entities_dir = Path(entities_dir)
    if not entities_dir.is_dir():
        raise ValueError(f"entities directory does not exist: {entities_dir}")
    docs, vocabulary_specs, alias_specs, relation_specs, skipped = \
        [], [], [], [], []
    from entity_input_adapters import (LICENSE_STEMS, aggregate_document,
                                       license_document, view_routes)
    aggregate_paths = set()
    paths = sorted(entities_dir.rglob("*.json"))
    if entities_dir.name == "views":
        paths += [entities_dir.parent / f"{stem}-skill.json"
                  for stem in LICENSE_STEMS
                  if (entities_dir.parent / f"{stem}-skill.json").is_file()]
    for path in paths:
        relpath = (path.relative_to(entities_dir).as_posix()
                   if path.is_relative_to(entities_dir) else "../" + path.name)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"{relpath}: cannot read JSON: {exc}") from exc
        collection = {"recipes.json": ("recipes", "recipe"),
                      "quests.json": ("quests", "quest")}.get(path.name)
        if collection and path.parent.name == collection[1]:
            field, kind = collection
            if not isinstance(data, dict) or not isinstance(data.get(field), list):
                raise ValueError(f"{relpath}: expected {field} collection")
            for item in data[field]:
                if not isinstance(item, dict) or not item.get("id") or not item.get("name"):
                    raise ValueError(f"{relpath}: invalid {kind} record")
                filename = item.get("file")
                if not isinstance(filename, str) or Path(filename).name != filename \
                        or not filename.endswith(".html"):
                    raise ValueError(f"{relpath}: invalid view filename {filename!r}")
                entity_path = path.parent / Path(filename).with_suffix(".json")
                if entity_path in aggregate_paths:
                    raise ValueError(f"{relpath}: duplicate aggregate path {filename!r}")
                aggregate_paths.add(entity_path)
                if entity_path.is_file():
                    # Parameter/image projection materializes this adapter's
                    # document at the same path. Read it through the normal
                    # branch once, retaining its sections and attributes.
                    materialized = json.loads(entity_path.read_text(encoding="utf-8"))
                    if not _is_entity_doc(materialized) \
                            or materialized["entity"].get("id") != item["id"] \
                            or materialized["entity"].get("type") != kind:
                        raise ValueError(
                            f"{relpath}: materialized document identity mismatch: {filename!r}")
                    continue
                docs.append(EntityDoc(aggregate_document(item, kind), entity_path,
                                      entity_path.relative_to(entities_dir).as_posix()))
            continue
        if path.parent == entities_dir.parent and _is_entity_doc(data):
            data = license_document(data)
        if isinstance(data, dict) and isinstance(data.get("vocabulary"), list) \
                and "entity" not in data:
            vocabulary_specs.append((relpath, data))
            continue
        if isinstance(data, dict) and isinstance(data.get("aliases"), list) \
                and "entity" not in data and data["aliases"] \
                and isinstance(data["aliases"][0], dict) \
                and "target" in data["aliases"][0]:
            alias_specs.append((relpath, data))
            continue
        if isinstance(data, dict) and isinstance(data.get("links"), list) \
                and "entity" not in data and data["links"] \
                and isinstance(data["links"][0], dict) \
                and "from" in data["links"][0] and "to" in data["links"][0]:
            relation_specs.append((relpath, data))
            continue
        items = data if isinstance(data, list) else \
            data.get("entities") if isinstance(data, dict) \
            and isinstance(data.get("entities"), list) \
            and "entity" not in data else [data]
        found = False
        for item in items:
            if _is_entity_doc(item):
                docs.append(EntityDoc(item, path, relpath))
                found = True
        if not found:
            skipped.append(relpath)
    if not docs:
        raise ValueError(f"no entity documents found under {entities_dir}")
    routes = view_routes(entities_dir)
    for doc in docs:
        for candidate in (doc.path.with_suffix(".html"),
                          doc.path.with_name(doc.path.stem + "-view.html")):
            route = routes.get(candidate.resolve())
            if route:
                doc.name = route["name"]
                doc.route_slug = route["slug"]
                doc.legacy_view_id = route["legacy_id"]
                doc.view_path = candidate.resolve()
                break
    return docs, vocabulary_specs, alias_specs, relation_specs, skipped


def assign_stable_keys(docs, report):
    """Slug/stable_key assignment independent of input file order."""
    def base_slug(doc):
        if doc.route_slug:
            return doc.route_slug
        entity = doc.entity
        pinned = entity.get("stable_key") or entity.get("stableKey")
        if isinstance(pinned, str) and ":" in pinned:
            return pinned.split(":", 1)[1]
        if entity.get("slug"):
            return slugify(str(entity["slug"]))
        return slugify(doc.name) or slugify(str(doc.doc_id or "")) \
            or content_hash(doc.name)[:12]

    for doc in docs:
        if doc.type is None:
            raise ValueError(
                f"{doc.relpath}: unknown entity type "
                f"{doc.entity.get('type')!r} for {doc.name!r}")
        if not doc.name:
            raise ValueError(f"{doc.relpath}: entity has no name")
    seen_ids = {}
    for doc in docs:
        if doc.doc_id:
            other = seen_ids.setdefault(str(doc.doc_id), doc)
            if other is not doc:
                raise ValueError(
                    f"duplicate entity id {doc.doc_id!r}: "
                    f"{other.relpath} and {doc.relpath}")
    reserved = {(doc.type, doc.route_slug) for doc in docs if doc.route_slug}
    used = set()
    for doc in sorted(docs, key=lambda d: (d.type, base_slug(d),
                                           str(d.doc_id or ""), d.name)):
        base = base_slug(doc)
        slug, suffix = base, 2
        if doc.route_slug and (doc.type, slug) in used:
            raise ValueError(f"duplicate public route: {doc.type}:{slug}")
        while (doc.type, slug) in used or \
                (not doc.route_slug and (doc.type, slug) in reserved):
            slug = f"{base}-{suffix}"
            suffix += 1
        if slug != base:
            report["slug_collisions"].append(
                {"entity": doc.name, "type": doc.type, "slug": slug})
        used.add((doc.type, slug))
        doc.slug = slug
        doc.stable_key = f"{doc.type}:{slug}"


class Resolver:
    """Resolve relation/alias endpoints to exactly one entity, or None."""

    def __init__(self, docs):
        self.by_stable = {}
        self.by_id = {}
        self.by_file = {}
        self.by_type_name = {}
        self.by_name = {}
        self.by_type_alias = {}
        self.by_alias = {}
        for doc in docs:
            self.by_stable[doc.stable_key] = doc
            if doc.doc_id:
                self.by_id[str(doc.doc_id)] = doc
            if doc.legacy_view_id:
                self.by_id[doc.legacy_view_id] = doc
            stem = doc.path.stem
            self.by_file.setdefault(stem, []).append(doc)
            self.by_file.setdefault(doc.relpath, []).append(doc)
            self._index(self.by_type_name, (doc.type, normalize(doc.name)), doc)
            self._index(self.by_name, normalize(doc.name), doc)
            for alias in _alias_specs(doc):
                self._index(self.by_type_alias,
                            (doc.type, normalize(alias[0])), doc)
                self._index(self.by_alias, normalize(alias[0]), doc)

    @staticmethod
    def _index(index, key, doc):
        bucket = index.setdefault(key, [])
        if doc not in bucket:
            bucket.append(doc)

    @staticmethod
    def _unique(bucket):
        return bucket[0] if bucket and len(bucket) == 1 else None

    def resolve(self, ref, ref_type=None):
        """ref: stable_key / document id / file / name. Returns doc or None."""
        if isinstance(ref, dict):
            ref_type = ref_type or ref.get("type") or ref.get("toType") \
                or ref.get("targetType")
            ref = ref.get("stable_key") or ref.get("stableKey") \
                or ref.get("id") or ref.get("file") or ref.get("name") \
                or ref.get("target") or ref.get("to")
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        if ref in self.by_stable:
            return self.by_stable[ref]
        if ref in self.by_id:
            return self.by_id[ref]
        # View-file references: "system/system-50ed18914d-view.html" names
        # the document whose id is "system:system-50ed18914d".
        if "/" in ref or ref.endswith((".html", ".json")):
            parts = [p for p in ref.replace("\\", "/").split("/") if p]
            stem = re.sub(r"(-view)?\.(html|json)$", "", parts[-1])
            candidates = [stem]
            if len(parts) >= 2 and parts[-2] in ENTITY_TYPES:
                candidates.append(f"{parts[-2]}:{stem}")
                ref_type = ref_type or parts[-2]
            for candidate in candidates:
                if candidate in self.by_id:
                    return self.by_id[candidate]
                doc = self._unique(self.by_file.get(candidate))
                if doc:
                    return doc
        entity_type = type_of(ref_type)
        normalized = normalize(ref)
        if entity_type:
            doc = self._unique(self.by_type_name.get((entity_type, normalized)))
            if doc:
                return doc
        doc = self._unique(self.by_name.get(normalized))
        if doc:
            return doc
        if entity_type:
            doc = self._unique(
                self.by_type_alias.get((entity_type, normalized)))
            if doc:
                return doc
        return self._unique(self.by_alias.get(normalized))


def _alias_specs(doc):
    """[(alias, alias_type)] from entity.aliases (strings or objects)."""
    specs = []
    for item in doc.entity.get("aliases") or []:
        if isinstance(item, str) and item.strip():
            specs.append((item.strip(), "alias"))
        elif isinstance(item, dict):
            alias = item.get("alias") or item.get("name")
            if alias:
                specs.append((str(alias).strip(), ALIAS_TYPE_MAP.get(
                    item.get("alias_type") or item.get("type"), "alias")))
    # Derived aliases, mirroring convert_packed.py so search recall does
    # not drop in the migration: †-prefixed equipment without the
    # dagger, names without their parenthetical qualifier, and the tail
    # of a source page name ("Monster/エートス" -> "エートス").
    if doc.name.startswith("†"):
        specs.append((doc.name.lstrip("†").strip(), "variant"))
    stripped = re.sub(r"[（(].*?[）)]", "", doc.name).strip()
    if stripped and stripped != doc.name:
        specs.append((stripped, "alias"))
    # Deployed view names end in the displayed title, not the original Wiki
    # path. Deriving aliases from the latter creates aliases such as "6"
    # for every Chapter 6 and changes search results for unrelated numbers.
    source_name = "" if doc.legacy_view_id else doc.entity.get("sourceName") or ""
    tail = source_name.rsplit("/", 1)[-1].strip()
    if tail and tail != doc.name:
        specs.append((tail, "alias"))
    return specs


# --- view document / chunks --------------------------------------------------

def _block_from_raw(raw, resolver, report, doc):
    """One raw section block -> snapshot view block (or None)."""
    if isinstance(raw, str):
        text = _clean_text(raw)
        return {"type": "paragraph", "text": text} if text else None
    if not isinstance(raw, dict):
        return None
    block_type = raw.get("type")
    if block_type in ("paragraph", "note") or (not block_type
                                               and raw.get("text")):
        text = _clean_text(raw.get("text") or "")
        if not text:
            return None
        block = {"type": block_type or "paragraph", "text": text}
    elif block_type == "list" or raw.get("list") is not None \
            or raw.get("items") is not None:
        items = [_clean_text(item) for item in
                 (raw.get("items") or raw.get("list") or [])]
        items = [item for item in items if item]
        if not items:
            return None
        block = {"type": "list", "items": items}
    elif block_type == "table" or raw.get("table") is not None \
            or raw.get("rows") is not None:
        rows = []
        for row in raw.get("rows") or raw.get("table") or []:
            if isinstance(row, (list, tuple)):
                cells = [_clean_text(cell) for cell in row]
            else:
                cells = [_clean_text(row)]
            if any(cells):
                rows.append(cells)
        if not rows:
            return None
        block = {"type": "table", "rows": rows}
    elif raw.get("links"):
        items, entity_ids = [], []
        for link in raw["links"]:
            if isinstance(link, (list, tuple)) and link:
                label = str(link[0]).strip()
                href = str(link[1]) if len(link) > 1 else ""
            elif isinstance(link, dict):
                label = str(link.get("label") or link.get("name") or "").strip()
                href = str(link.get("href") or link.get("file")
                           or link.get("id") or "")
            else:
                continue
            if label:
                items.append(label)
            target = resolver.resolve(href) if href else None
            if target and target.stable_key not in entity_ids:
                entity_ids.append(target.stable_key)
            elif href:
                report["unresolved_view_links"] += 1
        if not items:
            return None
        block = {"type": "list", "items": items}
        if entity_ids:
            block["entityIds"] = entity_ids
        return block
    elif block_type == "entity_ref":
        target = resolver.resolve(raw.get("entityId") or raw.get("id")
                                  or raw.get("name"))
        if not target:
            report["unresolved_view_links"] += 1
            return None
        return {"type": "entity_ref", "entityId": target.stable_key,
                "text": _clean_text(raw.get("text") or target.name)}
    else:
        return None
    entity_ids = []
    for ref in raw.get("entityIds") or []:
        target = resolver.resolve(ref)
        if target and target.stable_key not in entity_ids:
            entity_ids.append(target.stable_key)
        elif ref:
            report["unresolved_view_links"] += 1
    if entity_ids:
        block["entityIds"] = entity_ids
    return block


def _raw_sections(doc):
    """Normalise sections to [(heading, [raw blocks])] in document order."""
    sections = doc.field("sections")
    out = []
    if isinstance(sections, dict):
        for heading, blocks in sections.items():
            if isinstance(blocks, dict):
                blocks = [blocks]
            elif isinstance(blocks, str):
                blocks = [{"text": blocks}]
            out.append((str(heading), list(blocks or [])))
    elif isinstance(sections, list):
        for section in sections:
            if not isinstance(section, dict):
                continue
            heading = section.get("heading") or section.get("title") or "概要"
            blocks = section.get("blocks")
            if blocks is None:
                blocks = [section] if (section.get("text")
                                       or section.get("table")
                                       or section.get("list")) else []
            out.append((str(heading), list(blocks)))
    from entity_input_adapters import supplemental_sections
    out.extend(supplemental_sections(doc))
    return out


def _block_text(block):
    if block["type"] in ("paragraph", "note", "entity_ref"):
        return block.get("text", "")
    if block["type"] == "list":
        return "\n".join(block.get("items", []))
    if block["type"] == "table":
        return "\n".join(" | ".join(row) for row in block.get("rows", []))
    return ""


def _has_old_marker(text):
    return any(marker in text for marker in OLD_INFO_MARKERS)


def build_document(doc, resolver, report, registry=None):
    """Structured view document; old-spec blocks are dropped (counted)."""
    sections = []
    for heading, raw_blocks in _raw_sections(doc):
        heading = heading.strip() or "概要"
        if heading.startswith("出典") or _has_old_marker(heading):
            report["dropped_old_info_blocks"] += len(raw_blocks)
            continue
        # Group consecutive blocks by their sub-heading, mirroring the
        # h2/h3 handling in convert_packed.py ("親 / 子").
        groups = []  # (sub, [raw])
        for raw in raw_blocks:
            sub = raw.get("sub") if isinstance(raw, dict) else None
            sub = str(sub).strip() if sub else ""
            if sub in (heading, doc.name):
                sub = ""
            if groups and groups[-1][0] == sub:
                groups[-1][1].append(raw)
            else:
                groups.append((sub, [raw]))
        for sub, group in groups:
            blocks = []
            for raw in group:
                block = _block_from_raw(raw, resolver, report, doc)
                if block is None:
                    continue
                if _has_old_marker(_block_text(block)):
                    report["dropped_old_info_blocks"] += 1
                    continue
                if registry is not None and isinstance(raw, dict) and \
                        (raw.get("sourceUrls") or raw.get("sourceUrl") or raw.get("source")):
                    block["sourceIds"] = [_fact_source(raw, registry, doc)]
                blocks.append(block)
            if blocks:
                sections.append({
                    "heading": f"{heading} / {sub}" if sub else heading,
                    "blocks": blocks,
                })
    if not sections:
        text = doc.summary or doc.name
        kept = [s for s in re.split(r"(?<=。)", text)
                if s.strip() and not _has_old_marker(s)]
        sections = [{"heading": "概要", "blocks": [
            {"type": "paragraph", "text": "".join(kept).strip() or doc.name}]}]
    return {"schemaVersion": 1, "sections": sections}


def _chunk_kind(heading, blocks):
    if heading == "概要":
        return "summary"
    if any(word in heading for word in ("式", "計算", "倍率")):
        return "formula"
    if any(word in heading for word in
           ("手順", "ロードマップ", "取得", "条件", "進化", "入手")):
        return "procedure"
    if blocks and all(block["type"] == "table" for block in blocks):
        return "table"
    return "note"


def chunks_from_document(doc, document):
    chunks, order = [], 0
    for section in document["sections"]:
        source_key = next((key for block in section["blocks"]
                           for key in block.get("sourceIds", [])),
                          doc.primary_source_key)
        body = "\n".join(filter(None, [section["heading"]] +
                                [_block_text(b) for b in section["blocks"]]))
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
                "entity_key": doc.stable_key, "variant_key": None,
                "section_path": section["heading"],
                "kind": _chunk_kind(section["heading"], section["blocks"]),
                "title": section["heading"], "body": piece,
                "search_text": normalize(doc.name + " " + piece)
                or normalize(doc.name) or "entity",
                "freshness": doc.freshness, "reach": doc.reach,
                "source_key": source_key,
                "content_hash": content_hash(piece), "sort_order": order,
            })
            order += 1
    return chunks


# --- facts -------------------------------------------------------------------

def _render_value(value):
    """Readable value_text for a structured fact payload."""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        return "\n".join(filter(None, (_render_value(v) for v in value)))
    if isinstance(value, dict):
        title = value.get("title") or value.get("name")
        body = value.get("body") or value.get("statement") \
            or value.get("text") or value.get("note") \
            or value.get("judgment") or value.get("method")
        parts = [str(p) for p in (title, body) if p]
        skip = {"title", "name", "body", "statement", "text", "note",
                "judgment", "method", "sourceUrls", "sourceUrl", "source"}
        rest = []
        for key in sorted(value):
            if key in skip or value[key] in (None, "", [], {}):
                continue
            rendered = _render_value(value[key])
            if rendered:
                rest.append(f"{key}: {rendered}")
        return "\n".join(parts + rest)
    return "" if value is None else str(value)


def _fact_source(spec, registry, doc):
    """Source key for a fact/relation spec, creating the source if needed."""
    if not isinstance(spec, dict):
        return doc.primary_source_key
    if spec.get("source_key"):
        return registry.add({"source_key": spec["source_key"],
                             "name": spec["source_key"]})
    urls = spec.get("sourceUrls") or spec.get("source_urls") or []
    url = spec.get("sourceUrl") or spec.get("source_url") \
        or (urls[0] if urls else None)
    source = spec.get("source")
    if isinstance(source, dict):
        return registry.add(source)
    if url:
        return registry.add({"url": url,
                             "name": source if isinstance(source, str)
                             else None})
    if isinstance(source, str) and source.strip():
        # A named page ("装備システム/進化"): reuse an entity source with
        # the same name when one exists, else register it as talewiki.
        key = registry.by_title.get(source.strip())
        return key or registry.add_named(source.strip())
    return doc.primary_source_key


def _make_fact(doc, predicate, value, registry, spec=None, variant_keys=()):
    spec = spec if isinstance(spec, dict) else {}
    value = _jsonable(value)
    variant_key = spec.get("variant_key") or spec.get("variantKey")
    if variant_key not in variant_keys:
        variant_key = None
    record = {
        "entity_key": doc.stable_key, "variant_key": variant_key,
        "predicate": predicate, "value": value,
        "value_text": str(spec.get("value_text") or spec.get("valueText")
                          or _render_value(value) or ""),
        "value_number": spec.get("value_number", spec.get("valueNumber"))
        if isinstance(spec.get("value_number", spec.get("valueNumber")),
                      (int, float))
        else value if isinstance(value, (int, float))
        and not isinstance(value, bool) else None,
        "unit": spec.get("unit"),
        "freshness": freshness_of(spec["freshness"])
        if spec.get("freshness") else doc.freshness,
        "valid_from": _iso_date(spec.get("valid_from")
                                or spec.get("validFrom")
                                or spec.get("date")),
        "valid_until": _iso_date(spec.get("valid_until")
                                 or spec.get("validUntil")),
        "observed_at": _iso_date(spec.get("observed_at")
                                 or spec.get("observedAt")
                                 or spec.get("observed")),
        "expires_at": _iso_date(spec.get("expires_at")
                                or spec.get("expiresAt")
                                or spec.get("expires")),
        "source_key": _fact_source(spec, registry, doc),
    }
    record["natural_key_hash"] = fact_natural_key(record)
    record["content_hash"] = content_hash(
        {k: v for k, v in record.items() if k != "content_hash"})
    return record


def facts_for(doc, registry, variant_keys):
    facts = []
    # Explicit facts: list of objects, or {predicate: value}.
    explicit = doc.field("facts")
    if isinstance(explicit, dict):
        explicit = [{"predicate": k, "value": v}
                    for k, v in sorted(explicit.items())]
    for item in explicit or []:
        if isinstance(item, dict):
            predicate = item.get("predicate") or item.get("key") \
                or item.get("name")
            if not predicate:
                continue
            value = item["value"] if "value" in item else {
                k: v for k, v in item.items()
                if k not in ("predicate", "key", "name")}
            facts.append(_make_fact(doc, str(predicate), value, registry,
                                    item, variant_keys))
        elif isinstance(item, str) and item.strip():
            facts.append(_make_fact(doc, "note", item, registry))
    # Structured side fields (known predicates + any other field, so new
    # structured data is carried instead of silently dropped).
    seen_fields = set()
    for holder in (doc.doc, doc.entity):
        for field in sorted(holder):
            if field in seen_fields or field in _ENTITY_META_FIELDS \
                    or field in _INTERNAL_FIELDS or field == "entity":
                continue
            seen_fields.add(field)
            value = holder[field]
            if value in (None, "", [], {}):
                continue
            predicate = _FACT_FIELDS.get(field, field)
            if field == "attributes" and isinstance(value, dict):
                for key in sorted(value):
                    if value[key] not in (None, "", [], {}):
                        facts.append(_make_fact(
                            doc, f"attributes.{key}", value[key], registry))
            elif isinstance(value, list):
                for item in value:
                    if item not in (None, "", [], {}):
                        facts.append(_make_fact(
                            doc, predicate, item, registry,
                            item if isinstance(item, dict) else None,
                            variant_keys))
            else:
                facts.append(_make_fact(
                    doc, predicate, value, registry,
                    value if isinstance(value, dict) else None, variant_keys))
    if not facts:
        facts.append(_make_fact(doc, "summary", doc.summary or doc.name,
                                registry))
    return facts


# --- relations ---------------------------------------------------------------

def relations_for(items, default_doc, resolver, registry, report):
    """Relation records for raw items; default_doc is the implied source
    entity for document-local relations (None for cross-links.json)."""
    relations = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        from_ref = item.get("from_key") or item.get("fromKey") \
            or item.get("from_id") or item.get("fromId") or item.get("from")
        to_ref = item.get("to_key") or item.get("toKey") \
            or item.get("to_id") or item.get("toId") or item.get("to") \
            or item.get("target") or item.get("targetName")
        source_doc = resolver.resolve(
            from_ref, item.get("fromType") or item.get("from_type")) \
            if from_ref else default_doc
        target_doc = resolver.resolve(
            to_ref, item.get("toType") or item.get("to_type")
            or item.get("targetType")) if to_ref else None
        if source_doc is None or target_doc is None:
            report["unresolved_relations"].append({
                "entity": default_doc.stable_key if default_doc else None,
                "from": _jsonable(from_ref), "to": _jsonable(to_ref),
                "kind": item.get("kind") or item.get("type")})
            continue
        if source_doc.stable_key == target_doc.stable_key:
            report["self_relations_dropped"] += 1
            continue
        kind = str(item.get("kind") or item.get("type") or "").strip()
        if not kind or kind in ("unknown", "不明"):
            kind = "related"
        else:
            kind = kind.replace("-", "_")
        raw_conditions = item.get("conditions") or {}
        conditions = ({"note": raw_conditions} if isinstance(raw_conditions, str)
                      else dict(raw_conditions))
        for key in ("role", "note", "basis", "file", "evidence"):
            if item.get(key) and key not in conditions:
                conditions[key] = item[key]
        quantity = item.get("quantity")
        record = {
            "from_key": source_doc.stable_key,
            "to_key": target_doc.stable_key, "kind": kind,
            "quantity": quantity if isinstance(quantity, (int, float))
            and not isinstance(quantity, bool) else None,
            "quantity_text": item.get("quantity_text")
            or item.get("quantityText")
            or (str(quantity) if quantity is not None else None),
            "conditions": _jsonable(conditions),
            "freshness": freshness_of(item["freshness"])
            if item.get("freshness") else source_doc.freshness,
            "valid_from": _iso_date(item.get("valid_from")
                                    or item.get("validFrom")),
            "valid_until": _iso_date(item.get("valid_until")
                                     or item.get("validUntil")),
            "source_key": _fact_source(item, registry, source_doc),
        }
        record["natural_key_hash"] = relation_natural_key(record)
        record["content_hash"] = content_hash(
            {k: v for k, v in record.items() if k != "content_hash"})
        relations.append(record)
    return relations


# --- vocabulary / alias files ------------------------------------------------

def vocabulary_records(specs, registry, report):
    rows_by_term = {}
    for _relpath, data in specs:
        source_key_by_id = {}
        for source_id, info in sorted((data.get("sources") or {}).items()):
            info = info if isinstance(info, dict) else {}
            key = f"search-vocabulary:{source_id}"
            source_key_by_id[source_id] = key
            if key not in registry.sources:
                name = info.get("name") or source_id
                registry.sources[key] = {
                    "source_key": key,
                    "source_type": "official" if str(name).startswith("公式")
                    else "community",
                    "title": name, "url": info.get("url"),
                    "retrieved_at": _iso_date(info.get("observed")),
                    "published_at": None, "content_hash": None,
                    "snapshot_uri": None,
                    "metadata": {"observed": info.get("observed")},
                }
        for entry in data.get("vocabulary") or []:
            if not isinstance(entry, dict) or not entry.get("term") \
                    or not entry.get("expansion"):
                continue
            source_keys = []
            for ref in entry.get("sources") or entry.get("source_keys") or []:
                key = source_key_by_id.get(ref, ref)
                if key in registry.sources and key not in source_keys:
                    source_keys.append(key)
            if not source_keys:
                # No source, no vocabulary (validator enforces this too).
                report["vocabulary_dropped_no_source"].append(entry["term"])
                continue
            confidence = entry.get("confidence")
            row = {
                "term": entry["term"],
                "normalized_term": normalize(entry["term"]),
                "expansion": entry["expansion"],
                "confidence": confidence if confidence in ("multi", "single")
                else "multi",
                "source_keys": sorted(source_keys),
            }
            existing = rows_by_term.get(row["normalized_term"])
            if existing and existing != row:
                report["vocabulary_conflicts"].append(entry["term"])
                continue
            rows_by_term[row["normalized_term"]] = row
    return [rows_by_term[key] for key in sorted(rows_by_term)]


def alias_file_records(specs, resolver, report):
    rows = []
    for _relpath, data in specs:
        for entry in data.get("aliases") or []:
            if not isinstance(entry, dict) or not entry.get("alias"):
                continue
            target = resolver.resolve(entry.get("target"),
                                      entry.get("targetType"))
            if target is None:
                report["unresolved_alias_targets"].append({
                    "alias": entry["alias"], "target": entry.get("target")})
                continue
            rows.append({
                "entity_key": target.stable_key,
                "alias": str(entry["alias"]).strip(),
                "normalized_alias": normalize(entry["alias"]),
                "alias_type": ALIAS_TYPE_MAP.get(
                    entry.get("alias_type") or entry.get("type")
                    or ("abbreviation" if entry.get("confidence")
                        else "alias"), "alias"),
            })
    return rows


# --- assembly ----------------------------------------------------------------

def build_snapshot(entities_dir, out_dir, dataset_version,
                   vocabulary_path=None, force=False,
                   strict_relations=False, validate=True, calculations_path=None):
    """Generate a snapshot from entity documents; return a report dict."""
    entities_dir, out_dir = Path(entities_dir), Path(out_dir)
    if not dataset_version:
        raise ValueError("dataset_version is required")
    if (out_dir / "manifest.json").exists() and not force:
        raise ValueError(
            f"{out_dir} already contains a snapshot; pass force to overwrite")
    try:
        out_dir.resolve().relative_to(entities_dir.resolve())
        raise ValueError("output directory must not be inside the "
                         "entities directory")
    except ValueError as exc:
        if "must not be inside" in str(exc):
            raise

    report = {
        "dataset_version": dataset_version,
        "slug_collisions": [], "skipped_files": [],
        "unresolved_relations": [], "self_relations_dropped": 0,
        "unresolved_alias_targets": [], "unresolved_view_links": 0,
        "dropped_old_info_blocks": 0, "visibility_downgrades": [],
        "summary_fallbacks": 0, "vocabulary_dropped_no_source": [],
        "vocabulary_conflicts": [],
    }
    docs, vocabulary_specs, alias_specs, relation_specs, skipped = \
        load_input(entities_dir)
    report["skipped_files"] = skipped
    if vocabulary_path:
        data = json.loads(Path(vocabulary_path).read_text(encoding="utf-8"))
        vocabulary_specs.append((str(vocabulary_path), data))
    assign_stable_keys(docs, report)
    docs.sort(key=lambda d: d.stable_key)
    resolver = Resolver(docs)
    registry = SourceRegistry()

    # Primary sources first, in stable-key order, so source titles and
    # keys do not depend on file order.
    for doc in docs:
        keys = [registry.add(spec)
                for spec in doc.entity.get("sources") or []]
        doc.primary_source_key = keys[0] if keys else GENERATED_SOURCE_KEY

    entities, aliases, categories, variants = [], [], [], []
    relations, facts, chunks, views = [], [], [], []
    variant_keys_by_entity = {}
    for doc in docs:
        entity = doc.entity
        document = build_document(doc, resolver, report, registry)
        if not doc.summary:
            first = next((_block_text(b) for s in document["sections"]
                          for b in s["blocks"] if _block_text(b)), "")
            doc.summary = first[:200]
            report["summary_fallbacks"] += 1
        visibility = entity.get("visibility")
        if visibility not in ("public", "search_only", "archive"):
            visibility = "archive" if doc.freshness in ("old", "archive") \
                else "public"
        if visibility == "public" and (
                doc.freshness in ("old", "archive")
                or not doc.summary.strip()):
            visibility = "archive" if doc.freshness in ("old", "archive") \
                else "search_only"
            report["visibility_downgrades"].append(doc.stable_key)
        doc.visibility = visibility

        attributes = {}
        if isinstance(entity.get("attributes"), dict):
            attributes.update(_jsonable(entity["attributes"]))
        for field, key in (("subcategory", "subcategory"),
                           ("region", "region"), ("band", "band"),
                           ("slot", "slot"), ("sourceName", "source_name")):
            if entity.get(field) is not None:
                attributes[key] = entity[field]
        if doc.doc_id:
            attributes["legacy_id"] = doc.legacy_view_id or doc.doc_id
        entities.append({
            "stable_key": doc.stable_key, "type": doc.type,
            "slug": doc.slug, "name": doc.name,
            "normalized_name": normalize(doc.name) or normalize(doc.slug),
            "summary": doc.summary, "description": doc.summary,
            "freshness": doc.freshness, "reach": doc.reach,
            "visibility": visibility, "attributes": attributes,
            "primary_source_key": doc.primary_source_key,
            "content_hash": content_hash({
                "name": doc.name, "summary": doc.summary,
                "freshness": doc.freshness, "reach": doc.reach,
                "document": document}),
            "updated_at": _iso_date(entity.get("updated_at")
                                    or entity.get("updatedAt")),
        })

        seen_aliases = {normalize(doc.name)}
        for alias, alias_type in _alias_specs(doc):
            normalized = normalize(alias)
            if normalized and normalized not in seen_aliases:
                seen_aliases.add(normalized)
                aliases.append({"entity_key": doc.stable_key, "alias": alias,
                                "normalized_alias": normalized,
                                "alias_type": alias_type})

        category_rows = [(doc.type if not (
            entity.get("subcategory") == "ライセンススキル")
            else "skill/license", 0)]
        subcategory = entity.get("subcategory")
        if subcategory and subcategory != "ライセンススキル":
            category_rows.append((f"{doc.type}/{subcategory}", 1))
        if entity.get("region"):
            category_rows.append((f"region/{entity['region']}", 2))
        for extra in entity.get("categories") or doc.field("categories") \
                or []:
            path = extra.get("category_path") if isinstance(extra, dict) \
                else extra
            if path:
                category_rows.append((str(path), len(category_rows)))
        seen_categories = set()
        for path, sort_order in category_rows:
            if path not in seen_categories:
                seen_categories.add(path)
                categories.append({"entity_key": doc.stable_key,
                                   "category_path": path,
                                   "sort_order": sort_order})

        variant_keys = set()
        for variant in doc.field("variants") or []:
            if not isinstance(variant, dict):
                continue
            variant_key = variant.get("variant_key") \
                or variant.get("variantKey") or variant.get("key")
            if not variant_key or variant_key in variant_keys:
                continue
            variant_keys.add(variant_key)
            variants.append({
                "entity_key": doc.stable_key, "variant_key": variant_key,
                "name": str(variant.get("name") or variant_key),
                "reach": reach_of(variant.get("reach") or doc.reach),
                "freshness": freshness_of(variant.get("freshness")
                                          or doc.freshness),
                "attributes": _jsonable(variant.get("attributes") or {}),
            })
        variant_keys_by_entity[doc.stable_key] = variant_keys

        if visibility == "public":
            views.append({"entity_key": doc.stable_key, "schema_version": 1,
                          "document": document,
                          "content_hash": content_hash(document)})
        if visibility in ("public", "search_only"):
            chunks.extend(chunks_from_document(doc, document))
        facts.extend(facts_for(doc, registry, variant_keys))
        relations.extend(relations_for(doc.field("relations"), doc,
                                       resolver, registry, report))

    for _relpath, data in relation_specs:
        relations.extend(relations_for(data.get("links"), None,
                                       resolver, registry, report))
    # HTML is used only for route/edge compatibility. Entity knowledge and
    # structured facts are read directly from JSON, never from packed files.
    from entity_input_adapters import view_link_paths
    by_view = {doc.view_path: doc for doc in docs if doc.view_path}
    known_pairs = {(row["from_key"], row["to_key"]) for row in relations}
    compatibility_edges = 0
    for doc in docs:
        if not doc.view_path:
            continue
        for target in view_link_paths(doc.view_path):
            other = by_view.get(target)
            if other is None or other is doc:
                continue
            pair = (doc.stable_key, other.stable_key)
            if pair in known_pairs:
                continue
            relations.extend(relations_for(
                [{"to": other.stable_key, "kind": "related"}], doc,
                resolver, registry, report))
            known_pairs.add(pair)
            compatibility_edges += 1
    report["view_compatibility_edges"] = compatibility_edges
    aliases.extend(alias_file_records(alias_specs, resolver, report))
    vocabulary = vocabulary_records(vocabulary_specs, registry, report)

    if strict_relations and report["unresolved_relations"]:
        raise ValueError(
            f"{len(report['unresolved_relations'])} unresolved relations, "
            f"first: {report['unresolved_relations'][0]}")

    # De-duplicate by the uniqueness keys the validator enforces.
    def dedup(rows, key):
        seen, out = set(), []
        for row in rows:
            marker = key(row)
            if marker not in seen:
                seen.add(marker)
                out.append(row)
        return out

    aliases = dedup(
        [a for a in aliases if a["normalized_alias"]],
        lambda a: (a["entity_key"], a["normalized_alias"], a["alias_type"]))
    categories = dedup(categories,
                       lambda c: (c["entity_key"], c["category_path"]))
    relations = dedup(relations, lambda r: r["natural_key_hash"])
    facts = dedup(facts, lambda f: f["natural_key_hash"])

    records = {
        "sources.jsonl": registry.sorted_records(),
        "entities.jsonl": sorted(entities, key=lambda r: r["stable_key"]),
        "aliases.jsonl": sorted(aliases, key=lambda r: (
            r["entity_key"], r["normalized_alias"], r["alias_type"])),
        "categories.jsonl": sorted(categories, key=lambda r: (
            r["entity_key"], r["sort_order"], r["category_path"])),
        "variants.jsonl": sorted(variants, key=lambda r: (
            r["entity_key"], r["variant_key"])),
        "relations.jsonl": sorted(relations, key=lambda r: (
            r["from_key"], r["to_key"], r["kind"], r["natural_key_hash"])),
        "facts.jsonl": sorted(facts, key=lambda r: (
            r["entity_key"], r["predicate"], r["natural_key_hash"])),
        "chunks.jsonl": sorted(chunks, key=lambda r: (
            r["entity_key"], r["sort_order"])),
        "views.jsonl": sorted(views, key=lambda r: r["entity_key"]),
        "vocabulary.jsonl": vocabulary,
    }
    if calculations_path is not None:
        from calc_definitions import KEY, validate_document
        calculations = json.loads(Path(calculations_path).read_text(encoding="utf-8"))
        validate_document(calculations)
        records["calc_definitions.jsonl"] = [{"definition_key": KEY, "document": calculations,
                                              "content_hash": content_hash(calculations)}]
    manifest = write_snapshot(out_dir, records, {
        "dataset_version": dataset_version,
        # No generated_at: determinism (design 6.4).  Provenance only.
        "source": {"kind": "entity-documents",
                   "entity_documents": len(docs)},
    })
    report["counts"] = manifest["counts"]
    report["entity_documents"] = len(docs)
    report["facts_by_predicate"] = {}
    for fact in records["facts.jsonl"]:
        predicate = fact["predicate"]
        report["facts_by_predicate"][predicate] = \
            report["facts_by_predicate"].get(predicate, 0) + 1
    report["relation_kinds"] = {}
    for relation in records["relations.jsonl"]:
        kind = relation["kind"]
        report["relation_kinds"][kind] = \
            report["relation_kinds"].get(kind, 0) + 1
    for key in ("unresolved_relations", "unresolved_alias_targets",
                "skipped_files", "slug_collisions",
                "visibility_downgrades"):
        report[key + "_count"] = len(report[key])
        report[key] = report[key][:20]
    if validate and validate_snapshot is not None:
        validation = validate_snapshot(out_dir)
        report["valid"] = validation["ok"]
        report["validation_errors"] = validation["errors"][:20]
        report["validation_warnings"] = validation["warnings"][:20]
        report["total_bytes"] = validation["total_bytes"]
    else:
        report["valid"] = None
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--entities-dir", "--input", dest="entities_dir",
                        required=True,
                        help="directory of entity-document JSON files")
    parser.add_argument("--out", required=True,
                        help="snapshot output directory")
    parser.add_argument("--dataset-version", required=True,
                        help="snapshot dataset version, e.g. 2026-12-22.1")
    parser.add_argument("--vocabulary",
                        help="search-vocabulary JSON file to embed "
                             "(default: search-vocabulary.json in the "
                             "entities directory, if present)")
    parser.add_argument("--calculations", help="verified shared calculation document")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing snapshot in --out")
    parser.add_argument("--strict-relations", action="store_true",
                        help="fail instead of dropping relations whose "
                             "endpoint cannot be resolved")
    parser.add_argument("--no-validate", action="store_true",
                        help="skip validate_snapshot after writing")
    args = parser.parse_args(argv)
    try:
        report = build_snapshot(
            args.entities_dir, args.out, args.dataset_version,
            vocabulary_path=args.vocabulary, force=args.force,
            strict_relations=args.strict_relations,
            validate=not args.no_validate, calculations_path=args.calculations)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["valid"] is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
