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
LEGACY_FILES = frozenset(["knowledge-index.txt", "search-vocabulary.json"] +
                  [f"knowledge/bundle-{i:03}.txt" for i in range(4)])
FILES = LEGACY_FILES | {"calc-definitions.json"}
MAX_BYTES = 64 * 1024 * 1024


def read_manifest(path):
    return validate_manifest(json.loads(Path(path).read_bytes()))


def validate_manifest(manifest):
    if not isinstance(manifest, dict):
        raise InputError("invalid packed manifest")
    version = manifest.get("version", "")
    key = manifest.get("key", "")
    snapshot_version = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-hotfix\.[1-9][0-9]*)?"
    valid_key = isinstance(key, str) and (key == f"packed/{version}/packed.tar.gz" or
                re.fullmatch(r"snapshots/" + snapshot_version + r"/packed\.tar\.gz", key))
    if manifest.get("bucket") != "udm-talewiki-snapshots" or \
            not isinstance(version, str) or not re.fullmatch(r"[a-f0-9]{40}", version) or \
            not valid_key or \
            type(manifest.get("bytes")) is not int or \
            not 0 < manifest["bytes"] <= MAX_BYTES or \
            not isinstance(manifest.get("sha256"), str) or \
            not re.fullmatch(r"[a-f0-9]{64}", manifest["sha256"]):
        raise InputError("invalid packed manifest identity, size or SHA-256")
    calculations = manifest.get("calculations")
    if calculations is not None and (not isinstance(calculations, dict)
            or set(calculations) != {"version", "sha256"}
            or not isinstance(calculations["version"], str) or not calculations["version"]
            or not isinstance(calculations["sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", calculations["sha256"])):
        raise InputError("invalid packed calculation identity")
    return manifest


def install_archive(archive, destination, calculations=None):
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
            if len(names) != len(set(names)) or set(names) not in ((FILES,) if calculations is not None else (LEGACY_FILES, FILES)) or \
                    any(not m.isfile() or m.size < 0 for m in members) or \
                    sum(m.size for m in members) > MAX_BYTES:
                raise InputError("packed archive must contain the six legacy or seven calculation regular files")
            for member in members:
                target = staging / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
        if (staging / "calc-definitions.json").exists():
            from calc_definitions import validate_document
            try:
                document = json.loads((staging / "calc-definitions.json").read_text(encoding="utf-8"))
                validate_document(document)
                if calculations is not None and calculations != {k: document[k] for k in ("version", "sha256")}:
                    raise ValueError("packed calculation identity mismatch")
            except (ValueError, OSError) as exc:
                raise InputError("invalid packed calculation document") from exc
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
    install_archive(archive, destination, manifest.get("calculations"))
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
