"""Fetch immutable generation inputs, verify them, and stage outside Git.

No uploads, application credentials, or live crawling are used here. The raw
manifest bytes are the provenance identity; the commit pins the small inputs.
"""
from __future__ import annotations

import hashlib
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from datetime import date


class InputError(ValueError):
    pass


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            value.update(chunk)
    return value.hexdigest()


def relative_path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise InputError(f"invalid relative path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in ("", ".", "..") for p in value.split("/")):
        raise InputError(f"invalid relative path: {value!r}")
    return path


def read_manifest(path):
    raw = Path(path).read_bytes()
    manifest = json.loads(raw)
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]+", manifest.get("bucket", "")):
        raise InputError("manifest requires a GCS bucket name")
    reference = manifest.get("reference_date", "")
    try:
        if date.fromisoformat(reference).isoformat() != reference:
            raise ValueError()
    except (ValueError, TypeError):
        raise InputError("manifest requires reference_date (YYYY-MM-DD)")
    objects = manifest.get("objects")
    if not isinstance(objects, list) or not objects:
        raise InputError("manifest requires input objects")
    keys, targets = set(), set()
    roles = {"crawl-source": 0, "seed": 0, "dataset": 0}
    for obj in objects:
        key = str(relative_path(obj.get("key")))
        role = obj.get("role")
        if key in keys or role not in roles:
            raise InputError(f"duplicate key or invalid input role: {key}")
        keys.add(key)
        roles[role] += 1
        if not isinstance(obj.get("version"), str) or not obj["version"]:
            raise InputError(f"missing object version: {key}")
        if type(obj.get("bytes")) is not int or obj["bytes"] <= 0:
            raise InputError(f"invalid byte count: {key}")
        if not re.fullmatch(r"[a-f0-9]{64}", obj.get("sha256", "")):
            raise InputError(f"invalid sha256: {key}")
        if role == "dataset":
            parts = PurePosixPath(key).parts
            if len(parts) < 4 or parts[:3] != ("datasets", obj["version"], "data"):
                raise InputError(f"expected datasets/<version>/data/<path>: {key}")
            target = str(PurePosixPath(*parts[3:]))
            if target in targets:
                raise InputError(f"duplicate dataset target: {target}")
            targets.add(target)
        elif role == "crawl-source" and not key.startswith("crawl/"):
            raise InputError(f"expected crawl/ key: {key}")
        elif role == "seed" and not key.startswith("seeds/"):
            raise InputError(f"expected seeds/ key: {key}")
    if roles["crawl-source"] != 1 or roles["seed"] != 1:
        raise InputError("migration generation requires one crawl-source and one seed")
    dataset_versions = {o["version"] for o in objects if o["role"] == "dataset"}
    if len(dataset_versions) > 1:
        raise InputError("dataset objects must belong to one input version")
    return manifest, hashlib.sha256(raw).hexdigest()


def verify_object(path, obj):
    actual_bytes = Path(path).stat().st_size
    actual_digest = digest(path)
    if actual_bytes != obj["bytes"] or actual_digest != obj["sha256"]:
        raise InputError(
            f"input mismatch: {obj['key']}; bytes expected={obj['bytes']} "
            f"actual={actual_bytes}; sha256 expected={obj['sha256']} actual={actual_digest}")


def fetch_object(bucket, obj, cache):
    """Use only verified cached bytes; bounded retries never use stale inputs."""
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    destination = cache / obj["sha256"]
    if destination.exists():
        verify_object(destination, obj)
        return destination
    temporary = cache / (obj["sha256"] + ".partial")
    try:
        for _ in range(3):
            temporary.unlink(missing_ok=True)
            result = subprocess.run(
                ["gcloud", "storage", "cp", f"gs://{bucket}/{obj['key']}", str(temporary)],
                capture_output=True, text=True)
            if result.returncode == 0:
                verify_object(temporary, obj)
                temporary.replace(destination)
                return destination
        raise InputError(f"could not fetch input after 3 attempts: {obj['key']}")
    finally:
        temporary.unlink(missing_ok=True)


