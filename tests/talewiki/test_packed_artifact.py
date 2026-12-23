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
