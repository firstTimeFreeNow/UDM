#!/usr/bin/env python3
"""Generate immutable release archives and record successful ingest outcomes.

No DB or Gemini client here: ingestion is exclusively handled by ingest.py.
Objects are created with a generation precondition; existing objects are
verified and reused, never overwritten. Knowledge outputs stay outside Git.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from ingest import fetch_snapshot, redact, IngestError
from talewiki_snapshot import snapshot_fingerprint, validate_snapshot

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
    args = ["gcloud", "storage", "cp"]
    if create:
        args.append("--if-generation-match=0")
    return subprocess.run([*args, str(source), str(destination)],
                          capture_output=True, text=True)


def checked_manifest(directory):
    report = validate_snapshot(directory)
    if not report["ok"]:
        raise IngestError("snapshot validation failed: " + "; ".join(report["errors"][:5]))
    return json.loads((Path(directory) / "manifest.json").read_text())


def generate(work, context, data_dir):
    output = work / "snapshot"
    # Reuse the repository converter, including vocabulary support when present.
    command = [sys.executable, str(ROOT / "tools/talewiki/convert_packed.py"),
               "--data-dir", str(data_dir), "--out", str(output),
               "--dataset-version", context["dataset_version"], "--force"]
    vocabulary = Path(data_dir) / "search-vocabulary.json"
    if vocabulary.exists():
        command.extend(["--vocabulary", str(vocabulary)])
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise IngestError("snapshot conversion failed: " + result.stderr[-1000:])
    manifest = checked_manifest(output)
    manifest["release"] = {"tag": context["tag"], "sha": context["sha"]}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False,
                                                    sort_keys=True, indent=2) + "\n")
    checked_manifest(output)
    archive = work / "talewiki-snapshot.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        for path in sorted(output.iterdir()):
            bundle.add(path, arcname=path.name)
    return archive, manifest


def prepare(tag, sha, work, data_dir):
    context = release_context(tag, sha)
    archive, manifest = generate(work, context, data_dir)
    uploaded = cloud_copy(archive, context["snapshot_url"], create=True)
    if uploaded.returncode:
        # Handles retried runs and a lost upload acknowledgement. A missing
        # object or insufficient IAM fails here, before any DB/API operation.
        with tempfile.TemporaryDirectory() as tmp:
            previous = fetch_snapshot(context["snapshot_url"], Path(tmp))
            old = checked_manifest(previous)
            if old.get("release") != manifest["release"] or \
                    old.get("dataset_version") != context["dataset_version"] or \
                    snapshot_fingerprint(old) != snapshot_fingerprint(manifest):
                raise IngestError("existing release archive differs; refusing to overwrite")
    return {**context, "content_hash": snapshot_fingerprint(manifest),
            "counts": manifest["counts"]}


def record(tag, sha, result_file, work):
    context = release_context(tag, sha)
    result = json.loads(Path(result_file).read_text())
    if result.get("ok") is not True or result.get("dry_run") is not False or \
            result.get("dataset_version") != context["dataset_version"] or \
            not result.get("active_dataset_version") or not result.get("content_hash") or \
            not result.get("active_snapshot_url") or not result.get("embedding_model"):
        raise IngestError("no successful matching ingest result; refusing to record a release")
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
    parser.add_argument("--data-dir", default=str(ROOT / "apps/web/public/talewiki-data"))
    parser.add_argument("--result-file")
    args = parser.parse_args(argv)
    work = Path(args.workdir)
    work.mkdir(parents=True, exist_ok=True)
    try:
        if args.command == "prepare":
            result = prepare(args.release_tag, args.release_sha, work, Path(args.data_dir))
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
