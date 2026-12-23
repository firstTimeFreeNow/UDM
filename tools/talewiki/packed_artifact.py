#!/usr/bin/env python3
"""Fetch pinned packed data and install it only after full verification."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

from external_inputs import InputError, fetch_object

ROOT = Path(__file__).resolve().parents[2]
FILES = frozenset(["knowledge-index.txt", "search-vocabulary.json"] +
                  [f"knowledge/bundle-{i:03}.txt" for i in range(4)])
MAX_BYTES = 64 * 1024 * 1024


def read_manifest(path):
    manifest = json.loads(Path(path).read_bytes())
    version = manifest.get("version", "")
    if manifest.get("bucket") != "udm-talewiki-snapshots" or \
            not re.fullmatch(r"[a-f0-9]{40}", version) or \
            manifest.get("key") != f"packed/{version}/packed.tar.gz" or \
            type(manifest.get("bytes")) is not int or \
            not 0 < manifest["bytes"] <= MAX_BYTES or \
            not re.fullmatch(r"[a-f0-9]{64}", manifest.get("sha256", "")):
        raise InputError("invalid packed manifest identity, size or SHA-256")
    return manifest


def install_archive(archive, destination):
    destination = Path(destination)
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise InputError("packed destination must be a directory, not a symlink")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".talewiki-packed-", dir=destination.parent) as tmp:
        staging = Path(tmp) / "verified"
        staging.mkdir()
        with tarfile.open(archive, "r:gz") as bundle:
            members = bundle.getmembers()
            names = [m.name for m in members]
            if len(names) != len(FILES) or set(names) != FILES or \
                    any(not m.isfile() or m.size < 0 for m in members) or \
                    sum(m.size for m in members) > MAX_BYTES:
                raise InputError("packed archive must contain exactly the six expected regular files")
            for member in members:
                target = staging / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
        # Keep the previous directory intact until every file has been checked.
        previous = Path(tmp) / "previous"
        if destination.exists():
            destination.replace(previous)
        try:
            staging.replace(destination)
        except OSError:
            if previous.exists():
                previous.replace(destination)
            raise


def fetch(manifest_path, destination, cache):
    manifest = read_manifest(manifest_path)
    archive = fetch_object(manifest["bucket"], manifest, cache)
    install_archive(archive, destination)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "tools/talewiki/data/packed-manifest.json")
    parser.add_argument("--destination", type=Path, default=ROOT / "apps/web/public/talewiki-data")
    parser.add_argument("--cache", type=Path, default=ROOT / "tools/talewiki/build/packed-cache")
    args = parser.parse_args()
    manifest = fetch(args.manifest, args.destination, args.cache)
    print(f"Verified packed {manifest['version']} ({manifest['bytes']} bytes)")


if __name__ == "__main__":
    main()
