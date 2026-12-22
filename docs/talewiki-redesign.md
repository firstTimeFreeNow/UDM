# TaleWiki redesign

GitHub Pages serves only the frontend. Knowledge data, search, RAG
candidate selection and the Gemini API key live server-side: the existing
Go BFF on Cloud Run reads Neon PostgreSQL, and knowledge snapshots are
ingested by a manually dispatched GitHub Actions job. Browsing and search
are public; asking the LLM requires Google login (Firebase Authentication).

```text
GitHub Pages (Next.js static)
  ├─ public: search / knowledge views
  └─ Google login: LLM questions (SSE)
          │ HTTPS (+ Firebase ID token for ask/usage/feedback)
          ▼
Cloud Run BFF (Go)
  ├─ auth, rate limits, daily usage caps
  ├─ search, relation expansion, RAG context, Gemini calls
  └─ Neon PostgreSQL (pooled reader connection)
       ├─ talewiki_active  knowledge dataset (swapped per ingest)
       ├─ talewiki_staging next dataset while ingesting
       └─ app              users / usage / feedback / config (persistent)

GitHub Actions (workflow_dispatch: talewiki-ingest)
  snapshot archive → verify manifest → validate → Gemini embeddings
  → load staging → validate counts/capacity → rename staging to active
```

## API

Defined in `packages/contracts/openapi.json` (types/routes in
`packages/contracts/src/talewiki.ts`):

| Endpoint | Auth | Notes |
|---|---|---|
| `GET /v1/talewiki/search?q=&type=&limit=` | public | keyword/relation search; no embedding API call |
| `GET /v1/talewiki/views/{type}/{slug}` | public | structured document JSON, never HTML |
| `POST /v1/talewiki/ask` | Firebase bearer | `text/event-stream` SSE (`status`/`sources`/`answer_delta`/`missing_inputs`/`done`/`error`) |
| `GET /v1/talewiki/me/usage` | Firebase bearer | role, today's count/limit/remaining (Asia/Tokyo) |
| `POST /v1/talewiki/feedback` | Firebase bearer | rating/category; question/answer only when explicitly attached |

JSON responses use the existing `{version, requestId, ok, data}` envelope.
Error codes include `RATE_LIMITED`, `DAILY_LIMIT_EXCEEDED`,
`GLOBAL_LIMIT_EXCEEDED` and `QUESTION_DISABLED` in addition to the existing
set. Question history is not stored server-side; general users are capped
at 100 asks/day (trusted 100), admins are unlimited (daily limit 0, exempt
from the global cap as well), and there is a global daily cap and a kill
switch in `app.app_config`.

## Database

Migrations in `tools/talewiki/migrations/`:

- `0001_extensions_and_app.sql` — `pg_trgm` + `vector` extensions and the
  persistent `app` schema (`users`, `usage_daily`, `usage_global_daily`,
  `ask_feedback`, `app_config`). Applied idempotently by every ingest.
- `0002_knowledge_schema.sql` — `talewiki_admin.create_knowledge_schema()`
  builds the knowledge schema (`dataset_meta`, `sources`, `entities`,
  `entity_aliases`, `search_vocabulary`, `entity_categories`,
  `entity_variants`, `relations`,
  `facts`, `chunks`, `entity_embeddings` `vector(768)` with an HNSW cosine
  index, `view_projections`, trigram GIN indexes, current-only partial
  indexes) in `talewiki_staging` or `talewiki_active`.

No roles or passwords are created by the migrations. If a
`talewiki_reader` role exists (created out of band for the BFF), it is
granted `SELECT` on knowledge schemas and read/write on `app` only.

## Snapshot and ingest

Format: `tools/talewiki/snapshot-format.md`. Tooling:
`tools/talewiki/README.md`. In short:

```sh
# 1. generate a snapshot from the packed data (outside Git) and upload the
#    archive to the snapshot bucket
python3 tools/talewiki/convert_packed.py \
  --out /tmp/talewiki-snapshot --archive /tmp/talewiki-snapshot.tar.gz
# 2. run the "Ingest TaleWiki snapshot" workflow with the archive URL and
#    dataset_version; it verifies hashes, validates, embeds entity
#    summaries (768 dims), loads staging, checks counts/capacity, and only
#    then renames staging to active. Failure leaves the active dataset as-is.
```

Retrieval quality is tracked with `tools/talewiki/eval/questions.json`
(expected stable keys per question category, top-8 target).

## Setup checklist (names only — no secret values in Git)

Already existing:

- `NEON_DATABASE_URL_DIRECT` — GitHub Actions secret, direct (non-pooled)
  Neon connection string used by ingest.

Still needed before the first real ingest / BFF launch:

- `GEMINI_API_KEY` — GitHub Actions secret for embedding generation during
  ingest (free-tier project, billing not enabled).
- BFF runtime secrets in Secret Manager: pooled Neon reader connection
  string (for the `talewiki_reader` role) and the Gemini API key used for
  ask/embedding at request time.
- `talewiki_reader` database role (created out of band; migrations only
  grant to it if it exists).
- Snapshot bucket in object storage for snapshot archives (and a way for
  Actions to fetch them: signed https URL, or GCS with Workload Identity
  Federation — see the comment in `.github/workflows/talewiki-ingest.yml`).
- Optional GitHub variable `GEMINI_EMBEDDING_MODEL` to override the
  embedding model.
- Firebase Authentication: Google provider enabled and the GitHub Pages
  domain in authorized domains.
- Google Cloud budget alert (alerts do not stop billing; the real guards
  are Cloud Run max instances and the app-side daily caps).

## Rollback

- Knowledge data: re-run the ingest workflow with the previous snapshot
  archive and its dataset version. The swap is atomic, and `app` data
  (users/usage/feedback) is unaffected. Keep at least the previous
  snapshot archive in the bucket.
- Ask feature: set `ask_enabled` to `false` in `app.app_config` (kill
  switch) without a deploy.
- Code: revert the BFF/web change; the previous Git-bundled data path
  remains until it is explicitly removed in the final migration step.

## Not yet verified

- No ingest has run against the real Neon database yet: extension
  availability (`vector`, `pg_trgm`), HNSW index build time, schema size
  and swap behaviour on Neon Free are unverified.
- The Gemini embedding model default (`gemini-embedding-001`, 768 output
  dimensions via `batchEmbedContents`) and free-tier quota have not been
  confirmed with a real key; the model is env-configurable.
- Converter output from the current packed data contains no structured
  facts/variants and only generic `related` relations; semantic relations
  (drops/crafts/evolves_to/…) and facts need the knowledge-schema
  extraction pipeline to emit them into the same snapshot format.
- Search/ask latency between Cloud Run (us-central1) and Neon, and whether
  chunk-level embeddings are needed, await measurement with the eval set.
- `gs://` snapshot fetch in Actions needs the Workload Identity Federation
  setup described in the workflow file; https archive URLs work as-is.
