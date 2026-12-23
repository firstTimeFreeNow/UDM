#!/usr/bin/env python3
"""Ingest a TaleWiki snapshot into Neon PostgreSQL.

Flow: fetch snapshot (https archive, gs:// archive via gcloud, or a local
directory/archive) -> verify manifest hashes and validate -> generate
entity-summary embeddings with Gemini -> load talewiki_staging via psql
COPY -> validate counts/capacity in the database -> atomically rename
staging to talewiki_active. Any failure before the swap leaves the current
talewiki_active untouched.

Environment (never printed):
  NEON_DATABASE_URL_DIRECT  direct (non-pooled) PostgreSQL connection string
  GEMINI_API_KEY            required unless --allow-missing-embeddings
  GEMINI_EMBEDDING_MODEL    optional, default gemini-embedding-001
  GEMINI_EMBEDDING_BATCH_SIZE
                            optional, texts per request (default 50)
  GEMINI_EMBEDDING_BATCH_INTERVAL_SECONDS
                            optional, pause between batches (default 1)
  PSQL_BIN                  optional psql executable override (tests)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from talewiki_snapshot import (  # noqa: E402
    EMBEDDING_DIMENSIONS, content_hash, load_snapshot, validate_snapshot,
    snapshot_fingerprint,
)

HERE = Path(__file__).resolve().parent
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
# Each text in a batchEmbedContents call counts as one request against
# the Gemini quota (free tier: 100 RPM / 30,000 TPM / 1,000 RPD for
# gemini-embedding-001). 50 texts per batch with a short pause keeps a
# paid-tier ingest fast, and 429 responses are retried with a long
# backoff so a free-tier key degrades to waiting instead of failing.
DEFAULT_EMBEDDING_BATCH_SIZE = 50
DEFAULT_EMBEDDING_BATCH_INTERVAL_SECONDS = 1.0
EMBEDDING_MAX_ATTEMPTS = 6
EMBEDDING_RETRY_BASE_SECONDS = 60.0
EMBEDDING_RETRY_MAX_SECONDS = 300.0
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class IngestError(RuntimeError):
    pass


def redact(text: str, *extra_values: str) -> str:
    for name in ("NEON_DATABASE_URL_DIRECT", "GEMINI_API_KEY"):
        value = os.environ.get(name)
        if value:
            text = text.replace(value, f"<{name}>")
    for value in extra_values:
        if value:
            text = text.replace(value, "<GEMINI_API_KEY>")
    return text


# --- snapshot fetching --------------------------------------------------------

def _extract_archive(archive: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                target = (destination / member.filename).resolve()
                if not str(target).startswith(str(destination.resolve())):
                    raise IngestError(f"unsafe path in archive: {member.filename}")
            bundle.extractall(destination)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(destination, filter="data")
    if (destination / "manifest.json").exists():
        return destination
    children = [p for p in destination.iterdir() if p.is_dir()]
    if len(children) == 1 and (children[0] / "manifest.json").exists():
        return children[0]
    raise IngestError("archive does not contain manifest.json at its root")


def fetch_snapshot(snapshot_url: str, workdir: Path) -> Path:
    """Return a local snapshot directory for a URL or local path."""
    local = Path(snapshot_url)
    if local.is_dir():
        return local
    if local.is_file():
        return _extract_archive(local, workdir / "snapshot")
    archive = workdir / "snapshot.archive"
    if snapshot_url.startswith("https://"):
        request = urllib.request.Request(
            snapshot_url, headers={"User-Agent": "talewiki-ingest"})
        try:
            with urllib.request.urlopen(request, timeout=300) as response, \
                    open(archive, "wb") as out:
                shutil.copyfileobj(response, out)
        except (urllib.error.URLError, OSError) as exc:
            raise IngestError(f"snapshot download failed: {exc}") from exc
    elif snapshot_url.startswith("gs://"):
        gcloud = shutil.which("gcloud")
        if not gcloud:
            raise IngestError(
                "gs:// snapshots need the gcloud CLI, which is not installed; "
                "use an https:// URL or install gcloud")
        result = subprocess.run(
            [gcloud, "storage", "cp", snapshot_url, str(archive)],
            capture_output=True, text=True)
        if result.returncode != 0:
            raise IngestError("gcloud storage cp failed: "
                              + redact(result.stderr.strip()[-500:]))
    else:
        raise IngestError(
            "snapshot must be an https:// archive URL, a gs:// archive URL, "
            "or a local snapshot directory/archive path")
    return _extract_archive(archive, workdir / "snapshot")


# --- embeddings ---------------------------------------------------------------


def resolve_embedding_model(value: str | None) -> str:
    """Fall back to the default when the model setting is empty.

    GitHub Actions expands an unset variable to an empty string, so an
    empty environment value must not become a model-less request URL.
    """
    return (value or "").strip() or DEFAULT_EMBEDDING_MODEL


def _gemini_http_error(exc: urllib.error.HTTPError,
                       api_key: str) -> tuple[str, float | None]:
    """Return (error detail, retry hint) without leaking the API key."""
    try:
        raw = exc.read(8192).decode("utf-8", errors="replace").strip()
    except OSError:
        raw = ""
    detail = raw
    try:
        parsed = json.loads(raw)
        error = parsed.get("error") if isinstance(parsed, dict) else None
        if isinstance(error, dict):
            parts = [str(error.get("status") or "").strip(),
                     str(error.get("message") or "").strip()]
            detail = ": ".join(part for part in parts if part) or raw
    except ValueError:
        pass
    detail = redact(detail, api_key)[:1000]
    message = f"HTTP {exc.code} {exc.reason}" + (
        f": {detail}" if detail else "")
    return message, _retry_after_seconds(exc, raw)


def _embedding_batch_size() -> int:
    raw = (os.environ.get("GEMINI_EMBEDDING_BATCH_SIZE") or "").strip()
    if not raw:
        return DEFAULT_EMBEDDING_BATCH_SIZE
    try:
        return max(1, min(100, int(raw)))
    except ValueError:
        return DEFAULT_EMBEDDING_BATCH_SIZE


def _embedding_batch_interval() -> float:
    raw = (os.environ.get(
        "GEMINI_EMBEDDING_BATCH_INTERVAL_SECONDS") or "").strip()
    if not raw:
        return DEFAULT_EMBEDDING_BATCH_INTERVAL_SECONDS
    try:
        return max(0.0, min(300.0, float(raw)))
    except ValueError:
        return DEFAULT_EMBEDDING_BATCH_INTERVAL_SECONDS


def _retry_after_seconds(exc: urllib.error.HTTPError,
                         body: str) -> float | None:
    """Honor Retry-After / retryDelay hints from a 429 response."""
    header = exc.headers.get("Retry-After") if exc.headers else None
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    try:
        parsed = json.loads(body)
        details = parsed.get("error", {}).get("details", [])
        for detail in details if isinstance(details, list) else []:
            delay = str(detail.get("retryDelay") or "")
            if delay.endswith("s"):
                return max(0.0, float(delay[:-1]))
    except (ValueError, AttributeError):
        pass
    return None


def _embed_retry_delay(attempt: int, hinted: float | None) -> float:
    backoff = min(EMBEDDING_RETRY_MAX_SECONDS,
                  EMBEDDING_RETRY_BASE_SECONDS * (2 ** attempt))
    return max(backoff, hinted or 0.0)


def _embed_batch(texts, api_key, model):
    payload = {"requests": [{
        "model": f"models/{model}",
        "content": {"parts": [{"text": text}]},
        # Both spellings: the API has ignored embedContentConfig alone
        # and returned the model's full 3072 dimensions.
        "taskType": "RETRIEVAL_DOCUMENT",
        "outputDimensionality": EMBEDDING_DIMENSIONS,
        "embedContentConfig": {
            "taskType": "RETRIEVAL_DOCUMENT",
            "outputDimensionality": EMBEDDING_DIMENSIONS,
        },
    } for text in texts]}
    request = urllib.request.Request(
        f"{GEMINI_API_BASE}/models/{model}:batchEmbedContents",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "x-goog-api-key": api_key},
        method="POST")
    last_error = None
    for attempt in range(EMBEDDING_MAX_ATTEMPTS):
        hinted = None
        rate_limited = False
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.loads(response.read().decode("utf-8"))
            return [item["values"] for item in body["embeddings"]]
        except urllib.error.HTTPError as exc:
            last_error, hinted = _gemini_http_error(exc, api_key)
            if exc.code not in (429, 500, 502, 503) or \
                    attempt == EMBEDDING_MAX_ATTEMPTS - 1:
                break
            rate_limited = exc.code == 429
            if not rate_limited:
                hinted = None
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            last_error = exc
            if attempt == EMBEDDING_MAX_ATTEMPTS - 1:
                break
        if rate_limited:
            time.sleep(_embed_retry_delay(attempt, hinted))
        else:
            time.sleep(min(60.0, 5.0 * (2 ** attempt)))
    raise IngestError(
        f"Gemini embedding request failed: {redact(str(last_error), api_key)}")


def fetch_embeddings(entities, api_key, model):
    """Return {stable_key: [768 floats]} for public entities."""
    public = [e for e in entities if e["visibility"] == "public"]
    embeddings = {}
    batch_size = _embedding_batch_size()
    interval = _embedding_batch_interval()
    for start in range(0, len(public), batch_size):
        if start and interval:
            time.sleep(interval)
        batch = public[start:start + batch_size]
        texts = [f"{e['name']}\n{e['summary']}" for e in batch]
        vectors = _embed_batch(texts, api_key, model)
        if len(vectors) != len(batch):
            raise IngestError("Gemini returned an unexpected embedding count")
        for entity, vector in zip(batch, vectors):
            if len(vector) < EMBEDDING_DIMENSIONS:
                raise IngestError(
                    f"embedding for {entity['stable_key']} has "
                    f"{len(vector)} dimensions, expected at least "
                    f"{EMBEDDING_DIMENSIONS}")
            # Matryoshka truncation: the API may ignore the requested
            # output dimensionality and return the full vector. The
            # leading dimensions are the trained prefix; renormalize.
            vector = vector[:EMBEDDING_DIMENSIONS]
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            embeddings[entity["stable_key"]] = [v / norm for v in vector]
    return embeddings


# --- COPY payload -------------------------------------------------------------

def _copy_escape(value) -> str:
    if value is None:
        return r"\N"
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    return (text.replace("\\", "\\\\").replace("\t", "\\t")
            .replace("\n", "\\n").replace("\r", "\\r"))


def _copy_text(rows) -> str:
    return "".join("\t".join(_copy_escape(value) for value in row) + "\n"
                   for row in rows)


def _json_value(value) -> str:
    """Serialize every JSON type before COPY text escaping, including scalars."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def build_copy_payloads(records, embeddings, embedding_model):
    """Map snapshot records to {table: (columns, COPY text)} with numeric ids."""
    sources = records["sources.jsonl"]
    entities = records["entities.jsonl"]
    source_id = {row["source_key"]: i + 1 for i, row in enumerate(sources)}
    entity_id = {row["stable_key"]: i + 1 for i, row in enumerate(entities)}
    variant_id = {}
    variant_rows = []
    for i, row in enumerate(records["variants.jsonl"]):
        variant_id[(row["entity_key"], row["variant_key"])] = i + 1
        variant_rows.append([i + 1, entity_id[row["entity_key"]],
                             row["variant_key"], row["name"], row["reach"],
                             row["freshness"], _json_value(row.get("attributes") or {})])

    def variant_ref(row):
        if row.get("variant_key") is None:
            return None
        return variant_id[(row["entity_key"], row["variant_key"])]

    summary_by_key = {row["stable_key"]: row.get("summary") or ""
                      for row in entities}
    payloads = {
        "sources": (
            "id, source_key, source_type, title, url, retrieved_at, "
            "published_at, content_hash, snapshot_uri, metadata",
            [[source_id[r["source_key"]], r["source_key"], r["source_type"],
              r["title"], r.get("url"), r.get("retrieved_at"),
              r.get("published_at"), r.get("content_hash"),
              r.get("snapshot_uri"), _json_value(r.get("metadata") or {})] for r in sources]),
        "entities": (
            "id, stable_key, type, name, normalized_name, slug, summary, "
            "description, freshness, reach, visibility, attributes, "
            "primary_source_id, content_hash, updated_at",
            [[entity_id[r["stable_key"]], r["stable_key"], r["type"], r["name"],
              r["normalized_name"], r["slug"], r.get("summary") or "",
              r.get("description") or "", r["freshness"], r["reach"],
              r["visibility"], _json_value(r.get("attributes") or {}),
              source_id.get(r.get("primary_source_key")),
              r["content_hash"], r.get("updated_at")] for r in entities]),
        "entity_aliases": (
            "entity_id, alias, normalized_alias, alias_type",
            [[entity_id[r["entity_key"]], r["alias"], r["normalized_alias"],
              r["alias_type"]] for r in records["aliases.jsonl"]]),
        "calc_definitions": (
            "definition_key, document, content_hash",
            [[r["definition_key"], _json_value(r["document"]), r["content_hash"]]
             for r in records.get("calc_definitions.jsonl") or []]),
        "search_vocabulary": (
            "term, normalized_term, expansion, confidence, source_keys",
            [[r["term"], r["normalized_term"], r["expansion"],
              r["confidence"], _json_value(r["source_keys"])]
             for r in records.get("vocabulary.jsonl") or []]),
        "entity_categories": (
            "entity_id, category_path, sort_order",
            [[entity_id[r["entity_key"]], r["category_path"],
              r.get("sort_order") or 0] for r in records["categories.jsonl"]]),
        "entity_variants": (
            "id, entity_id, variant_key, name, reach, freshness, attributes",
            variant_rows),
        "relations": (
            "id, from_entity_id, to_entity_id, kind, quantity, quantity_text, "
            "conditions, freshness, valid_from, valid_until, source_id, "
            "natural_key_hash, content_hash",
            [[i + 1, entity_id[r["from_key"]], entity_id[r["to_key"]],
              r["kind"], r.get("quantity"), r.get("quantity_text"),
              _json_value(r.get("conditions") or {}), r["freshness"], r.get("valid_from"),
              r.get("valid_until"), source_id[r["source_key"]],
              r["natural_key_hash"], r["content_hash"]]
             for i, r in enumerate(records["relations.jsonl"])]),
        "facts": (
            "id, entity_id, variant_id, predicate, value, value_text, "
            "value_number, unit, freshness, valid_from, valid_until, "
            "observed_at, expires_at, source_id, natural_key_hash, content_hash",
            [[i + 1, entity_id[r["entity_key"]], variant_ref(r),
              r["predicate"], _json_value(r.get("value")), r.get("value_text") or "",
              r.get("value_number"), r.get("unit"), r["freshness"],
              r.get("valid_from"), r.get("valid_until"), r.get("observed_at"),
              r.get("expires_at"), source_id[r["source_key"]],
              r["natural_key_hash"], r["content_hash"]]
             for i, r in enumerate(records["facts.jsonl"])]),
        "chunks": (
            "id, entity_id, variant_id, section_path, kind, title, body, "
            "search_text, freshness, reach, source_id, content_hash, sort_order",
            [[i + 1, entity_id[r["entity_key"]], variant_ref(r),
              r.get("section_path") or "", r["kind"], r.get("title") or "",
              r["body"], r["search_text"], r["freshness"], r["reach"],
              source_id[r["source_key"]], r["content_hash"],
              r.get("sort_order") or 0]
             for i, r in enumerate(records["chunks.jsonl"])]),
        "view_projections": (
            "entity_id, schema_version, document, content_hash",
            [[entity_id[r["entity_key"]], r["schema_version"], _json_value(r["document"]),
              r["content_hash"]] for r in records["views.jsonl"]]),
        "entity_embeddings": (
            "entity_id, model, dimensions, embedding, content_hash",
            # content_hash covers the embedded summary text, so a changed
            # summary is detectable for re-embedding.
            [[entity_id[key], embedding_model, EMBEDDING_DIMENSIONS,
              "[" + ",".join(f"{v:.8g}" for v in vector) + "]",
              content_hash(summary_by_key[key])]
             for key, vector in sorted(embeddings.items())]),
    }
    return {table: (columns, _copy_text(rows))
            for table, (columns, rows) in payloads.items()}


