import base64
import io
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools" / "talewiki"
FIXTURE = TOOLS / "fixtures" / "mini-snapshot"
sys.path.insert(0, str(TOOLS))

import convert_packed  # noqa: E402
import ingest as ingest_module  # noqa: E402
from talewiki_snapshot import load_snapshot, validate_snapshot, write_snapshot  # noqa: E402


def copy_fixture(destination):
    shutil.copytree(FIXTURE, destination)
    return Path(destination)


def rewrite(directory, name, rows):
    manifest, records = load_snapshot(directory)
    records[name] = rows
    write_snapshot(directory, records, {
        "dataset_version": manifest["dataset_version"],
        "generated_at": manifest.get("generated_at"),
        "source": manifest.get("source"),
    })


class ValidatorTest(unittest.TestCase):
    def test_fixture_is_valid(self):
        report = validate_snapshot(FIXTURE)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["counts"]["entities"], 6)
        self.assertEqual(report["counts"]["views"], 3)
        self.assertEqual(report["counts"]["vocabulary"], 2)

    def test_snapshot_without_vocabulary_is_still_valid(self):
        # Snapshots generated before vocabulary.jsonl existed have
        # neither the file nor a manifest entry; they must keep loading
        # (as empty vocabulary) instead of failing ingest validation.
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = copy_fixture(Path(tmp) / "snapshot")
            (snapshot / "vocabulary.jsonl").unlink()
            manifest = json.loads(
                (snapshot / "manifest.json").read_text(encoding="utf-8"))
            del manifest["files"]["vocabulary.jsonl"]
            del manifest["counts"]["vocabulary"]
            (snapshot / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            report = validate_snapshot(snapshot)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(report["counts"]["vocabulary"], 0)

    def test_vocabulary_without_known_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = copy_fixture(Path(tmp) / "snapshot")
            _, records = load_snapshot(snapshot)
            records["vocabulary.jsonl"][0]["source_keys"] = ["generated:nope"]
            rewrite(snapshot, "vocabulary.jsonl",
                    records["vocabulary.jsonl"])
            report = validate_snapshot(snapshot)
            self.assertFalse(report["ok"])
            self.assertTrue(any("vocabulary" in e
                                for e in report["errors"]))

    def test_tampered_file_fails_hash_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = copy_fixture(Path(tmp) / "snapshot")
            with open(snapshot / "entities.jsonl", "a", encoding="utf-8") as fh:
                fh.write("\n")
            report = validate_snapshot(snapshot)
            self.assertFalse(report["ok"])
            self.assertTrue(any("sha256" in e or "byte size" in e
                                for e in report["errors"]))

    def test_public_old_entity_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = copy_fixture(Path(tmp) / "snapshot")
            _, records = load_snapshot(snapshot)
            for entity in records["entities.jsonl"]:
                if entity["stable_key"] == "item:旧アイテム":
                    entity["visibility"] = "public"
            rewrite(snapshot, "entities.jsonl", records["entities.jsonl"])
            report = validate_snapshot(snapshot)
            self.assertFalse(report["ok"])
            self.assertTrue(any("must not be public" in e
                                for e in report["errors"]))

    def test_unresolved_view_reference_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = copy_fixture(Path(tmp) / "snapshot")
            _, records = load_snapshot(snapshot)
            records["views.jsonl"][0]["document"]["sections"][0]["blocks"][0][
                "entityIds"] = ["item:存在しない"]
            rewrite(snapshot, "views.jsonl", records["views.jsonl"])
            report = validate_snapshot(snapshot)
            self.assertFalse(report["ok"])
            self.assertTrue(any("unresolved entity reference" in e
                                for e in report["errors"]))

    def test_relation_without_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = copy_fixture(Path(tmp) / "snapshot")
            _, records = load_snapshot(snapshot)
            records["relations.jsonl"][0]["source_key"] = "generated:unknown"
            rewrite(snapshot, "relations.jsonl", records["relations.jsonl"])
            report = validate_snapshot(snapshot)
            self.assertFalse(report["ok"])


def packed(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64encode(
        gzip.compress(json.dumps(payload, ensure_ascii=False).encode())))


class ConverterTest(unittest.TestCase):
    def test_convert_packed_knowledge(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            page = {
                "id": "kv0001", "name": "知識ビュー/ライセンススキル/調合スキル",
                "title": "調合スキル", "description": "薬を製造するスキル。",
                "category": "知識ビュー", "subcategory": "ライセンススキル",
                "region": None, "lvBand": None, "freshness": "現行",
                "reach": "汎用", "headings": ["概要"], "excerpt": "概要",
                "source": "knowledge", "kind": "ライセンススキル", "bundle": 0,
            }
            item = {**page, "id": "kv0002", "name": "知識ビュー/アイテム/活力草",
                    "title": "活力草", "description": "調合の材料。",
                    "subcategory": "アイテム", "kind": "アイテム"}
            packed(data / "knowledge-index.txt",
                   {"snapshot": "2026-11-04", "count": 2, "pages": [page, item]})
            packed(data / "knowledge" / "bundle-000.txt", {"pages": {
                "kv0001": {"bodyHtml": (
                    '<div class="wrap"><span class="badge">スキル</span>'
                    "<h1>調合スキル</h1><p>薬を製造するスキル。</p>"
                    '<h2>取得方法</h2><p><a href="/talewiki/view/?p=kv0002">'
                    "活力草</a>を使う。</p>"
                    "<h2>出典・鮮度</h2><p>出典メモ</p></div>"),
                    "sourceUrl": None, "related": []},
                "kv0002": {"bodyHtml": "<h1>活力草</h1><p>調合の材料。</p>",
                           "sourceUrl": None, "related": []},
            }})
            records, snapshot_date = convert_packed.convert(data)
            self.assertEqual(snapshot_date, "2026-11-04")
            keys = {row["stable_key"] for row in records["entities.jsonl"]}
            self.assertEqual(keys, {"skill:調合スキル", "item:活力草"})
            self.assertEqual(len(records["views.jsonl"]), 2)
            self.assertEqual(len(records["relations.jsonl"]), 1)
            self.assertEqual(records["relations.jsonl"][0]["to_key"], "item:活力草")
            document = records["views.jsonl"][1]["document"] \
                if records["views.jsonl"][1]["entity_key"] == "skill:調合スキル" \
                else records["views.jsonl"][0]["document"]
            headings = [s["heading"] for s in document["sections"]]
            self.assertNotIn("出典・鮮度", headings)
            out = Path(tmp) / "snapshot"
            write_snapshot(out, records, {"dataset_version": "test-1"})
            self.assertTrue(validate_snapshot(out)["ok"])


    def test_convert_skill_kind_and_vocabulary(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            page = {
                "id": "kv0001", "name": "知識ビュー/スキル/共通スキル",
                "title": "共通スキル", "description": "共通スキル。",
                "category": "知識ビュー", "subcategory": "スキル",
                "region": None, "lvBand": None, "freshness": "現行",
                "reach": "汎用", "headings": ["概要"], "excerpt": "概要",
                "source": "knowledge", "kind": "スキル", "bundle": 0,
            }
            packed(data / "knowledge-index.txt",
                   {"snapshot": "2026-11-04", "count": 1, "pages": [page]})
            packed(data / "knowledge" / "bundle-000.txt", {"pages": {
                "kv0001": {"bodyHtml": "<h1>共通スキル</h1><p>概要。</p>",
                           "sourceUrl": None, "related": []},
            }})
            vocabulary = Path(tmp) / "search-vocabulary.json"
            vocabulary.write_text(json.dumps({
                "sources": {
                    "O1": {"name": "公式 告知", "url": "https://example.invalid/o",
                           "observed": "2026-06-17"},
                    "N1": {"name": "note 記事", "url": "https://example.invalid/n",
                           "observed": "2026-12-21"},
                },
                "vocabulary": [
                    {"term": "H", "expansion": "ハード難易度",
                     "confidence": "multi", "sources": ["O1", "N1"]},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            records, _ = convert_packed.convert(data, vocabulary)
            self.assertEqual(
                {row["stable_key"] for row in records["entities.jsonl"]},
                {"skill:共通スキル"})
            self.assertEqual(records["vocabulary.jsonl"], [{
                "term": "H", "normalized_term": "h",
                "expansion": "ハード難易度", "confidence": "multi",
                "source_keys": ["search-vocabulary:O1",
                                "search-vocabulary:N1"],
            }])
            source_types = {row["source_key"]: row["source_type"]
                            for row in records["sources.jsonl"]}
            self.assertEqual(source_types["search-vocabulary:O1"], "official")
            self.assertEqual(source_types["search-vocabulary:N1"], "community")
            out = Path(tmp) / "snapshot"
            write_snapshot(out, records, {"dataset_version": "test-1"})
            self.assertTrue(validate_snapshot(out)["ok"])


FAKE_PSQL = """#!PYTHON
import json, os, sys
sql = sys.stdin.read()
with open(os.environ["FAKE_PSQL_LOG"], "a", encoding="utf-8") as fh:
    fh.write(sql + "\\n---CALL---\\n")
if "json_build_object" in sql:
    print(json.dumps({"entities": 6, "relations": 3, "facts": 2,
                      "chunks": 4, "views": 3, "vocabulary": 2, "embeddings": 0,
                      "public_old": 0, "schema_bytes": 1048576}))
""".replace("PYTHON", sys.executable)


class IngestTest(unittest.TestCase):
    def test_psql_uses_remote_parameters_without_credentials_in_argv(self):
        url = ("postgresql://owner%40example:p%40ss%3Aword%2F%25%20"
               "@ep-fixture.invalid:5433/neon%20db"
               "?sslmode=require&channel_binding=require&connect_timeout=12"
               "&application_name=talewiki&options=-c%20statement_timeout%3D5000")
        with mock.patch.dict(os.environ, {"NEON_DATABASE_URL_DIRECT": url,
                                         "PSQL_BIN": "/fixture/psql"}, clear=True), \
                mock.patch.object(ingest_module.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "ok\n", "")
            self.assertEqual(ingest_module.run_psql("SELECT 1", tuples_only=True),
                             "ok\n")
        args = run.call_args.args[0]
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["PGHOST"], "ep-fixture.invalid")
        self.assertEqual(env["PGPORT"], "5433")
        self.assertEqual(env["PGDATABASE"], "neon db")
        self.assertEqual(env["PGUSER"], "owner@example")
        self.assertEqual(env["PGPASSWORD"], "p@ss:word/% ")
        self.assertEqual(env["PGSSLMODE"], "require")
        self.assertEqual(env["PGCHANNELBINDING"], "require")
        self.assertEqual(env["PGCONNECT_TIMEOUT"], "12")
        self.assertEqual(env["PGAPPNAME"], "talewiki")
        self.assertEqual(env["PGOPTIONS"], "-c statement_timeout=5000")
        self.assertNotIn(url, args)
        self.assertNotIn(env["PGPASSWORD"], " ".join(args))
        self.assertIn("-At", args)
        self.assertEqual(run.call_args.kwargs["input"], "SELECT 1")

    def test_psql_uri_defaults_ipv6_and_query_overrides(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            env = ingest_module.psql_environment(
                "postgres://[::1]/neondb?host=ep-other.invalid&port=5434")
            self.assertEqual(env["PGHOST"], "ep-other.invalid")
            self.assertEqual(env["PGPORT"], "5434")
            env = ingest_module.psql_environment("postgres://[::1]/neondb")
            self.assertEqual(env["PGHOST"], "::1")
            self.assertEqual(env["PGPORT"], "5432")

    def test_psql_invalid_uri_fails_before_process_without_leaking(self):
        for url in ("", "https://owner:secret@fixture.invalid/db",
                    "postgres://owner:secret@/db",
                    "postgres://owner:secret@fixture.invalid",
                    "postgres://owner:secret@fixture.invalid:bad/db",
                    "postgres://owner:secret@fixture.invalid/db?unknown=secret",
                    "postgres://owner:secret@fixture.invalid/db?host=",
                    "postgres://owner:secret@fixture.invalid/db?password=%00"):
            with self.subTest(url=url), \
                    mock.patch.dict(os.environ, {"NEON_DATABASE_URL_DIRECT": url,
                                                 "PSQL_BIN": "/fixture/psql"}, clear=True), \
                    mock.patch.object(ingest_module.subprocess, "run") as run:
                with self.assertRaises(ingest_module.IngestError) as raised:
                    ingest_module.run_psql("SELECT 1")
                run.assert_not_called()
                self.assertNotIn("secret", str(raised.exception))
                self.assertNotIn("fixture.invalid", str(raised.exception))

    def test_psql_error_redacts_decoded_password(self):
        url = "postgresql://owner:p%40ssword@fixture.invalid/neondb?sslmode=require"
        with mock.patch.dict(os.environ, {"NEON_DATABASE_URL_DIRECT": url,
                                         "PSQL_BIN": "/fixture/psql"}, clear=True), \
                mock.patch.object(ingest_module.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 1, "", f"connection failed: {url}; password=p@ssword")
            with self.assertRaises(ingest_module.IngestError) as raised:
                ingest_module.run_psql("SELECT 1")
        self.assertIn("psql failed", str(raised.exception))
        self.assertNotIn(url, str(raised.exception))
        self.assertNotIn("p@ssword", str(raised.exception))

    def run_ingest(self, args, env_extra=None):
        env = {**os.environ}
        env.pop("GEMINI_API_KEY", None)
        env.update(env_extra or {})
        return subprocess.run(
            [sys.executable, str(TOOLS / "ingest.py"), *args],
            capture_output=True, text=True, env=env)

    def test_dry_run_fixture(self):
        result = self.run_ingest([
            "--snapshot-url", str(FIXTURE), "--dataset-version", "fixture-1",
            "--allow-missing-embeddings", "--dry-run"])
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["public_entities"], 5)

    def test_version_mismatch_fails(self):
        result = self.run_ingest([
            "--snapshot-url", str(FIXTURE), "--dataset-version", "other",
            "--allow-missing-embeddings", "--dry-run"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not match", result.stderr)

    def test_missing_embedding_key_fails_closed(self):
        result = self.run_ingest([
            "--snapshot-url", str(FIXTURE),
            "--dataset-version", "fixture-1"],
            {"NEON_DATABASE_URL_DIRECT": "postgres://fixture.invalid/neondb"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GEMINI_API_KEY is not set", result.stderr)
        self.assertNotIn("fixture.invalid", result.stdout + result.stderr)

    def test_full_ingest_with_fake_psql_swaps_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "psql"
            fake.write_text(FAKE_PSQL)
            fake.chmod(0o700)
            log = Path(tmp) / "psql.log"
            result = self.run_ingest(
                ["--snapshot-url", str(FIXTURE),
                 "--dataset-version", "fixture-1",
                 "--allow-missing-embeddings"],
                {"NEON_DATABASE_URL_DIRECT": "postgres://fixture.invalid/neondb",
                 "PSQL_BIN": str(fake), "FAKE_PSQL_LOG": str(log)})
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["embeddings"], 0)
            self.assertNotIn("fixture.invalid", result.stdout + result.stderr)
            sql = log.read_text(encoding="utf-8")
            self.assertIn("create_knowledge_schema('talewiki_staging')", sql)
            self.assertIn("\\copy talewiki_staging.entities", sql)
            self.assertIn("\\copy talewiki_staging.search_vocabulary", sql)
            self.assertIn("INSERT INTO talewiki_staging.dataset_meta", sql)
            self.assertIn("ALTER SCHEMA talewiki_staging RENAME TO talewiki_active", sql)
            # The swap happens after staging validation.
            self.assertLess(sql.index("json_build_object"),
                            sql.index("RENAME TO talewiki_active"))

    def test_empty_embedding_model_falls_back_to_default(self):
        for value in (None, "", "   "):
            self.assertEqual(
                ingest_module.resolve_embedding_model(value),
                "gemini-embedding-001")
        self.assertEqual(
            ingest_module.resolve_embedding_model(" custom-model "),
            "custom-model")
        result = self.run_ingest(
            ["--snapshot-url", str(FIXTURE),
             "--dataset-version", "fixture-1", "--dry-run"],
            {"GEMINI_API_KEY": "fixture-key",
             "GEMINI_EMBEDDING_MODEL": "   "})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["embedding_model"],
                         "gemini-embedding-001")

    def test_embedding_http_error_includes_redacted_detail(self):
        body = json.dumps({"error": {
            "code": 404,
            "message": "models/gemini-embedding-001 is not found for fixture-key",
            "status": "NOT_FOUND",
        }}).encode()
        captured = {}

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["payload"] = json.loads(request.data.decode())
            raise urllib.error.HTTPError(
                request.full_url, 404, "Not Found", {},
                io.BytesIO(body))

        with mock.patch.object(ingest_module.urllib.request, "urlopen",
                               fake_urlopen):
            with self.assertRaises(ingest_module.IngestError) as raised:
                ingest_module._embed_batch(
                    ["調合スキル"], "fixture-key", "gemini-embedding-001")
        message = str(raised.exception)
        self.assertIn("HTTP 404", message)
        self.assertIn("NOT_FOUND", message)
        self.assertIn("is not found", message)
        self.assertNotIn("fixture-key", message)
        self.assertTrue(captured["url"].endswith(
            "/models/gemini-embedding-001:batchEmbedContents"))
        request = captured["payload"]["requests"][0]
        self.assertEqual(request["model"], "models/gemini-embedding-001")
        self.assertEqual(request["taskType"], "RETRIEVAL_DOCUMENT")
        self.assertEqual(request["outputDimensionality"], 768)
        self.assertEqual(request["embedContentConfig"], {
            "taskType": "RETRIEVAL_DOCUMENT",
            "outputDimensionality": 768,
        })

    def test_embedding_pacing_settings(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ingest_module._embedding_batch_size(), 50)
            self.assertEqual(ingest_module._embedding_batch_interval(), 1.0)
        with mock.patch.dict(os.environ, {
                "GEMINI_EMBEDDING_BATCH_SIZE": "25",
                "GEMINI_EMBEDDING_BATCH_INTERVAL_SECONDS": "30"}):
            self.assertEqual(ingest_module._embedding_batch_size(), 25)
            self.assertEqual(ingest_module._embedding_batch_interval(), 30.0)
        with mock.patch.dict(os.environ, {
                "GEMINI_EMBEDDING_BATCH_SIZE": "9999",
                "GEMINI_EMBEDDING_BATCH_INTERVAL_SECONDS": "bogus"}):
            self.assertEqual(ingest_module._embedding_batch_size(), 100)
            self.assertEqual(ingest_module._embedding_batch_interval(), 1.0)

    def test_embedding_429_waits_for_retry_hint(self):
        body = json.dumps({"error": {
            "code": 429, "status": "RESOURCE_EXHAUSTED",
            "message": "quota exceeded",
            "details": [{"retryDelay": "90s"}],
        }}).encode()
        calls = {"count": 0}

        def fake_urlopen(request, timeout):
            calls["count"] += 1
            if calls["count"] == 1:
                raise urllib.error.HTTPError(
                    request.full_url, 429, "Too Many Requests", {},
                    io.BytesIO(body))
            payload = {"embeddings": [{"values": [0.1] * 768}]}
            return io.BytesIO(json.dumps(payload).encode())

        sleeps = []
        with mock.patch.object(ingest_module.urllib.request, "urlopen",
                               fake_urlopen), \
                mock.patch.object(ingest_module.time, "sleep",
                                  sleeps.append):
            vectors = ingest_module._embed_batch(
                ["調合スキル"], "fixture-key", "gemini-embedding-001")
        self.assertEqual(len(vectors), 1)
        self.assertEqual(sleeps, [90.0])

    def test_fetch_embeddings_batches_and_pauses(self):
        entities = [{"stable_key": f"item:{i}", "name": f"n{i}",
                     "summary": "s", "visibility": "public"}
                    for i in range(120)]
        sizes = []

        def fake_batch(texts, api_key, model):
            sizes.append(len(texts))
            return [[1.0] + [0.0] * 767 for _ in texts]

        sleeps = []
        with mock.patch.object(ingest_module, "_embed_batch", fake_batch), \
                mock.patch.object(ingest_module.time, "sleep",
                                  sleeps.append), \
                mock.patch.dict(os.environ, {}, clear=True):
            result = ingest_module.fetch_embeddings(
                entities, "fixture-key", "gemini-embedding-001")
        self.assertEqual(sizes, [50, 50, 20])
        self.assertEqual(sleeps, [1.0, 1.0])
        self.assertEqual(len(result), 120)

    def test_fetch_embeddings_truncates_oversized_vectors(self):
        entities = [{"stable_key": "character:アナイス", "name": "アナイス",
                     "summary": "s", "visibility": "public"}]

        def fake_batch(texts, api_key, model):
            # API ignored outputDimensionality and returned 3072 dims.
            return [[3.0, 4.0] + [0.0] * 766 + [100.0] * (3072 - 768)]

        with mock.patch.object(ingest_module, "_embed_batch", fake_batch), \
                mock.patch.dict(os.environ, {}, clear=True):
            result = ingest_module.fetch_embeddings(
                entities, "fixture-key", "gemini-embedding-001")
        vector = result["character:アナイス"]
        self.assertEqual(len(vector), 768)
        self.assertAlmostEqual(vector[0], 0.6)
        self.assertAlmostEqual(vector[1], 0.8)

    def test_fetch_embeddings_rejects_undersized_vectors(self):
        entities = [{"stable_key": "item:1", "name": "n",
                     "summary": "s", "visibility": "public"}]

        def fake_batch(texts, api_key, model):
            return [[0.1] * 100 for _ in texts]

        with mock.patch.object(ingest_module, "_embed_batch", fake_batch), \
                mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ingest_module.IngestError):
                ingest_module.fetch_embeddings(
                    entities, "fixture-key", "gemini-embedding-001")

    def test_copy_payload_escapes_text(self):
        _, records = load_snapshot(FIXTURE)
        payloads = ingest_module.build_copy_payloads(records, {}, None)
        columns, text = payloads["entities"]
        self.assertIn("stable_key", columns)
        self.assertEqual(len(text.strip().splitlines()), 6)
        self.assertIn("skill:調合スキル", text)
        columns, text = payloads["search_vocabulary"]
        self.assertIn("normalized_term", columns)
        self.assertEqual(len(text.strip().splitlines()), 2)
        self.assertIn("ハード難易度", text)

    def test_copy_json_values_roundtrip_all_json_types(self):
        import re
        values = ['日本語 "引用"\n改行\tタブ\\path', "", 12, 1.5,
                  True, False, None, {"label": "値", "flag": False}, ["値", None]]
        _, records = load_snapshot(FIXTURE)
        template = records["facts.jsonl"][0]
        records["facts.jsonl"] = [{**template, "value": value} for value in values]
        _, text = ingest_module.build_copy_payloads(records, {}, None)["facts"]
        for line, expected in zip(text.splitlines(), values, strict=True):
            escaped = line.split('\t')[4]
            # PostgreSQL COPY text unescapes before its jsonb input parser.
            decoded = re.sub(r'\\([\\tnr])',
                             lambda m: {'\\': '\\', 't': '\t', 'n': '\n', 'r': '\r'}[m[1]], escaped)
            self.assertEqual(json.loads(decoded), expected)
            self.assertIs(type(json.loads(decoded)), type(expected))


if __name__ == "__main__":
    unittest.main()
