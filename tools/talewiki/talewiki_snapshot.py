"""Shared TaleWiki snapshot format: writing, loading and validation.

A snapshot is a directory (or an archive of one) containing manifest.json
plus one JSONL file per table. Records reference each other by stable keys
(entity stable_key, source source_key, variant_key), never by numeric ids;
the ingest job assigns numeric ids when loading PostgreSQL.

See snapshot-format.md for the field-by-field definition. Standard library
only, so the same code runs locally, in tests and in GitHub Actions.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from pathlib import Path

FORMAT_VERSION = 1
EMBEDDING_DIMENSIONS = 768

ENTITY_TYPES = (
    "item", "monster", "npc", "place", "content",
    "system", "skill", "quest", "recipe", "character",
)
FRESHNESS = ("current", "near_current", "unknown", "old", "archive")
REACH = ("mainstream", "top", "general", "archive")
VISIBILITY = ("public", "search_only", "archive")
SOURCE_TYPES = ("talewiki", "official", "community", "observation", "generated")
ALIAS_TYPES = ("alias", "old_name", "abbreviation", "reading", "variant")
CHUNK_KINDS = ("summary", "procedure", "table", "formula", "note", "history")
VOCABULARY_CONFIDENCE = ("multi", "single")

# file name -> (required fields, enum fields)
FILES = {
    "sources.jsonl": (
        ("source_key", "source_type", "title"),
        {"source_type": SOURCE_TYPES},
    ),
    "entities.jsonl": (
        ("stable_key", "type", "slug", "name", "normalized_name", "summary",
         "freshness", "reach", "visibility", "content_hash"),
        {"type": ENTITY_TYPES, "freshness": FRESHNESS,
         "reach": REACH, "visibility": VISIBILITY},
    ),
    "aliases.jsonl": (
        ("entity_key", "alias", "normalized_alias", "alias_type"),
        {"alias_type": ALIAS_TYPES},
    ),
    "categories.jsonl": (("entity_key", "category_path"), {}),
    "variants.jsonl": (
        ("entity_key", "variant_key", "name", "reach", "freshness"),
        {"reach": REACH, "freshness": FRESHNESS},
    ),
    "relations.jsonl": (
        ("from_key", "to_key", "kind", "freshness", "source_key",
         "natural_key_hash", "content_hash"),
        {"freshness": FRESHNESS},
    ),
    "facts.jsonl": (
        ("entity_key", "predicate", "freshness", "source_key",
         "natural_key_hash", "content_hash"),
        {"freshness": FRESHNESS},
    ),
    "chunks.jsonl": (
        ("entity_key", "section_path", "kind", "body", "search_text",
         "freshness", "reach", "source_key", "content_hash"),
        {"kind": CHUNK_KINDS, "freshness": FRESHNESS, "reach": REACH},
    ),
    "views.jsonl": (
        ("entity_key", "schema_version", "document", "content_hash"), {},
    ),
    # Search vocabulary: concept/abbreviation terms that do not belong to
    # one entity (N = normal difficulty, EX = EX mode, ...). The BFF
    # expands them into search terms before candidate selection.
    "calc_definitions.jsonl": (("definition_key", "document", "content_hash"), {}),
    "vocabulary.jsonl": (
        ("term", "normalized_term", "expansion", "confidence", "source_keys"),
        {"confidence": VOCABULARY_CONFIDENCE},
    ),
}

# Files added after format_version 1 snapshots were already in storage.
# A snapshot without an optional file (and without a manifest entry for
# it) is still valid and loads as empty; new snapshots always write the
# file, possibly empty, so absence stays distinguishable from truncation.
OPTIONAL_FILES = frozenset({"vocabulary.jsonl", "calc_definitions.jsonl"})

# Phrases that must never appear in publicly visible view/chunk text: views
# show current information only; old-spec notes stay in internal data.
OLD_INFO_MARKERS = ("旧仕様", "削除されました", "資料棚", "旧情報", "現行経路ではない")


def normalize(text: str) -> str:
    """Search normalization: NFKC, lowercase, drop whitespace and symbols."""
    text = unicodedata.normalize("NFKC", text or "").lower()
    return "".join(ch for ch in text if ch.isalnum())


def slugify(title: str) -> str:
    """URL slug keeping Japanese letters/digits; other runs become '-'."""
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


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(value) -> str:
    if isinstance(value, str):
        data = value.encode("utf-8")
    else:
        data = canonical_json(value).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def relation_natural_key(record: dict) -> str:
    return content_hash({
        "from": record.get("from_key"), "to": record.get("to_key"),
        "kind": record.get("kind"),
        "quantity_text": record.get("quantity_text"),
        "conditions": record.get("conditions") or {},
        "source": record.get("source_key"),
    })


def fact_natural_key(record: dict) -> str:
    return content_hash({
        "entity": record.get("entity_key"),
        "variant": record.get("variant_key"),
        "predicate": record.get("predicate"),
        "value": record.get("value"),
        "source": record.get("source_key"),
    })


def write_snapshot(directory, records: dict, manifest_meta: dict) -> dict:
    """Write JSONL files + manifest.json; returns the manifest dict."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in FILES:
        rows = records.get(name, [])
        data = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
        ).encode("utf-8")
        (directory / name).write_bytes(data)
        files[name] = {
            "count": len(rows),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    calc_rows = records.get("calc_definitions.jsonl", [])
    if calc_rows:
        manifest_meta = {**manifest_meta, "calculations": {k: calc_rows[0]["document"][k] for k in ("version", "sha256")}}
    manifest = {
        "format_version": FORMAT_VERSION,
        "embedding": {"dimensions": EMBEDDING_DIMENSIONS},
        **manifest_meta,
        "files": files,
        "counts": {name.removesuffix(".jsonl"): info["count"]
                   for name, info in files.items()},
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def snapshot_fingerprint(manifest):
    """Content identity independent of release version, timestamps and tar bytes."""
    return content_hash({
        "format_version": manifest["format_version"],
        "files": {name: {key: info[key] for key in ("sha256", "count")}
                  for name, info in sorted(manifest["files"].items())},
    })


def load_snapshot(directory):
    """Return (manifest, {file_name: [records]}); raise ValueError on bad JSON."""
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    records = {}
    for name in FILES:
        path = directory / name
        rows = []
        if path.exists():
            for line_no, line in enumerate(
                    path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{name}:{line_no}: invalid JSON: {exc}") from exc
        records[name] = rows
    return manifest, records


def _document_refs(document):
    """Yield ('entity'|'source', key) referenced inside a view document."""
    if isinstance(document, dict):
        for key, value in document.items():
            if key == "entityId" and isinstance(value, str):
                yield "entity", value
            elif key == "entityIds" and isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        yield "entity", item
            elif key == "sourceIds" and isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        yield "source", item
            else:
                yield from _document_refs(value)
    elif isinstance(document, list):
        for item in document:
            yield from _document_refs(item)


def _document_text(document) -> str:
    parts = []

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ("text", "heading") and isinstance(item, str):
                    parts.append(item)
                elif key in ("items", "rows"):
                    walk(item)
                elif isinstance(item, (dict, list)):
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    parts.append(item)
                else:
                    walk(item)

    walk(document)
    return "\n".join(parts)


def validate_snapshot(directory, warn_bytes=250 * 1024 * 1024,
                      fail_bytes=800 * 1024 * 1024) -> dict:
    """Validate a snapshot directory; returns a JSON-serializable report."""
    directory = Path(directory)
    errors, warnings = [], []

    def error(message):
        errors.append(message)

    if not (directory / "manifest.json").exists():
        return {"ok": False, "errors": ["manifest.json is missing"],
                "warnings": [], "counts": {}, "total_bytes": 0}
    try:
        manifest, records = load_snapshot(directory)
    except (ValueError, OSError) as exc:
        return {"ok": False, "errors": [str(exc)], "warnings": [],
                "counts": {}, "total_bytes": 0}

    if manifest.get("format_version") != FORMAT_VERSION:
        error(f"unsupported format_version: {manifest.get('format_version')!r}")
    if not manifest.get("dataset_version"):
        error("manifest.dataset_version is missing")
    embedding = manifest.get("embedding") or {}
    if embedding.get("dimensions") not in (None, EMBEDDING_DIMENSIONS):
        error(f"embedding dimensions must be {EMBEDDING_DIMENSIONS}")

    total_bytes = 0
    manifest_files = manifest.get("files") or {}
    for name in FILES:
        path = directory / name
        info = manifest_files.get(name)
        if info is None:
            if name in OPTIONAL_FILES and not path.exists():
                continue
            if name in OPTIONAL_FILES:
                error(f"{name} is present but not listed in the manifest")
            else:
                error(f"manifest.files is missing {name}")
            continue
        if not path.exists():
            error(f"{name} is listed in the manifest but missing on disk")
            continue
        data = path.read_bytes()
        total_bytes += len(data)
        if hashlib.sha256(data).hexdigest() != info.get("sha256"):
            error(f"{name}: sha256 does not match the manifest")
        if len(data) != info.get("bytes"):
            error(f"{name}: byte size does not match the manifest")
        if len(records[name]) != info.get("count"):
            error(f"{name}: record count does not match the manifest")
    for extra in sorted(p.name for p in directory.glob("*.jsonl")):
        if extra not in FILES:
            warnings.append(f"unlisted JSONL file ignored: {extra}")
    if total_bytes > fail_bytes:
        error(f"snapshot is {total_bytes} bytes, over the {fail_bytes} byte limit")
    elif total_bytes > warn_bytes:
        warnings.append(f"snapshot is {total_bytes} bytes, over the "
                        f"{warn_bytes} byte warning threshold")

    # Per-record required fields and enums.
    for name, (required, enums) in FILES.items():
        for index, row in enumerate(records[name]):
            if not isinstance(row, dict):
                error(f"{name}[{index}]: record is not an object")
                continue
            for field in required:
                if row.get(field) is None or row.get(field) == "":
                    # summary/body emptiness is checked separately below.
                    if field not in ("summary", "section_path"):
                        error(f"{name}[{index}]: missing required field {field}")
            for field, allowed in enums.items():
                if row.get(field) is not None and row[field] not in allowed:
                    error(f"{name}[{index}]: {field}={row[field]!r} is not one of {allowed}")

    sources = records["sources.jsonl"]
    entities = records["entities.jsonl"]
    source_keys = [row.get("source_key") for row in sources]
    entity_keys = [row.get("stable_key") for row in entities]
    if len(set(source_keys)) != len(source_keys):
        error("duplicate source_key in sources.jsonl")
    if len(set(entity_keys)) != len(entity_keys):
        error("duplicate stable_key in entities.jsonl")
    type_slug = [(row.get("type"), row.get("slug")) for row in entities]
    if len(set(type_slug)) != len(type_slug):
        error("duplicate (type, slug) in entities.jsonl")
    calc_rows = records["calc_definitions.jsonl"]
    if len(calc_rows) > 1:
        error("calc_definitions must contain at most one shared document")
    for row in calc_rows:
        try:
            from calc_definitions import KEY, validate_document
            if row["definition_key"] != KEY or row["content_hash"] != content_hash(row["document"]):
                raise ValueError("calculation record identity/hash mismatch")
            payload = validate_document(row["document"])
            for definition in payload["rules"]:
                if any(key not in entity_keys for key in definition["entity_refs"]):
                    raise ValueError("calculation rule references an unknown entity")
            for parameter in payload["parameter_sets"]:
                if any(key not in entity_keys for key in parameter["entity_refs"]):
                    raise ValueError("calculation parameter references an unknown entity")
            if manifest.get("calculations") != {k: row["document"][k] for k in ("version", "sha256")}:
                raise ValueError("calculation manifest version/hash mismatch")
        except (ValueError, KeyError, TypeError) as exc:
            error(str(exc))
    if manifest.get("calculations") and not calc_rows:
        error("calculation manifest points to empty/missing definitions")
    source_set, entity_set = set(source_keys), set(entity_keys)
    entity_by_key = {row.get("stable_key"): row for row in entities}

    for row in entities:
        key = row.get("stable_key")
        if row.get("primary_source_key") and row["primary_source_key"] not in source_set:
            error(f"entity {key}: unknown primary_source_key {row['primary_source_key']}")
        if row.get("visibility") == "public":
            if row.get("freshness") in ("old", "archive"):
                error(f"entity {key}: old/archive entity must not be public")
            if not (row.get("summary") or "").strip():
                error(f"entity {key}: public entity has an empty summary")
        if row.get("normalized_name") != normalize(row.get("name") or ""):
            warnings.append(f"entity {key}: normalized_name does not match normalize(name)")

    variant_keys = set()
    for row in records["variants.jsonl"]:
        pair = (row.get("entity_key"), row.get("variant_key"))
        if pair in variant_keys:
            error(f"duplicate variant {pair}")
        variant_keys.add(pair)
        if row.get("entity_key") not in entity_set:
            error(f"variant {pair}: unknown entity")

    seen = set()
    for row in records["aliases.jsonl"]:
        pair = (row.get("entity_key"), row.get("normalized_alias"), row.get("alias_type"))
        if pair in seen:
            error(f"duplicate alias {pair}")
        seen.add(pair)
        if row.get("entity_key") not in entity_set:
            error(f"alias {row.get('alias')!r}: unknown entity {row.get('entity_key')}")
    seen = set()
    for row in records["categories.jsonl"]:
        pair = (row.get("entity_key"), row.get("category_path"))
        if pair in seen:
            error(f"duplicate category {pair}")
        seen.add(pair)
        if row.get("entity_key") not in entity_set:
            error(f"category {pair}: unknown entity")

    seen = set()
    for row in records["vocabulary.jsonl"]:
        normalized = row.get("normalized_term")
        if normalized in seen:
            error(f"duplicate vocabulary normalized_term {normalized!r}")
        seen.add(normalized)
        if normalized != normalize(row.get("term") or ""):
            error(f"vocabulary {row.get('term')!r}: normalized_term does "
                  "not match normalize(term)")
        if not normalize(row.get("expansion") or ""):
            error(f"vocabulary {row.get('term')!r}: expansion is empty")
        source_keys = row.get("source_keys")
        if not isinstance(source_keys, list) or not source_keys:
            error(f"vocabulary {row.get('term')!r}: source_keys must be a "
                  "non-empty list (no source, no vocabulary)")
        else:
            for source_key in source_keys:
                if source_key not in source_set:
                    error(f"vocabulary {row.get('term')!r}: unknown "
                          f"source_key {source_key!r}")

    def check_refs(name, rows, entity_fields):
        for row in rows:
            for field in entity_fields:
                if row.get(field) not in entity_set:
                    error(f"{name}: unknown {field} {row.get(field)!r}")
            if row.get("source_key") not in source_set:
                error(f"{name}: unknown source_key {row.get('source_key')!r} "
                      "(every relation/fact/chunk needs a source)")
            if row.get("variant_key") is not None and \
                    (row.get("entity_key"), row["variant_key"]) not in variant_keys:
                error(f"{name}: unknown variant {row.get('entity_key')}/{row['variant_key']}")

    relations = records["relations.jsonl"]
    check_refs("relations.jsonl", relations, ("from_key", "to_key"))
    hashes = [row.get("natural_key_hash") for row in relations]
    if len(set(hashes)) != len(hashes):
        error("duplicate relation natural_key_hash")
    for row in relations:
        if row.get("from_key") == row.get("to_key"):
            error(f"relation {row.get('from_key')}: self relation")
        if row.get("natural_key_hash") != relation_natural_key(row):
            error(f"relation {row.get('from_key')}->{row.get('to_key')}: "
                  "natural_key_hash does not match its fields")

    facts = records["facts.jsonl"]
    check_refs("facts.jsonl", facts, ("entity_key",))
    hashes = [row.get("natural_key_hash") for row in facts]
    if len(set(hashes)) != len(hashes):
        error("duplicate fact natural_key_hash")
    for row in facts:
        if row.get("natural_key_hash") != fact_natural_key(row):
            error(f"fact {row.get('entity_key')}/{row.get('predicate')}: "
                  "natural_key_hash does not match its fields")

    chunks = records["chunks.jsonl"]
    check_refs("chunks.jsonl", chunks, ("entity_key",))
    for row in chunks:
        entity = entity_by_key.get(row.get("entity_key")) or {}
        if not (row.get("body") or "").strip():
            error(f"chunk {row.get('entity_key')}/{row.get('section_path')}: empty body")
        if entity.get("visibility") == "public" and row.get("kind") != "history":
            if row.get("freshness") in ("old", "archive"):
                error(f"chunk {row.get('entity_key')}/{row.get('section_path')}: "
                      "old/archive chunk on a public entity")
            for marker in OLD_INFO_MARKERS:
                if marker in (row.get("body") or ""):
                    error(f"chunk {row.get('entity_key')}/{row.get('section_path')}: "
                          f"old-info marker {marker!r} in public chunk text")
                    break

    views = records["views.jsonl"]
    view_keys = [row.get("entity_key") for row in views]
    if len(set(view_keys)) != len(view_keys):
        error("duplicate view entity_key")
    for row in views:
        key = row.get("entity_key")
        entity = entity_by_key.get(key)
        if entity is None:
            error(f"view {key}: unknown entity")
            continue
        if entity.get("visibility") != "public":
            error(f"view {key}: view for a non-public entity")
        document = row.get("document") or {}
        sections = document.get("sections")
        if document.get("schemaVersion") != 1 or not isinstance(sections, list):
            error(f"view {key}: document must have schemaVersion 1 and sections")
            continue
        for section in sections:
            if not section.get("blocks"):
                error(f"view {key}: empty section {section.get('heading')!r}")
        for kind, ref in _document_refs(document):
            known = entity_set if kind == "entity" else source_set
            if ref not in known:
                error(f"view {key}: unresolved {kind} reference {ref!r}")
        text = _document_text(document)
        for marker in OLD_INFO_MARKERS:
            if marker in text:
                error(f"view {key}: old-info marker {marker!r} in public view text")
                break

    counts = {name.removesuffix(".jsonl"): len(records[name]) for name in FILES}
    return {
        "ok": not errors,
        "dataset_version": manifest.get("dataset_version"),
        "counts": counts,
        "total_bytes": total_bytes,
        "errors": errors,
        "warnings": warnings,
    }
