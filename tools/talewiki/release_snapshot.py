#!/usr/bin/env python3
"""Generate immutable release archives and record successful ingest outcomes.

No DB or Gemini client here: ingestion is exclusively handled by ingest.py.
Objects are created with a generation precondition; existing objects are
verified and reused, never overwritten. Knowledge outputs stay outside Git.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ingest import fetch_snapshot, redact, IngestError
from talewiki_snapshot import load_snapshot, snapshot_fingerprint, validate_snapshot

ROOT = Path(__file__).resolve().parents[2]
BUCKET = "gs://udm-talewiki-snapshots"
VERSION = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-hotfix\.[1-9][0-9]*)?"


def release_context(tag, sha):
    if not re.fullmatch(r"snapshot/v" + VERSION, tag or ""):
        raise IngestError("expected a snapshot/v<version> release tag")
    if not re.fullmatch(r"[a-f0-9]{40}", sha or ""):
        raise IngestError("expected the exact release commit SHA")
    version = tag.removeprefix("snapshot/v")
    return {"tag": tag, "sha": sha, "dataset_version": version,
            "snapshot_url": f"{BUCKET}/snapshots/{version}/talewiki-snapshot.tar.gz"}


def cloud_copy(source, destination, create=False):
    if not create:
        return subprocess.run(["gcloud", "storage", "cp", str(source), str(destination)],
                              capture_output=True, text=True)
    # gcloud cp probes whether an absent destination is a folder using LIST.
    # Use objects.insert with the exact name instead; publisher cannot list.
    target = urllib.parse.urlsplit(str(destination))
    if target.scheme != "gs" or target.netloc != BUCKET.removeprefix("gs://") or \
            not target.path.lstrip("/") or target.query or target.fragment:
        raise IngestError("invalid immutable output object URL")
    command = ["gcs-objects-insert", str(source), str(destination)]
    auth = subprocess.run(["gcloud", "auth", "print-access-token"],
                          capture_output=True, text=True)
    if auth.returncode or not auth.stdout.strip():
        return subprocess.CompletedProcess(command, 1, "", "could not obtain upload credentials")
    token = auth.stdout.strip()
    query = urllib.parse.urlencode({"uploadType": "media", "name": target.path[1:],
                                    "ifGenerationMatch": "0"})
    request = urllib.request.Request(
        f"https://storage.googleapis.com/upload/storage/v1/b/{target.netloc}/o?{query}",
        data=Path(source).read_bytes(), method="POST",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            response.read()
        return subprocess.CompletedProcess(command, 0, "", "")
    except (urllib.error.URLError, OSError) as exc:
        return subprocess.CompletedProcess(command, 1, "", redact(str(exc), token))


def checked_manifest(directory):
    report = validate_snapshot(directory)
    if not report["ok"]:
        raise IngestError("snapshot validation failed: " + "; ".join(report["errors"][:5]))
    return json.loads((Path(directory) / "manifest.json").read_text())


def deterministic_archive(directory, archive):
    """Archive identities do not depend on filesystem mtimes or ownership."""
    with Path(archive).open("wb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0) as compressed, \
            tarfile.open(fileobj=compressed, mode="w") as bundle:
        for path in sorted(Path(directory).rglob("*")):
            if path.is_symlink():
                raise IngestError("cannot archive symbolic links")
            if path.is_file():
                data = path.read_bytes()
                member = tarfile.TarInfo(path.relative_to(directory).as_posix())
                member.size = len(data)
                member.mode = 0o644
                bundle.addfile(member, io.BytesIO(data))


def generate(work, context, input_manifest):
    from external_inputs import read_manifest
    _, manifest_hash = read_manifest(input_manifest)
    build = work / "build"
    output = build / "snapshot"
    command = [sys.executable, str(ROOT / "tools/talewiki/scripts/pipeline.py"),
               "--external-manifest", str(input_manifest),
               "--build-dir", str(build),
               "--dataset-version", context["dataset_version"]]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise IngestError("snapshot generation failed: " + result.stderr[-2000:])
    manifest = checked_manifest(output)
    check_generation_coverage(output, build / "generated" / "packed")
    if manifest.get("generation", {}).get("input_manifest_sha256") != manifest_hash:
        raise IngestError("snapshot input manifest identity differs")
    manifest["release"] = {"tag": context["tag"], "sha": context["sha"]}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False,
                                                    sort_keys=True, indent=2) + "\n")
    checked_manifest(output)
    archive = work / "talewiki-snapshot.tar.gz"
    deterministic_archive(output, archive)
    deterministic_archive(build / "generated" / "packed", work / "packed.tar.gz")
    return archive, manifest


def check_generation_coverage(snapshot, packed):
    """Migration gate: a direct converter must preserve existing entities/URLs.

    Packed is used only as a comparison oracle, never as the release input.
    Remove this gate only when the direct reader covers every source format.
    """
    from convert_packed import convert
    expected, _ = convert(packed, packed / "search-vocabulary.json")
    actual = [json.loads(line) for line in
              (snapshot / "entities.jsonl").read_text(encoding="utf-8").splitlines()]
    expected_keys = {row["stable_key"] for row in expected["entities.jsonl"]}
    actual_keys = {row["stable_key"] for row in actual}
    if expected_keys != actual_keys:
        raise IngestError(
            "direct snapshot differs from current entity/URL coverage; "
            f"missing={len(expected_keys - actual_keys)}, "
            f"extra={len(actual_keys - expected_keys)}; refusing to publish")
    from compare_snapshots import compare_records
    _, actual_records = load_snapshot(snapshot)
    comparison = compare_records(expected, actual_records, json.loads(
        (ROOT / "tools/talewiki/eval/questions.json").read_text(encoding="utf-8")))
    (Path(snapshot).parent / "migration-comparison.json").write_text(
        json.dumps(comparison, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8")
    if not comparison["ok"]:
        raise IngestError("direct snapshot migration regression; see migration-comparison.json; refusing to publish")


def prepare(tag, sha, work, input_manifest):
    context = release_context(tag, sha)
    archive, manifest = generate(work, context, input_manifest)
    uploaded = cloud_copy(archive, context["snapshot_url"], create=True)
    if uploaded.returncode:
        # Handles retried runs and a lost upload acknowledgement. A missing
        # object or insufficient IAM fails here, before any DB/API operation.
        with tempfile.TemporaryDirectory() as tmp:
            previous = fetch_snapshot(context["snapshot_url"], Path(tmp))
            old = checked_manifest(previous)
            if old.get("release") != manifest["release"] or \
                    old.get("generation") != manifest.get("generation") or \
                    old.get("dataset_version") != context["dataset_version"] or \
                    snapshot_fingerprint(old) != snapshot_fingerprint(manifest):
                raise IngestError("existing release archive differs; refusing to overwrite")
    packed = work / "packed.tar.gz"
    packed_url = f"{BUCKET}/snapshots/{context['dataset_version']}/packed.tar.gz"
    immutable_file(packed, packed_url, work / "existing-packed.tar.gz")
    # Preserve the exact input specification alongside the output, so pruning
    # does not need to check out historical commits to resolve shared inputs.
    immutable_file(Path(input_manifest),
                   f"{BUCKET}/snapshots/{context['dataset_version']}/inputs.json",
                   work / "existing-inputs.json")
    return {**context, "content_hash": snapshot_fingerprint(manifest),
            "counts": manifest["counts"]}


def immutable_file(source, destination, existing):
    if cloud_copy(source, destination, create=True).returncode:
        if cloud_copy(destination, existing).returncode or \
                hashlib.sha256(Path(source).read_bytes()).digest() != \
                hashlib.sha256(Path(existing).read_bytes()).digest():
            raise IngestError(f"existing object differs or cannot be read: {destination}")


def packed_manifest(work, context):
    """Describe the exact immutable archive using the existing Git pin schema."""
    from packed_artifact import install_archive, validate_manifest
    snapshot = checked_manifest(work / "build/snapshot")
    if snapshot.get("dataset_version") != context["dataset_version"] or \
            snapshot.get("release") != {"tag": context["tag"], "sha": context["sha"]}:
        raise IngestError("packed source does not match the snapshot release")
    archive = work / "packed.tar.gz"
    manifest = {"bucket": BUCKET.removeprefix("gs://"),
                "key": f"snapshots/{context['dataset_version']}/packed.tar.gz",
                "version": context["sha"], "bytes": archive.stat().st_size,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    if snapshot.get("calculations") is not None:
        manifest["calculations"] = snapshot["calculations"]
    validate_manifest(manifest)
    with tempfile.TemporaryDirectory() as tmp:
        destination = Path(tmp) / "packed"
        install_archive(archive, destination, manifest.get("calculations"))
        if (destination / "calc-definitions.json").exists() != ("calculations" in manifest):
            raise IngestError("packed and snapshot calculation identities are not paired")
    return manifest


def record(tag, sha, result_file, work):
    context = release_context(tag, sha)
    result = json.loads(Path(result_file).read_text())
    if result.get("ok") is not True or result.get("dry_run") is not False or \
            result.get("dataset_version") != context["dataset_version"] or \
            not result.get("active_dataset_version") or not result.get("content_hash") or \
            not result.get("active_snapshot_url") or not result.get("embedding_model"):
        raise IngestError("no successful matching ingest result; refusing to record a release")
    metadata = packed_manifest(work, context)
    record = {**context, "outcome": "unchanged" if result.get("skipped") else "applied",
              "active_dataset_version": result["active_dataset_version"],
              "active_snapshot_url": result["active_snapshot_url"],
              "content_hash": result["content_hash"],
              "embedding_model": result["embedding_model"]}
    path = work / "release.json"
    path.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    destination = f"{BUCKET}/snapshots/{context['dataset_version']}/release.json"
    if cloud_copy(path, destination, create=True).returncode:
        existing = work / "existing-release.json"
        if cloud_copy(destination, existing).returncode:
            raise IngestError("could not create or verify the release receipt")
        previous = json.loads(existing.read_text())
        for key in ("tag", "sha", "snapshot_url", "content_hash"):
            if previous.get(key) != record[key]:
                raise IngestError("existing release receipt differs; refusing to overwrite")
    # Emit metadata only after a successful ingest receipt has been verified.
    # The caller attaches it in a separate job with GitHub write permission;
    # this GCP publisher job retains contents: read.
    (work / "packed-manifest.json").write_text(
        json.dumps(metadata, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("packed_manifest=" + json.dumps(metadata, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as output:
            output.write(f"## {tag}\n\n- Commit: `{sha}`\n- Archive: `{context['snapshot_url']}`\n"
                         f"- Outcome: {record['outcome']}\n- Active: `{record['active_dataset_version']}`\n"
                         f"- Receipt (first successful run): `{destination}`\n")
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "record"])
    parser.add_argument("--release-tag", required=True)
    parser.add_argument("--release-sha", required=True)
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--input-manifest", type=Path,
                        default=ROOT / "tools/talewiki/data/external-manifest.json")
    parser.add_argument("--result-file")
    args = parser.parse_args(argv)
    work = Path(args.workdir)
    work.mkdir(parents=True, exist_ok=True)
    try:
        if args.command == "prepare":
            result = prepare(args.release_tag, args.release_sha, work, args.input_manifest)
        else:
            if not args.result_file:
                raise IngestError("record requires --result-file")
            result = record(args.release_tag, args.release_sha, args.result_file, work)
    except (IngestError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": redact(str(exc))}), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
