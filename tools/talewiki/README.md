# TaleWiki tools

Snapshot conversion, validation and Neon ingest for the TaleWiki redesign
(see `docs/talewiki-redesign.md`). Python 3 standard library only.

| Path | Purpose |
|---|---|
| `snapshot-format.md` | Snapshot (manifest + JSONL) format definition |
| `talewiki_snapshot.py` | Shared format code: normalize/slugify, write/load, validate |
| `regenerate_packed.py` | Knowledge views → packed data, with view verification and snapshot validation |
| `convert_packed.py` | Packed Git-bundled knowledge data → snapshot directory/archive |
| `validate_snapshot.py` | Validate a snapshot directory, print a JSON report |
| `ingest.py` | Fetch → validate → embed → load staging → validate → swap active |
| `migrations/` | `0001` extensions + persistent `app` schema; `0002` knowledge-schema template function |
| `fixtures/mini-snapshot/` | Small valid snapshot used by tests |
| `eval/questions.json` | Retrieval evaluation questions with expected stable keys |

## Regenerate the packed data

The knowledge-view sources live outside this repository (generated from the
Tale Wiki crawl). One command runs view regeneration, view verification
(broken internal links / empty sections fail the run), packing into
`apps/web/public/talewiki-data/`, and snapshot conversion + validation:

```sh
python3 tools/talewiki/regenerate_packed.py \
  --knowledge-dir ~/workspace/talewiki/knowledge
# --skip-build     views already regenerated
# --skip-snapshot  packed files only, no snapshot check
```

It prints a JSON summary (view counts, vocabulary count, snapshot
entity/alias/relation/chunk counts, validation result). A stale bundle
beyond the generated count is overwritten with an empty-pages bundle so
conversion cannot resurrect old bodies. Commit the regenerated packed
files; merge and snapshot release are separate steps.

## Convert the current packed data

Run from the repository root; write the snapshot outside Git:

```sh
python3 tools/talewiki/convert_packed.py \
  --out /tmp/talewiki-snapshot --archive /tmp/talewiki-snapshot.tar.gz
# optional: --vocabulary <search-vocabulary.json> embeds search vocabulary
#           --dataset-version 2026-11-04.1 (default: <packed date>.1)
python3 tools/talewiki/validate_snapshot.py /tmp/talewiki-snapshot
```

The converter emits entities/views/chunks/relations/aliases/categories/
sources from the knowledge views, plus vocabulary (empty unless
`--vocabulary` is given). Facts and variants are emitted empty
because the packed HTML has no structured fact/variant data yet; relations
are generic `related` links extracted from internal view links.

## Ingest

Normally run by the `talewiki-ingest` GitHub Actions workflow
(`workflow_dispatch`). Locally:

```sh
# fetch + validate only, no DB/API calls
python3 tools/talewiki/ingest.py --snapshot-url /tmp/talewiki-snapshot.tar.gz --dry-run

# real ingest (secrets via environment only, never printed)
NEON_DATABASE_URL_DIRECT=... GEMINI_API_KEY=... \
  python3 tools/talewiki/ingest.py \
    --snapshot-url https://example.invalid/talewiki-snapshot.tar.gz \
    --dataset-version 2026-11-04.1
```

`--snapshot-url` accepts an `https://` archive URL, a `gs://` archive URL
(downloaded with `gcloud storage cp` when gcloud is installed), or a local
snapshot directory/archive. Without `GEMINI_API_KEY` the ingest fails
closed unless `--allow-missing-embeddings` is passed (fixtures only).
Embedding model: `GEMINI_EMBEDDING_MODEL` env or `--embedding-model`
(default `gemini-embedding-001`, 768 dimensions).

Failure at any point before the final schema rename leaves
`talewiki_active` unchanged; the failed `talewiki_staging` is left in place
for inspection and dropped by the next run.

## Tests

```sh
python3 -m unittest discover -s tests/talewiki
```
