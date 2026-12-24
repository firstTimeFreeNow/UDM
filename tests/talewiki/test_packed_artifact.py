"""Packed installation rejects corrupt archives before changing public data."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/talewiki"))
import packed_artifact as packed
from external_inputs import InputError


class PackedArtifactTest(unittest.TestCase):
    def archive(self, path, names, link=False):
        with tarfile.open(path, "w:gz") as archive:
            for name in names:
                entry = tarfile.TarInfo(name)
                if link:
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = "/etc/passwd"
                    archive.addfile(entry)
                else:
                    entry.size = len(name.encode())
                    archive.addfile(entry, io.BytesIO(name.encode()))

    def test_verified_download_replaces_all_files_and_removes_stale_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive"
            self.archive(archive, sorted(packed.LEGACY_FILES))
            manifest = {"bucket": "udm-talewiki-snapshots", "version": "a" * 40,
                        "key": "packed/" + "a" * 40 + "/packed.tar.gz",
                        "bytes": archive.stat().st_size,
                        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
            path = root / "manifest.json"
            path.write_text(json.dumps(manifest))
            destination = root / "public"
            destination.mkdir()
            (destination / "stale").write_text("old")
            with patch("external_inputs.subprocess.run") as run:
                def copy(args, **kwargs):
                    Path(args[-1]).write_bytes(archive.read_bytes())
                    run.return_value.returncode = 0
                    return run.return_value
                run.side_effect = copy
                packed.fetch(path, destination, root / "cache")
            self.assertEqual({p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file()}, packed.LEGACY_FILES)

    def test_bad_member_sets_and_links_leave_existing_data_untouched(self):
        cases = [(list(packed.LEGACY_FILES) + ["../escape"], False),
                 (list(packed.LEGACY_FILES)[:-1], False),
                 ([*packed.LEGACY_FILES, next(iter(packed.LEGACY_FILES))], False),
                 (list(packed.LEGACY_FILES), True)]
        for names, link in cases:
            with self.subTest(names=names, link=link), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                destination = root / "public"
                destination.mkdir()
                (destination / "old").write_text("keep")
                self.archive(root / "archive", names, link)
                with self.assertRaises(InputError):
                    packed.install_archive(root / "archive", destination)
                self.assertEqual((destination / "old").read_text(), "keep")

    def test_corrupt_download_never_replaces_public_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = {"bucket": "udm-talewiki-snapshots", "version": "a" * 40,
                        "key": "packed/" + "a" * 40 + "/packed.tar.gz", "bytes": 1, "sha256": "b" * 64}
            (root / "manifest").write_text(json.dumps(manifest))
            destination = root / "public"
            destination.mkdir()
            (destination / "old").write_text("keep")
            with patch("external_inputs.subprocess.run") as run:
                def copy(args, **kwargs):
                    Path(args[-1]).write_bytes(b"x")
                    run.return_value.returncode = 0
                    return run.return_value
                run.side_effect = copy
                with self.assertRaises(InputError):
                    packed.fetch(root / "manifest", destination, root / "cache")
            self.assertEqual((destination / "old").read_text(), "keep")

    def test_snapshot_release_key_is_accepted_with_pinned_identity(self):
        manifest = {"bucket": "udm-talewiki-snapshots", "version": "a"*40,
                    "key": "snapshots/0.3.0/packed.tar.gz", "bytes": 1024,
                    "sha256": "b"*64,
                    "calculations": {"version": "2026-12-23", "sha256": "c"*64}}
        self.assertEqual(packed.validate_manifest(manifest), manifest)
        for key in ("snapshots/0.3.0-hotfix.1/packed.tar.gz", "packed/"+"a"*40+"/packed.tar.gz"):
            self.assertEqual(packed.validate_manifest({**manifest, "key": key})["key"], key)
        for changes in ({"key": "snapshots/latest/packed.tar.gz"},
                        {"key": "snapshots/0.3.0/talewiki-snapshot.tar.gz"},
                        {"key": "snapshots/0.3.0/../packed.tar.gz"},
                        {"key": "snapshots/00.3.0/packed.tar.gz"},
                        {"key": "snapshots/0.3.0/packed.tar.gz?generation=1"},
                        {"key": "packed/"+"d"*40+"/packed.tar.gz"},
                        {"bucket": "other-bucket"}, {"version": "main"},
                        {"sha256": "wrong"}, {"bytes": True}):
            with self.subTest(changes=changes), self.assertRaises(InputError):
                packed.validate_manifest({**manifest, **changes})

    def test_release_key_download_verifies_seven_files_and_calculation_identity(self):
        from calculation_fixture import fixture
        from release_snapshot import deterministic_archive
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            document = fixture()
            for name in packed.LEGACY_FILES:
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(name)
            (source / "calc-definitions.json").write_text(json.dumps(document))
            archive = root / "packed.tar.gz"
            deterministic_archive(source, archive)
            manifest = {"bucket": "udm-talewiki-snapshots", "version": "a"*40,
                        "key": "snapshots/0.3.0/packed.tar.gz",
                        "bytes": archive.stat().st_size,
                        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                        "calculations": {k: document[k] for k in ("version", "sha256")}}
            path = root / "manifest.json"
            destination = root / "public"
            path.write_text(json.dumps(manifest))
            def copy(args, **kwargs):
                Path(args[-1]).write_bytes(archive.read_bytes())
                from subprocess import CompletedProcess
                return CompletedProcess(args, 0)
            with patch("external_inputs.subprocess.run", side_effect=copy) as run:
                packed.fetch(path, destination, root / "cache")
            self.assertEqual(run.call_args.args[0][3],
                             "gs://udm-talewiki-snapshots/snapshots/0.3.0/packed.tar.gz")
            self.assertEqual({p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file()}, packed.FILES)
            manifest["calculations"]["sha256"] = "0"*64
            path.write_text(json.dumps(manifest))
            (destination / "keep").write_text("old public data")
            with self.assertRaises(InputError):
                packed.fetch(path, destination, root / "cache")
            self.assertEqual((destination / "keep").read_text(), "old public data")