# --- psql ---------------------------------------------------------------------

PSQL_QUERY_ENV = {
    "host": "PGHOST", "hostaddr": "PGHOSTADDR", "port": "PGPORT",
    "dbname": "PGDATABASE", "user": "PGUSER", "password": "PGPASSWORD",
    "sslmode": "PGSSLMODE", "channel_binding": "PGCHANNELBINDING",
    "connect_timeout": "PGCONNECT_TIMEOUT", "application_name": "PGAPPNAME",
    "options": "PGOPTIONS", "target_session_attrs": "PGTARGETSESSIONATTRS",
    "sslcert": "PGSSLCERT", "sslkey": "PGSSLKEY", "sslrootcert": "PGSSLROOTCERT",
    "sslcrl": "PGSSLCRL", "sslcrldir": "PGSSLCRLDIR",
}


def psql_environment(database_url: str) -> dict:
    """Expand a PostgreSQL URI into libpq's environment, never process args."""
    try:
        url = urlsplit(database_url)
        if url.scheme not in ("postgres", "postgresql") or url.fragment:
            raise ValueError("invalid PostgreSQL URI")
        if not url.hostname or not url.path[1:]:
            raise ValueError("host and database are required")
        params = {
            "PGHOST": unquote(url.hostname, errors="strict"),
            "PGPORT": str(url.port or 5432),
            "PGDATABASE": unquote(url.path[1:], errors="strict"),
        }
        if url.username is not None:
            params["PGUSER"] = unquote(url.username, errors="strict")
        if url.password is not None:
            params["PGPASSWORD"] = unquote(url.password, errors="strict")
        query = parse_qsl(url.query, keep_blank_values=True,
                          strict_parsing=True, errors="strict") if url.query else []
        for key, value in query:
            if key not in PSQL_QUERY_ENV:
                raise ValueError("unsupported connection parameter")
            params[PSQL_QUERY_ENV[key]] = value
        if not params["PGHOST"] or not params["PGDATABASE"]:
            raise ValueError("host and database are required")
        if any("\0" in value for value in params.values()):
            raise ValueError("invalid connection parameter")
    except (ValueError, UnicodeError):
        # Parsing errors may contain credentials; report no URL fragments.
        raise IngestError("NEON_DATABASE_URL_DIRECT must be a valid PostgreSQL "
                          "URI with a host, database, and supported parameters") from None
    return {**os.environ, **params}