def unpack_seed(archive, destination):
    """The seed contains only knowledge/ and generated/, never links/devices."""
    destination = Path(destination)
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        names = set()
        for member in members:
            path = relative_path(member.name.rstrip("/"))
            if path.parts[0] not in ("knowledge", "generated") or \
                    not (member.isfile() or member.isdir()) or str(path) in names:
                raise InputError(f"invalid seed member: {member.name}")
            names.add(str(path))
        for member in members:
            path = PurePosixPath(member.name)
            # Match the existing --seed-knowledge contract exactly. Developer
            # notes/scripts in the donated work area must not become inputs.
            if path.parts[0] == "knowledge" and len(path.parts) > 1 and \
                    path.parts[1] != "views" and \
                    not (len(path.parts) == 2 and
                         ("-skill-view." in path.name or path.name.endswith("-skill.json"))):
                continue
            if path.parts[:2] == ("generated", "packed"):
                continue
            target = destination / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    if not (destination / "knowledge/views").is_dir() or \
            not (destination / "generated/index.json").is_file():
        raise InputError("seed requires knowledge/views/ and generated/index.json")


def unpack_crawl(archive, destination):
    destination = Path(destination)
    with zipfile.ZipFile(archive) as bundle:
        names = set()
        for member in bundle.infolist():
            name = member.filename
            # Some zip writers store UTF-8 names without the UTF-8 flag. Python
            # then decodes these bytes as CP437. Recover only valid UTF-8 bytes.
            if not member.flag_bits & 0x800:
                try:
                    name = name.encode("cp437").decode("utf-8")
                except UnicodeError:
                    pass
            relative_path(name.rstrip("/"))
            if name.rstrip("/") in names:
                raise InputError(f"duplicate archive member: {name}")
            names.add(name.rstrip("/"))
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise InputError(f"crawl contains a symbolic link: {member.filename}")
            target = destination / name
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)


def stage_inputs(manifest_path, repository_data, work, cache):
    work = Path(work).resolve()
    repository_data = Path(repository_data).resolve()
    if work.is_relative_to(repository_data) or repository_data.is_relative_to(work):
        raise InputError("generation area must not overlap repository data")
    manifest, manifest_hash = read_manifest(manifest_path)
    # Fetch and verify every input before constructing the new generation area.
    fetched = [(obj, fetch_object(manifest["bucket"], obj, cache))
               for obj in manifest["objects"]]
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    for name in ("data", "knowledge", "generated", "crawl", "snapshot"):
        target = work / name
        if target.exists():
            shutil.rmtree(target)
    shutil.copytree(repository_data, work / "data")
    for obj, local in fetched:
        if obj["role"] == "dataset":
            target = work / "data" / Path(*PurePosixPath(obj["key"]).parts[3:])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(local, target)
        elif obj["role"] == "seed":
            unpack_seed(local, work)
        else:
            unpack_crawl(local, work / "crawl")
    return {"input_manifest_sha256": manifest_hash,
            "reference_date": manifest["reference_date"]}


def publish_inputs(manifest_path, cache):
    """Explicit migration/update operation; generation never calls this."""
    manifest, _ = read_manifest(manifest_path)
    for obj in manifest["objects"]:
        verify_object(Path(cache) / obj["sha256"], obj)
    for obj in manifest["objects"]:
        local = Path(cache) / obj["sha256"]
        result = subprocess.run([
            "gcloud", "storage", "cp", "--if-generation-match=0", str(local),
            f"gs://{manifest['bucket']}/{obj['key']}"], capture_output=True, text=True)
        if result.returncode:
            # An existing object is reusable only after downloading and
            # verifying it. Permission and network failures also fail closed.
            with tempfile.TemporaryDirectory(prefix="talewiki-verify-existing-") as temporary:
                fetch_object(manifest["bucket"], obj, temporary)
        print(json.dumps({"verified_upload": obj["key"], "bytes": obj["bytes"]}), flush=True)


def verify_remote(manifest_path):
    """A fresh temporary cache proves remote availability, not local presence."""
    manifest, _ = read_manifest(manifest_path)
    with tempfile.TemporaryDirectory(prefix="talewiki-remote-inputs-") as temporary:
        for obj in manifest["objects"]:
            fetch_object(manifest["bucket"], obj, temporary)
            print(json.dumps({"verified_remote": obj["key"]}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("publish", "verify-remote"))
    parser.add_argument("--manifest", type=Path,
                        default=Path(__file__).resolve().parent / "data/external-manifest.json")
    parser.add_argument("--cache", type=Path,
                        default=Path(__file__).resolve().parent / "build/external")
    args = parser.parse_args()
    if args.command == "publish":
        publish_inputs(args.manifest, args.cache)
    else:
        verify_remote(args.manifest)


if __name__ == "__main__":
    main()
