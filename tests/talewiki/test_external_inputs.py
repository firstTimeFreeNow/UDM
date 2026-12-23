"""External inputs fail closed; fixtures never contact GCS."""
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/talewiki"))
import external_inputs as inputs


class ExternalInputsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.manifest = {
            "bucket": "fixture-bucket", "reference_date": "2026-12-22",
            "objects": [self.object("crawl/source.zip", "crawl-source"),
                        self.object("seeds/v1/seed.tar.gz", "seed"),
                        self.object("datasets/v1/data/entities/test.json", "dataset")],
        }

    def object(self, key, role, content=b"{}"):
        return {"key": key, "role": role, "version": "v1", "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest()}

    def write_manifest(self, value):
        path = self.root / "inputs.json"
        path.write_text(json.dumps(value))
        return path

    def test_invalid_manifest_rejected_before_fetch(self):
        variants = []
        for key in ("../escape", "/absolute", "datasets/v1/data/../escape"):
            data = copy.deepcopy(self.manifest)
            data["objects"][2]["key"] = key
            variants.append(data)
        for field, value in (("bytes", 0), ("sha256", "wrong"), ("role", "snapshot")):
            data = copy.deepcopy(self.manifest)
            data["objects"][0][field] = value
            variants.append(data)
        data = copy.deepcopy(self.manifest)
        data["objects"].append(copy.deepcopy(data["objects"][0]))
        variants.append(data)
        data = copy.deepcopy(self.manifest)
        data["reference_date"] = "today"
        variants.append(data)
        for data in variants:
            with self.subTest(data=data), mock.patch.object(inputs.subprocess, "run") as run:
                with self.assertRaises(inputs.InputError):
                    inputs.read_manifest(self.write_manifest(data))
                run.assert_not_called()

    def test_manifest_identity_uses_exact_bytes(self):
        path = self.write_manifest(self.manifest)
        _, first = inputs.read_manifest(path)
        path.write_bytes(path.read_bytes() + b"\n")
        _, second = inputs.read_manifest(path)
        self.assertNotEqual(first, second)

    def test_verified_cache_never_fetches_and_tampered_cache_fails(self):
        obj = self.manifest["objects"][0]
        path = self.root / obj["sha256"]
        path.write_bytes(b"{}")
        with mock.patch.object(inputs.subprocess, "run") as run:
            self.assertEqual(inputs.fetch_object("bucket", obj, self.root), path)
            path.write_bytes(b"[]")
            with self.assertRaisesRegex(inputs.InputError, "input mismatch"):
                inputs.fetch_object("bucket", obj, self.root)
            run.assert_not_called()

    def test_failed_fetch_retries_are_bounded(self):
        with mock.patch.object(inputs.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 1)) as run:
            with self.assertRaisesRegex(inputs.InputError, "3 attempts"):
                inputs.fetch_object("bucket", self.manifest["objects"][0], self.root)
        self.assertEqual(run.call_count, 3)

    def test_download_mismatch_is_never_cached(self):
        obj = self.manifest["objects"][0]
        def download(command, **kwargs):
            Path(command[-1]).write_bytes(b"bad")
            return subprocess.CompletedProcess(command, 0)
        with mock.patch.object(inputs.subprocess, "run", side_effect=download):
            with self.assertRaisesRegex(inputs.InputError, "input mismatch"):
                inputs.fetch_object("bucket", obj, self.root)
        self.assertFalse((self.root / obj["sha256"]).exists())
        self.assertFalse(list(self.root.glob("*.partial")))

    def test_seed_links_and_traversal_are_rejected(self):
        for name, link in (("../escape", False), ("knowledge/link", True)):
            with self.subTest(name=name):
                archive = self.root / "seed.tar.gz"
                with tarfile.open(archive, "w:gz") as bundle:
                    member = tarfile.TarInfo(name)
                    if link:
                        member.type = tarfile.SYMTYPE
                        member.linkname = "/tmp"
                    bundle.addfile(member, io.BytesIO(b""))
                with self.assertRaises(inputs.InputError):
                    inputs.unpack_seed(archive, self.root / "unpacked")

    def test_zip_writer_without_utf8_flag_restores_japanese_filename(self):
        # Create a CP437 header carrying raw UTF-8, as in the supplied archive.
        name = "knowledge/views/料理.html"
        garbled = name.encode("utf-8").decode("cp437")
        class LegacyInfo(zipfile.ZipInfo):
            def _encodeFilenameFlags(self):
                return self.filename.encode("cp437"), self.flag_bits
        archive = self.root / "legacy.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(LegacyInfo(garbled), "fixture")
        inputs.unpack_crawl(archive, self.root / "unpacked")
        self.assertEqual((self.root / "unpacked" / name).read_text(), "fixture")

    def test_staging_uses_only_verified_inputs_without_mutating_repository(self):
        source = self.root / "data"
        source.mkdir()
        (source / "small.json").write_text("reviewed")
        cache = self.root / "cache"
        cache.mkdir()
        seed = self.root / "seed.tar.gz"
        with tarfile.open(seed, "w:gz") as bundle:
            for name in ("knowledge/views/test.json", "generated/index.json",
                         "knowledge/research.md", "knowledge/old-script.py"):
                member = tarfile.TarInfo(name)
                member.size = 2
                bundle.addfile(member, io.BytesIO(b"{}"))
        crawl = self.root / "crawl.zip"
        with zipfile.ZipFile(crawl, "w") as bundle:
            bundle.writestr("archive/originals/test.html", "source")
        contents = [crawl.read_bytes(), seed.read_bytes(), b'{"external":true}']
        for obj, data in zip(self.manifest["objects"], contents):
            obj.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            (cache / obj["sha256"]).write_bytes(data)
        path = self.write_manifest(self.manifest)
        work = self.root / "build"
        with mock.patch.object(inputs.subprocess, "run") as run:
            provenance = inputs.stage_inputs(path, source, work, cache)
            run.assert_not_called()
        self.assertEqual(provenance["reference_date"], "2026-12-22")
        self.assertEqual((work / "data/entities/test.json").read_bytes(), contents[2])
        self.assertEqual((work / "data/small.json").read_text(), "reviewed")
        self.assertFalse((source / "entities").exists())
        self.assertTrue((work / "knowledge/views/test.json").is_file())
        self.assertFalse((work / "knowledge/research.md").exists())
        self.assertFalse((work / "knowledge/old-script.py").exists())
        self.assertTrue((work / "crawl/archive/originals/test.html").is_file())

    def test_publish_validates_every_local_input_before_any_upload(self):
        manifest = self.write_manifest(self.manifest)
        with mock.patch.object(inputs.subprocess, "run") as run:
            with self.assertRaises(FileNotFoundError):
                inputs.publish_inputs(manifest, self.root / "missing-cache")
            run.assert_not_called()

    def test_unavailable_input_preserves_previous_work_area(self):
        source = self.root / "data"
        source.mkdir()
        (source / "small.json").write_text("reviewed")
        work = self.root / "build"
        (work / "snapshot").mkdir(parents=True)
        previous = work / "snapshot/manifest.json"
        previous.write_text("previous successful generation")
        with mock.patch.object(inputs, "fetch_object", side_effect=[
                self.root / "verified-crawl", inputs.InputError("missing seed")]):
            with self.assertRaisesRegex(inputs.InputError, "missing seed"):
                inputs.stage_inputs(self.write_manifest(self.manifest), source,
                                    work, self.root / "cache")
        self.assertEqual(previous.read_text(), "previous successful generation")
        self.assertEqual((source / "small.json").read_text(), "reviewed")

    def test_existing_cloud_input_must_match_before_upload_can_continue(self):
        path = self.write_manifest(self.manifest)
        (self.root / self.manifest["objects"][0]["sha256"]).write_bytes(b"{}")
        with mock.patch.object(inputs.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run, \
                mock.patch.object(inputs, "fetch_object", side_effect=inputs.InputError("input mismatch")):
            with self.assertRaisesRegex(inputs.InputError, "input mismatch"):
                inputs.publish_inputs(path, self.root)
            self.assertEqual(run.call_count, 1)
            self.assertIn("--if-generation-match=0", run.call_args.args[0])
