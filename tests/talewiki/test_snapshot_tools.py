import base64
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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
            records, snapshot_date = convert_packed.convert(data, False)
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


FAKE_PSQL = """#!PYTHON
import json, os, sys
sql = sys.stdin.read()
with open(os.environ["FAKE_PSQL_LOG"], "a", encoding="utf-8") as fh:
    fh.write(sql + "\\n---CALL---\\n")
if "json_build_object" in sql:
    print(json.dumps({"entities": 6, "relations": 3, "facts": 2,
                      "chunks": 4, "views": 3, "embeddings": 0,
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
            self.assertIn("INSERT INTO talewiki_staging.dataset_meta", sql)
            self.assertIn("ALTER SCHEMA talewiki_staging RENAME TO talewiki_active", sql)
            # The swap happens after staging validation.
            self.assertLess(sql.index("json_build_object"),
                            sql.index("RENAME TO talewiki_active"))

    def test_copy_payload_escapes_text(self):
        _, records = load_snapshot(FIXTURE)
        payloads = ingest_module.build_copy_payloads(records, {}, None)
        columns, text = payloads["entities"]
        self.assertIn("stable_key", columns)
        self.assertEqual(len(text.strip().splitlines()), 6)
        self.assertIn("skill:調合スキル", text)


if __name__ == "__main__":
    unittest.main()