def run_psql(sql: str, *, tuples_only=False) -> str:
    database_url = os.environ.get("NEON_DATABASE_URL_DIRECT")
    if not database_url:
        raise IngestError("NEON_DATABASE_URL_DIRECT is not set")
    psql = os.environ.get("PSQL_BIN") or shutil.which("psql")
    if not psql:
        raise IngestError("psql is not installed")
    args = [psql, "-X", "-v", "ON_ERROR_STOP=1", "-q"]
    if tuples_only:
        args += ["-At"]
    # PGDATABASE is a database name, not an expandable connection URI.
    # Keep credentials out of argv and preserve TLS options in libpq's env.
    env = psql_environment(database_url)
    result = subprocess.run(args, input=sql, capture_output=True, text=True,
                            env=env)
    if result.returncode != 0:
        detail = redact(result.stderr.strip())
        if env.get("PGPASSWORD"):
            detail = detail.replace(env["PGPASSWORD"], "<PGPASSWORD>")
        raise IngestError("psql failed: " + detail[-1000:])
    return result.stdout


def sql_literal(value) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def load_staging(records, manifest, snapshot_uri, embeddings, embedding_model,
                 migrations_dir: Path, workdir: Path):
    for name in ("0001_extensions_and_app.sql", "0002_knowledge_schema.sql", "0003_calculation_definitions.sql", "0004_calculation_sessions.sql"):
        run_psql((migrations_dir / name).read_text(encoding="utf-8"))
    run_psql(
        "DROP SCHEMA IF EXISTS talewiki_staging CASCADE;\n"
        "SELECT talewiki_admin.create_knowledge_schema('talewiki_staging');\n"
        "SELECT talewiki_admin.create_calculation_schema('talewiki_staging');\n")

    payloads = build_copy_payloads(records, embeddings, embedding_model)
    script = ["BEGIN;"]
    for table, (columns, text) in payloads.items():
        path = workdir / f"copy-{table}.tsv"
        path.write_text(text, encoding="utf-8")
        script.append(
            f"\\copy talewiki_staging.{table} ({columns}) "
            f"FROM '{path}' WITH (FORMAT text)")
    counts = manifest["counts"]
    manifest_hash = hashlib.sha256(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        .encode("utf-8")).hexdigest()
    script.append(
        "INSERT INTO talewiki_staging.dataset_meta (id, version, "
        "source_snapshot_uri, manifest_hash, generated_at, entity_count, "
        "relation_count, fact_count, chunk_count, embedding_model, "
        "embedding_dimensions) VALUES (1, "
        + ", ".join([
            sql_literal(manifest["dataset_version"]),
            sql_literal(snapshot_uri),
            sql_literal(manifest_hash),
            sql_literal(manifest.get("generated_at")) + "::timestamptz"
            if manifest.get("generated_at") else "NULL",
            str(counts["entities"]), str(counts["relations"]),
            str(counts["facts"]), str(counts["chunks"]),
            sql_literal(embedding_model),
            str(EMBEDDING_DIMENSIONS) if embedding_model else "NULL",
        ]) + ");")
    for table in ("sources", "entities", "entity_variants", "relations",
                  "facts", "chunks"):
        script.append(
            f"SELECT setval(pg_get_serial_sequence("
            f"'talewiki_staging.{table}', 'id'), "
            f"COALESCE((SELECT MAX(id) FROM talewiki_staging.{table}), 1));")
    script.append("COMMIT;")
    script.append("ANALYZE talewiki_staging.entities;")
    script.append("ANALYZE talewiki_staging.chunks;")
    script.append("ANALYZE talewiki_staging.relations;")
    run_psql("\n".join(script) + "\n")


