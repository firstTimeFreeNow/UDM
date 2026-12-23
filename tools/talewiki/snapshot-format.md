# TaleWiki snapshot format

A snapshot is the immutable unit of knowledge data moved from generation to
the database. It is a directory — or a `.tar.gz` / `.zip` archive of that
directory with the files at the archive root — containing `manifest.json`
plus one JSONL file per table. Snapshots live in object storage, never in
Git. Records reference each other by stable keys, never by numeric ids; the
ingest job assigns numeric ids at load time.

## manifest.json

| Field | Meaning |
|---|---|
| `format_version` | `1` |
| `dataset_version` | Snapshot id; releases use the version in `snapshot/v<version>`. The ingest workflow input must match it. |
| `generated_at` | Optional ISO 8601 generation time. Direct generation omits wall-clock timestamps for reproducibility. |
| `source` | Free-form provenance (converter, packed snapshot date, …) |
| `embedding.dimensions` | `768` |
| `files` | Per-file `{count, bytes, sha256}`; verified before any DB write |
| `counts` | Record counts by table name (without `.jsonl`) |
| `generation.input_manifest_sha256` | SHA-256 of the exact input manifest bytes pinned by the release commit |
| `generation.reference_date` | Fixed date used for expiry/freshness decisions |
| `release` | Release `{tag, sha}` added after generation; the SHA identifies the code and small inputs |

The input manifest lives in Git; the generated output manifest lives with the
snapshot in object storage. Their hashes are not expected to match. The output
references the input manifest hash, avoiding a generated-hash commit cycle.
`snapshot_fingerprint()` identifies the JSONL content independently of release
metadata and archive bytes. The compressed archive itself is deterministic
(fixed gzip/tar timestamps and ownership).

## JSONL files

One JSON object per line, UTF-8. Field names match the PostgreSQL columns
in `migrations/0002_knowledge_schema.sql` unless noted.

### sources.jsonl
`source_key` (unique, e.g. `url:<hash>`, `generated:<name>`), `source_type`
(`talewiki` / `official` / `community` / `observation` / `generated`),
`title`, `url`, `retrieved_at`, `published_at`, `content_hash`,
`snapshot_uri`, `metadata` (object).

### entities.jsonl
`stable_key` (unique, `<type>:<slug>`, e.g. `skill:調合スキル`), `type`
(`item` / `monster` / `npc` / `place` / `content` / `system` / `skill` /
`quest` / `recipe` / `character`), `slug` (unique per type; Japanese
letters/digits kept, other runs become `-`, duplicates get `-2`, `-3`, … in
legacy-id order), `name`, `normalized_name` (NFKC + lowercase + alphanumerics
only), `summary` (search result + embedding input; required non-empty for
public entities), `description`, `freshness`
(`current` / `near_current` / `unknown` / `old` / `archive`), `reach`
(`mainstream` / `top` / `general` / `archive`), `visibility`
(`public` / `search_only` / `archive`; `old`/`archive` freshness must not be
`public`), `attributes` (object), `primary_source_key`, `content_hash`,
`updated_at`.

### aliases.jsonl
`entity_key`, `alias`, `normalized_alias`, `alias_type`
(`alias` / `old_name` / `abbreviation` / `reading` / `variant`).
Unique per (`entity_key`, `normalized_alias`, `alias_type`).

### vocabulary.jsonl
Search vocabulary: concept/abbreviation terms that do not belong to one
entity (e.g. `N` = ノーマル難易度, `EX` = EXモード, `コアボ` =
コアボックス), as opposed to `aliases.jsonl` which always points at one
entity. `term`, `normalized_term` (unique, `normalize(term)`),
`expansion`, `confidence` (`multi` = observed in multiple sources,
`single` = one source), `source_keys` (non-empty list of `sources.jsonl`
keys; no source, no vocabulary). The BFF expands these terms into search
terms before candidate selection. This file is optional for backward
compatibility: snapshots generated before it existed have neither the
file nor a manifest entry and load as empty vocabulary; new snapshots
always write it (possibly empty).

### categories.jsonl
`entity_key`, `category_path` (e.g. `skill/license`, `region/龍泉郷`),
`sort_order`.

### variants.jsonl
`entity_key`, `variant_key` (e.g. `normal` / `hard` / `hell` / `ex`),
`name`, `reach`, `freshness`, `attributes`. Unique per
(`entity_key`, `variant_key`). Difficulty-dependent reach/conditions belong
here, not on the entity.

### relations.jsonl
`from_key`, `to_key`, `kind` (free-form: `drops`, `crafts`, `evolves_to`,
`requires`, `teaches`, `related`, …), `quantity`, `quantity_text`,
`conditions` (object), `freshness`, `valid_from`, `valid_until`,
`source_key` (required — no source, no relation), `natural_key_hash`
(sha256 of the canonical `{from,to,kind,quantity_text,conditions,source}`),
`content_hash`. Self-relations are rejected.

### facts.jsonl
`entity_key`, `variant_key` (nullable), `predicate`, `value` (any JSON),
`value_text`, `value_number`, `unit`, `freshness`, `valid_from`,
`valid_until`, `observed_at`, `expires_at`, `source_key` (required),
`natural_key_hash` (sha256 of canonical
`{entity,variant,predicate,value,source}`), `content_hash`.

### chunks.jsonl
`entity_key`, `variant_key` (nullable), `section_path`, `kind`
(`summary` / `procedure` / `table` / `formula` / `note` / `history`),
`title`, `body`, `search_text` (normalized), `freshness`, `reach`,
`source_key`, `content_hash`, `sort_order`. Public entities must not carry
`old`/`archive` chunks except `kind: history`, and public chunk/view text
must not contain old-spec markers （旧仕様 / 削除されました / 資料棚 /
旧情報 / 現行経路ではない）: views show current information only.

### views.jsonl
`entity_key` (public entities only), `schema_version` (`1`), `document`,
`content_hash`. `document` is the structured view returned by
`GET /v1/talewiki/views/{type}/{slug}`:
`{schemaVersion: 1, sections: [{heading, blocks: [...]}]}` where a block is
`{type: paragraph|list|table|entity_ref|note, text?, items?, rows?,
entityId?, entityIds?, sourceIds?}`. HTML is never stored. Every
`entityId(s)` / `sourceIds` reference must resolve inside the snapshot, and
sections must not be empty.

## Validation

`validate_snapshot.py` (also run inside `ingest.py` before any DB write)
checks manifest hashes/counts/sizes, required fields and enums, uniqueness,
all cross-references, source presence for relations/facts/chunks,
old/archive exclusion from public visibility, view reference resolution,
old-info leakage into public text, and total size (warning over 250MB,
failure over 800MB by default).
