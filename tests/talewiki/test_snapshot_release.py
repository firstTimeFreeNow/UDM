"""Release automation tests: local fixtures and mocked cloud/DB/API only."""
import base64
import copy
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/talewiki"))
import ingest
import release_snapshot as release
from talewiki_snapshot import load_snapshot, snapshot_fingerprint

FIXTURE = ROOT / "tools/talewiki/fixtures/mini-snapshot"
SHA = "a" * 40
TAG = "snapshot/v0.0.1"


class ReleaseTest(unittest.TestCase):
    def packed_inputs(self, work):
        from packed_artifact import LEGACY_FILES
        source = work / "packed-source"
        source.mkdir()
        for name in LEGACY_FILES:
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        release.deterministic_archive(source, work / "packed.tar.gz")
        snapshot = work / "build/snapshot"
        snapshot.parent.mkdir()
        shutil.copytree(FIXTURE, snapshot)
        manifest, _ = load_snapshot(snapshot)
        manifest.update(dataset_version="0.0.1", release={"tag": TAG, "sha": SHA})
        (snapshot / "manifest.json").write_text(json.dumps(manifest))

    def test_context_and_invalid_release_inputs(self):
        self.assertEqual(release.release_context(TAG, SHA)["snapshot_url"],
                         "gs://udm-talewiki-snapshots/snapshots/0.0.1/talewiki-snapshot.tar.gz")
        self.assertEqual(release.release_context("snapshot/v1.2.3-hotfix.1", SHA)["dataset_version"], "1.2.3-hotfix.1")
        for tag, sha in [("backend/v1.2.3", SHA), ("snapshot/v01.2.3", SHA), (TAG, "main")]:
            with self.assertRaises(ingest.IngestError):
                release.release_context(tag, sha)

    def test_generation_uses_pinned_inputs_and_direct_pipeline_without_cloud(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "inputs.json"
            source.write_text("fixture input manifest")
            manifest, _ = load_snapshot(FIXTURE)
            manifest["dataset_version"] = "0.0.1"
            manifest["generation"] = {"input_manifest_sha256": "digest",
                                      "reference_date": "2026-12-22"}
            def pipeline(command, **kwargs):
                self.assertIn("scripts/pipeline.py", command[1])
                self.assertIn("--external-manifest", command)
                self.assertNotIn("convert_packed.py", command)
                output = work / "build/snapshot"
                shutil.copytree(FIXTURE, output)
                (output / "manifest.json").write_text(json.dumps(manifest))
                packed = work / "build/generated/packed"
                packed.mkdir(parents=True)
                (packed / "knowledge-index.txt").write_text("fixture")
                return subprocess.CompletedProcess(command, 0, "", "")
            with mock.patch("external_inputs.read_manifest", return_value=({}, "digest")), \
                    mock.patch.object(release, "check_generation_coverage"), \
                    mock.patch.object(release.subprocess, "run", side_effect=pipeline):
                archive, result = release.generate(work, release.release_context(TAG, SHA), source)
            self.assertEqual(result["release"], {"tag": TAG, "sha": SHA})
            self.assertTrue((work / "packed.tar.gz").is_file())
            report = ingest.ingest(str(archive), dataset_version="0.0.1", dry_run=True)
            self.assertTrue(report["dry_run"])

    def test_archive_identity_ignores_file_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "source"
            source.mkdir()
            data = source / "data.json"
            data.write_text("{}")
            release.deterministic_archive(source, work / "first.tar.gz")
            os.utime(data, (10, 10))
            release.deterministic_archive(source, work / "second.tar.gz")
            self.assertEqual((work / "first.tar.gz").read_bytes(),
                             (work / "second.tar.gz").read_bytes())

    def test_missing_entities_stop_release_before_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "entities.jsonl").write_text('{"stable_key":"recipe:present"}\n')
            expected = {"entities.jsonl": [{"stable_key": "recipe:present"},
                                          {"stable_key": "recipe:missing"}]}
            with mock.patch("convert_packed.convert", return_value=(expected, "date")):
                with self.assertRaisesRegex(ingest.IngestError, "missing=1.*refusing to publish"):
                    release.check_generation_coverage(work, work)

    def test_cloud_upload_uses_creation_precondition(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "archive"
            source.write_bytes(b"snapshot")
            with mock.patch.object(release.subprocess, "run", return_value=
                                   subprocess.CompletedProcess([], 0, "fixture-token\n", "")) as run, \
                    mock.patch.object(release.urllib.request, "urlopen") as upload:
                result = release.cloud_copy(source, release.BUCKET + "/snapshots/0.2.1/archive", create=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(run.call_args.args[0], ["gcloud", "auth", "print-access-token"])
            request = upload.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.data, b"snapshot")
            parsed = urllib.parse.urlsplit(request.full_url)
            self.assertEqual(parsed.path, "/upload/storage/v1/b/udm-talewiki-snapshots/o")
            self.assertEqual(urllib.parse.parse_qs(parsed.query), {
                "uploadType": ["media"], "name": ["snapshots/0.2.1/archive"], "ifGenerationMatch": ["0"]})

    def test_failed_upload_never_exposes_bearer_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "archive"
            source.write_bytes(b"snapshot")
            with mock.patch.object(release.subprocess, "run", return_value=
                                   subprocess.CompletedProcess([], 0, "fixture-token\n", "")), \
                    mock.patch.object(release.urllib.request, "urlopen", side_effect=
                                      urllib.error.URLError("fixture-token")):
                result = release.cloud_copy(source, release.BUCKET + "/snapshots/0.2.1/archive", create=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("fixture-token", result.stderr)

    def test_fingerprint_ignores_release_and_time_but_detects_vocabulary(self):
        manifest, _ = load_snapshot(FIXTURE)
        changed = copy.deepcopy(manifest)
        changed.update(dataset_version="other", generated_at="tomorrow", release={"sha": SHA})
        self.assertEqual(snapshot_fingerprint(manifest), snapshot_fingerprint(changed))
        changed["files"]["vocabulary.jsonl"] = {"sha256": "different", "count": 1}
        self.assertNotEqual(snapshot_fingerprint(manifest), snapshot_fingerprint(changed))

    def test_existing_archive_reused_only_when_release_and_content_match(self):
        manifest, _ = load_snapshot(FIXTURE)
        manifest.update(dataset_version="0.0.1", release={"tag": TAG, "sha": SHA})
        for different in (False, True):
            old = copy.deepcopy(manifest)
            if different:
                old["release"]["sha"] = "b" * 40
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(release, "generate", return_value=(Path(tmp)/"archive", manifest)), \
                    mock.patch.object(release, "cloud_copy", return_value=subprocess.CompletedProcess([], 1)), \
                    mock.patch.object(release, "fetch_snapshot", return_value=Path(tmp)), \
                    mock.patch.object(release, "immutable_file"), \
                    mock.patch.object(release, "checked_manifest", return_value=old):
                if different:
                    with self.assertRaisesRegex(ingest.IngestError, "refusing to overwrite"):
                        release.prepare(TAG, SHA, Path(tmp), FIXTURE)
                else:
                    self.assertEqual(release.prepare(TAG, SHA, Path(tmp), FIXTURE)["dataset_version"], "0.0.1")

    def test_successful_applied_or_unchanged_record_tracks_active_version(self):
        for skipped in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                self.packed_inputs(work)
                result = {"ok": True, "dry_run": False, "skipped": skipped,
                          "dataset_version": "0.0.1", "active_dataset_version": "old" if skipped else "0.0.1",
                          "active_snapshot_url": "gs://udm-talewiki-snapshots/snapshots/old/archive",
                          "content_hash": "digest", "embedding_model": "gemini-embedding-001"}
                path = work / "result.json"
                path.write_text(json.dumps(result))
                with mock.patch.object(release, "cloud_copy", return_value=subprocess.CompletedProcess([], 0)) as upload:
                    receipt = release.record(TAG, SHA, path, work)
                self.assertEqual(receipt["outcome"], "unchanged" if skipped else "applied")
                self.assertEqual(receipt["active_dataset_version"], result["active_dataset_version"])
                self.assertTrue(upload.call_args.kwargs["create"])

    def test_failed_or_dry_run_ingest_never_records_success(self):
        for result in [{"ok": False}, {"ok": True, "dry_run": True}, {"ok": True, "dry_run": False, "dataset_version": "other"}]:
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(release, "cloud_copy") as upload:
                path = Path(tmp) / "result.json"
                path.write_text(json.dumps(result))
                with self.assertRaises(ingest.IngestError):
                    release.record(TAG, SHA, path, Path(tmp))
                upload.assert_not_called()

    def test_existing_receipt_is_verified_and_never_overwritten(self):
        for mismatch in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                self.packed_inputs(work)
                result = {"ok": True, "dry_run": False, "skipped": True,
                          "dataset_version": "0.0.1", "active_dataset_version": "old",
                          "active_snapshot_url": "gs://udm-talewiki-snapshots/snapshots/old/archive",
                          "content_hash": "digest", "embedding_model": "gemini-embedding-001"}
                path = work / "result.json"; path.write_text(json.dumps(result))
                def cloud(source, destination, create=False):
                    if create: return subprocess.CompletedProcess([], 1)
                    existing = {**release.release_context(TAG, SHA), "content_hash": "wrong" if mismatch else "digest"}
                    Path(destination).write_text(json.dumps(existing))
                    return subprocess.CompletedProcess([], 0)
                with mock.patch.object(release, "cloud_copy", side_effect=cloud):
                    if mismatch:
                        with self.assertRaisesRegex(ingest.IngestError, "refusing to overwrite"):
                            release.record(TAG, SHA, path, work)
                    else:
                        release.record(TAG, SHA, path, work)

    def test_upload_failure_before_ingest_is_not_treated_as_success(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(release, "generate", return_value=(Path(tmp)/"archive", {})), \
                mock.patch.object(release, "cloud_copy", return_value=subprocess.CompletedProcess([], 1)), \
                mock.patch.object(release, "fetch_snapshot", side_effect=ingest.IngestError("not uploaded")):
            with self.assertRaisesRegex(ingest.IngestError, "not uploaded"):
                release.prepare(TAG, SHA, Path(tmp), FIXTURE)


    def test_packed_pin_is_emitted_only_after_successful_receipt(self):
        for receipt_ok in (False, True):
            with self.subTest(receipt_ok=receipt_ok), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                self.packed_inputs(work)
                result = {"ok": True, "dry_run": False, "dataset_version": "0.0.1",
                          "active_dataset_version": "0.0.1", "content_hash": "digest",
                          "active_snapshot_url": "gs://udm-talewiki-snapshots/snapshots/0.0.1/archive",
                          "embedding_model": "gemini-embedding-001"}
                result_file = work / "result.json"
                result_file.write_text(json.dumps(result))
                output = work / "github-output"
                with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}), \
                        mock.patch.object(release, "cloud_copy", return_value=subprocess.CompletedProcess([], 0 if receipt_ok else 1)):
                    if not receipt_ok:
                        with self.assertRaises(ingest.IngestError):
                            release.record(TAG, SHA, result_file, work)
                        self.assertFalse(output.exists())
                        self.assertFalse((work / "packed-manifest.json").exists())
                        continue
                    release.record(TAG, SHA, result_file, work)
                line = output.read_text().splitlines()
                self.assertEqual(len(line), 1)
                self.assertTrue(line[0].startswith("packed_manifest="))
                manifest = json.loads(line[0].split("=", 1)[1])
                self.assertEqual(manifest["version"], SHA)
                self.assertEqual(manifest["key"], "snapshots/0.0.1/packed.tar.gz")
                self.assertEqual(manifest["bytes"], (work / "packed.tar.gz").stat().st_size)
                self.assertEqual(manifest, json.loads((work / "packed-manifest.json").read_text()))

    def test_packed_source_must_match_the_release_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            self.packed_inputs(work)
            path = work / "build/snapshot/manifest.json"
            snapshot = json.loads(path.read_text())
            snapshot["release"]["sha"] = "b"*40
            path.write_text(json.dumps(snapshot))
            with self.assertRaisesRegex(ingest.IngestError, "does not match"):
                release.packed_manifest(work, release.release_context(TAG, SHA))

    def test_packed_calculation_pin_is_verified_against_the_archive(self):
        from calculation_fixture import fixture
        from external_inputs import InputError
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            self.packed_inputs(work)
            document = fixture()
            (work / "packed-source/calc-definitions.json").write_text(json.dumps(document))
            release.deterministic_archive(work / "packed-source", work / "packed.tar.gz")
            snapshot = {"dataset_version": "0.0.1", "release": {"tag": TAG, "sha": SHA},
                        "calculations": {k: document[k] for k in ("version", "sha256")}}
            with mock.patch.object(release, "checked_manifest", return_value=snapshot):
                pin = release.packed_manifest(work, release.release_context(TAG, SHA))
                self.assertEqual(pin["calculations"], snapshot["calculations"])
                snapshot["calculations"] = {"version": document["version"], "sha256": "0"*64}
                with self.assertRaises(InputError):
                    release.packed_manifest(work, release.release_context(TAG, SHA))
                del snapshot["calculations"]
                with self.assertRaisesRegex(ingest.IngestError, "not paired"):
                    release.packed_manifest(work, release.release_context(TAG, SHA))


class UnchangedIngestTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.current = Path(self.temp.name) / "current"
        self.previous = Path(self.temp.name) / "previous"
        shutil.copytree(FIXTURE, self.current)
        shutil.copytree(FIXTURE, self.previous)
        previous_manifest = json.loads((self.previous / "manifest.json").read_text())
        previous_manifest["dataset_version"] = "previous"
        (self.previous / "manifest.json").write_text(json.dumps(previous_manifest))
        self.manifest, self.records = load_snapshot(self.current)
        self.public = sum(e["visibility"] == "public" for e in self.records["entities.jsonl"])
        self.active = {"version": "previous", "source_snapshot_uri": "gs://udm-talewiki-snapshots/snapshots/previous/archive",
                       "embedding_model": "gemini-embedding-001", "embedding_dimensions": 768, "embeddings": self.public}

    def invoke(self, active, changed=False, validation_failure=False):
        if changed:
            manifest = json.loads((self.previous / "manifest.json").read_text())
            # A different file identity must trigger a full import. Validation
            # of the old archive is independently mocked for this branch.
            manifest["files"]["entities.jsonl"]["sha256"] = "other"
            (self.previous / "manifest.json").write_text(json.dumps(manifest))
        def fetch(url, workdir):
            return self.current if url == "incoming" else self.previous
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-key"}), \
                mock.patch.object(ingest, "fetch_snapshot", side_effect=fetch), \
                mock.patch.object(ingest, "validate_snapshot", return_value={"ok": True, "warnings": []}), \
                mock.patch.object(ingest, "active_snapshot_metadata", return_value=active), \
                mock.patch.object(ingest, "fetch_embeddings", return_value={}) as embed, \
                mock.patch.object(ingest, "load_staging") as load, \
                mock.patch.object(ingest, "validate_staging", side_effect=ingest.IngestError("bad staging") if validation_failure else None, return_value={}) as validate, \
                mock.patch.object(ingest, "swap_active") as swap:
            if validation_failure:
                with self.assertRaisesRegex(ingest.IngestError, "bad staging"):
                    ingest.ingest("incoming", skip_unchanged=True)
                swap.assert_not_called()
                return
            result = ingest.ingest("incoming", skip_unchanged=True)
            return result, embed.call_count, load.call_count, swap.call_count

    def test_identical_content_and_model_make_no_api_or_db_writes(self):
        result, embed, load, swap = self.invoke(self.active)
        self.assertTrue(result["skipped"])
        self.assertEqual(result["active_dataset_version"], "previous")
        self.assertEqual((embed, load, swap), (0, 0, 0))

    def test_changed_content_runs_full_embedding_and_validation_before_swap(self):
        result, embed, load, swap = self.invoke(self.active, changed=True)
        self.assertFalse(result["skipped"])
        self.assertEqual((embed, load, swap), (1, 1, 1))

    def test_missing_active_or_changed_model_dimensions_or_count_never_skip(self):
        for active in [None, {**self.active, "embedding_model": "new-model"},
                       {**self.active, "embedding_dimensions": 3072}, {**self.active, "embeddings": 0}]:
            result, embed, load, swap = self.invoke(active)
            self.assertFalse(result["skipped"])
            self.assertEqual((embed, load, swap), (1, 1, 1))

    def test_staging_validation_failure_never_swaps_active(self):
        self.invoke(None, validation_failure=True)

    def test_embedding_failure_never_creates_staging_or_swaps_active(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-key"}), \
                mock.patch.object(ingest, "fetch_embeddings", side_effect=ingest.IngestError("API failed")), \
                mock.patch.object(ingest, "load_staging") as load, \
                mock.patch.object(ingest, "swap_active") as swap:
            with self.assertRaisesRegex(ingest.IngestError, "API failed"):
                ingest.ingest(str(FIXTURE))
            load.assert_not_called()
            swap.assert_not_called()

    def test_manual_signed_https_url_is_not_echoed_in_success_output(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}), \
                mock.patch.object(ingest, "fetch_snapshot", return_value=FIXTURE), \
                mock.patch.object(ingest, "load_staging"), \
                mock.patch.object(ingest, "validate_staging", return_value={}), \
                mock.patch.object(ingest, "swap_active"):
            result = ingest.ingest("https://example.test/archive?token=private-token", allow_missing_embeddings=True)
        self.assertIsNone(result["active_snapshot_url"])
        self.assertNotIn("private-token", json.dumps(result))

    def test_dry_run_never_reads_db_or_generates_embeddings(self):
        with mock.patch.object(ingest, "active_snapshot_metadata") as db, \
                mock.patch.object(ingest, "fetch_embeddings") as api:
            result = ingest.ingest(str(FIXTURE), dry_run=True, skip_unchanged=True)
        self.assertTrue(result["dry_run"])
        db.assert_not_called()
        api.assert_not_called()


class PackedWorkflowBoundaryTest(unittest.TestCase):
    def test_release_attachment_job_has_no_cloud_identity_or_application_secrets(self):
        # Validate the permission boundary and success dependency in the actual
        # workflow, in addition to the mocked upload/ingest behavior above.
        text = (ROOT / '.github/workflows/talewiki-snapshot.yml').read_text()
        attachment = text.split('\n  packed-metadata:\n', 1)[1]
        self.assertIn('needs: [validate, ingest]', attachment)
        self.assertIn('contents: write', attachment)
        self.assertNotIn('id-token:', attachment)
        self.assertNotIn('google-github-actions/auth', attachment)
        self.assertNotIn('secrets.', attachment)
        self.assertNotIn('always()', attachment)
        self.assertIn('needs.ingest.outputs.packed_manifest', attachment)
        ingest = (ROOT / '.github/workflows/talewiki-ingest.yml').read_text()
        self.assertIn('value: ${{ jobs.ingest.outputs.packed_manifest }}', ingest)
        self.assertIn('packed_manifest: ${{ steps.record.outputs.packed_manifest }}', ingest)
        self.assertIn('contents: read', ingest)
        self.assertNotIn('contents: write', ingest)


if __name__ == "__main__":
    unittest.main()