def validate_staging(manifest, expected_embeddings, max_schema_mb):
    query = """
    SELECT json_build_object(
      'entities', (SELECT count(*) FROM talewiki_staging.entities),
      'relations', (SELECT count(*) FROM talewiki_staging.relations),
      'facts', (SELECT count(*) FROM talewiki_staging.facts),
      'chunks', (SELECT count(*) FROM talewiki_staging.chunks),
      'views', (SELECT count(*) FROM talewiki_staging.view_projections),
      'vocabulary', (SELECT count(*) FROM talewiki_staging.search_vocabulary),
      'calc_definitions', (SELECT count(*) FROM talewiki_staging.calc_definitions),
      'calculations', (SELECT json_build_object('version', document->>'version',
                       'sha256', document->>'sha256') FROM talewiki_staging.calc_definitions),
      'embeddings', (SELECT count(*) FROM talewiki_staging.entity_embeddings),
      'public_old', (SELECT count(*) FROM talewiki_staging.entities
                     WHERE visibility = 'public'
                       AND freshness IN ('old', 'archive')),
      'schema_bytes', (SELECT COALESCE(sum(pg_total_relation_size(c.oid)), 0)
                       FROM pg_class c
                       JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = 'talewiki_staging'
                         AND c.relkind IN ('r', 'i', 'm'))
    );
    """
    output = run_psql(query, tuples_only=True).strip()
    try:
        stats = json.loads(output.splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise IngestError(f"unexpected staging validation output: {output[:200]}") from exc
    counts = manifest["counts"]
    # vocabulary is absent from pre-vocabulary manifests; treat as 0.
    expected = {**counts, "vocabulary": counts.get("vocabulary", 0)}
    for key in ("entities", "relations", "facts", "chunks", "views",
                "vocabulary"):
        if stats.get(key) != expected[key]:
            raise IngestError(
                f"staging {key} count {stats.get(key)} != manifest {expected[key]}")
    if stats.get("calc_definitions", 0) != counts.get("calc_definitions", 0) \
            or stats.get("calculations") != manifest.get("calculations"):
        raise IngestError("staging calculation count/version/hash does not match manifest")
    if stats.get("embeddings") != expected_embeddings:
        raise IngestError(
            f"staging embedding count {stats.get('embeddings')} "
            f"!= expected {expected_embeddings}")
    if stats.get("public_old"):
        raise IngestError("staging contains public old/archive entities")
    schema_mb = (stats.get("schema_bytes") or 0) / (1024 * 1024)
    if schema_mb > max_schema_mb:
        raise IngestError(
            f"staging schema is {schema_mb:.0f}MB, over the {max_schema_mb}MB "
            "limit; active dataset left unchanged")
    stats["schema_mb"] = round(schema_mb, 1)
    stats["schema_size_warning"] = schema_mb > 350
    return stats


def swap_active():
    run_psql("""
    BEGIN;
    SET LOCAL lock_timeout = '30s';
    DROP SCHEMA IF EXISTS talewiki_old CASCADE;
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'talewiki_active') THEN
            ALTER SCHEMA talewiki_active RENAME TO talewiki_old;
        END IF;
    END
    $$;
    ALTER SCHEMA talewiki_staging RENAME TO talewiki_active;
    SELECT talewiki_admin.grant_reader('talewiki_active');
    COMMIT;
    DROP SCHEMA IF EXISTS talewiki_old CASCADE;
    """)


# --- main ---------------------------------------------------------------------

def active_snapshot_metadata():
    """Read metadata only. Missing active schema is a first import, not a skip."""
    if not run_psql("SELECT to_regclass('talewiki_active.dataset_meta');",
                    tuples_only=True).strip():
        return None
    output = run_psql("""
        SELECT json_build_object('version', version,
            'source_snapshot_uri', source_snapshot_uri,
            'embedding_model', embedding_model,
            'embedding_dimensions', embedding_dimensions,
            'embeddings', (SELECT count(*) FROM talewiki_active.entity_embeddings))
        FROM talewiki_active.dataset_meta WHERE id = 1;
    """, tuples_only=True).strip()
    return json.loads(output) if output else None


def unchanged_active(manifest, public_count, embedding_model, workdir):
    active = active_snapshot_metadata()
    if not active or active.get("embedding_model") != embedding_model or \
            active.get("embedding_dimensions") != EMBEDDING_DIMENSIONS or \
            active.get("embeddings") != public_count:
        return None
    uri = active.get("source_snapshot_uri") or ""
    # Never fetch arbitrary URLs from DB metadata. Old HTTPS/manual sources
    # are re-imported once; the automatic pipeline uses this private bucket.
    if not uri.startswith("gs://udm-talewiki-snapshots/snapshots/"):
        return None
    previous = fetch_snapshot(uri, workdir)
    report = validate_snapshot(previous)
    if not report["ok"]:
        raise IngestError("active snapshot archive failed validation; refusing to skip")
    previous_manifest, _ = load_snapshot(previous)
    if previous_manifest.get("dataset_version") != active.get("version"):
        raise IngestError("active metadata and archive version differ; refusing to skip")
    if snapshot_fingerprint(previous_manifest) != snapshot_fingerprint(manifest):
        return None
    return active


def ingest(snapshot_url, dataset_version=None, allow_missing_embeddings=False,
           dry_run=False, embedding_model=None, max_schema_mb=900,
           migrations_dir=HERE / "migrations", workdir=None,
           skip_unchanged=False) -> dict:
    embedding_model = resolve_embedding_model(
        embedding_model or os.environ.get("GEMINI_EMBEDDING_MODEL"))
    with tempfile.TemporaryDirectory(prefix="talewiki-ingest-") as tmp:
        work = Path(workdir) if workdir else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        snapshot_dir = fetch_snapshot(snapshot_url, work)
        report = validate_snapshot(snapshot_dir)
        if not report["ok"]:
            raise IngestError("snapshot validation failed: "
                              + "; ".join(report["errors"][:10]))
        manifest, records = load_snapshot(snapshot_dir)
        if dataset_version and dataset_version != manifest["dataset_version"]:
            raise IngestError(
                f"dataset_version {dataset_version!r} does not match the "
                f"snapshot manifest {manifest['dataset_version']!r}")
        public_count = sum(1 for e in records["entities.jsonl"]
                           if e["visibility"] == "public")
        api_key = os.environ.get("GEMINI_API_KEY")
        if dry_run:
            return {
                "dry_run": True,
                "dataset_version": manifest["dataset_version"],
                "counts": manifest["counts"],
                "public_entities": public_count,
                "embeddings": "would generate" if api_key else
                              ("skipped (allowed)" if allow_missing_embeddings
                               else "missing GEMINI_API_KEY"),
                "embedding_model": embedding_model if api_key else None,
                "warnings": report["warnings"],
            }
        if skip_unchanged:
            with tempfile.TemporaryDirectory(prefix="talewiki-active-") as active_tmp:
                active = unchanged_active(manifest, public_count, embedding_model,
                                          Path(active_tmp))
            if active:
                return {
                    "dry_run": False, "skipped": True,
                    "dataset_version": manifest["dataset_version"],
                    "active_dataset_version": active["version"],
                    "active_snapshot_url": active["source_snapshot_uri"],
                    "content_hash": snapshot_fingerprint(manifest),
                    "embedding_model": embedding_model,
                    "counts": manifest["counts"], "embeddings_generated": 0,
                }
        if api_key:
            embeddings = fetch_embeddings(
                records["entities.jsonl"], api_key, embedding_model)
            used_model = embedding_model
        elif allow_missing_embeddings:
            embeddings, used_model = {}, None
        else:
            raise IngestError(
                "GEMINI_API_KEY is not set; refusing to publish a dataset "
                "without embeddings (pass --allow-missing-embeddings only "
                "for fixtures)")
        load_staging(records, manifest, snapshot_url, embeddings, used_model,
                     Path(migrations_dir), work)
        stats = validate_staging(manifest, len(embeddings), max_schema_mb)
        swap_active()
        return {
            "dry_run": False, "skipped": False,
            "active_dataset_version": manifest["dataset_version"],
            # Manual HTTPS inputs may be signed URLs; never echo credentials.
            "active_snapshot_url": snapshot_url if snapshot_url.startswith("gs://") else None,
            "content_hash": snapshot_fingerprint(manifest),
            "dataset_version": manifest["dataset_version"],
            "counts": manifest["counts"],
            "embeddings": len(embeddings),
            "embedding_model": used_model,
            "staging": stats,
            "warnings": report["warnings"],
        }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-url", required=True,
                        help="https:// or gs:// archive URL, or local path")
    parser.add_argument("--dataset-version",
                        help="expected dataset version; must match the manifest")
    parser.add_argument("--allow-missing-embeddings", action="store_true",
                        help="publish without embeddings (fixtures only)")
    parser.add_argument("--dry-run", action="store_true",
                        help="fetch and validate only; no database or API calls")
    parser.add_argument("--embedding-model",
                        help="default: $GEMINI_EMBEDDING_MODEL or "
                             + DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--skip-unchanged", action="store_true",
                        help="skip embeddings and DB writes when active content/model match")
    parser.add_argument("--result-file", help="write the successful JSON result for workflow reuse")
    parser.add_argument("--max-schema-mb", type=int, default=900)
    args = parser.parse_args(argv)
    try:
        result = ingest(
            args.snapshot_url, args.dataset_version,
            args.allow_missing_embeddings, args.dry_run,
            args.embedding_model, args.max_schema_mb,
            skip_unchanged=args.skip_unchanged)
    except IngestError as exc:
        print(json.dumps({"ok": False, "error": redact(str(exc))},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    if args.result_file:
        Path(args.result_file).write_text(json.dumps({"ok": True, **result}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
