#!/usr/bin/env python3
"""Regenerate the packed TaleWiki knowledge data in one command.

The knowledge-view sources live outside this repository (they are generated
from the Tale Wiki crawl), so this script takes their directory explicitly
and runs the whole chain that used to be manual:

  1. build_single_file_viewer.py  regenerate knowledge views (all apply_*
                                   steps run inside it, idempotently)
  2. verify_all_views.py          fail on broken internal links, empty
                                   sections, bad JSON, title suffixes,
                                   missing cross-link endpoints
  3. pack_knowledge_rag.py        pack views into knowledge-index.txt and
                                   knowledge/bundle-*.txt (gzip+base64)
  4. copy packed files plus search-vocabulary.json into --output-dir
     (a stale bundle beyond the generated count is overwritten with an
     empty-pages bundle, because snapshot pushes cannot delete files and
     a stale bundle would resurrect old bodies during conversion)
  5. convert_packed.py + validate_snapshot.py
                                   convert the packed output to a snapshot
                                   and fail unless validation reports ok

Usage (from the repository root):

  python3 tools/talewiki/regenerate_packed.py \
      --knowledge-dir ~/workspace/talewiki/knowledge

Options:
  --output-dir DIR    packed output (default:
                      apps/web/public/talewiki-data)
  --snapshot-out DIR  snapshot check output (default:
                      /tmp/talewiki-snapshot-check)
  --skip-build        skip step 1 when views are already regenerated
  --skip-snapshot     skip step 5 (packed files only)

Prints a JSON summary (view count by type, vocabulary count, snapshot
entity/alias/relation/chunk counts, validation result) and exits nonzero
on any failed check. Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd, cwd=None):
    print(f"+ {' '.join(str(c) for c in cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout, end="" if proc.stdout.endswith("\n") else "\n")
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)
        raise SystemExit(f"command failed ({proc.returncode}): {cmd}")
    return proc.stdout


def last_json(text):
    """Parse the last top-level JSON object printed by a step."""
    start = text.rfind("\n{")
    candidate = text[start + 1:] if start >= 0 else text
    return json.loads(candidate)


def empty_bundle_text():
    raw = json.dumps({"pages": {}}, separators=(",", ":")).encode()
    return base64.b64encode(gzip.compress(raw, 9)).decode("ascii")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--knowledge-dir", required=True,
                        help="knowledge-view source directory "
                             "(contains build_single_file_viewer.py, "
                             "verify_all_views.py, pack_knowledge_rag.py, "
                             "views/search-vocabulary.json)")
    parser.add_argument("--output-dir",
                        default="apps/web/public/talewiki-data",
                        help="packed output directory")
    parser.add_argument("--snapshot-out",
                        default="/tmp/talewiki-snapshot-check",
                        help="snapshot conversion check output directory")
    parser.add_argument("--skip-build", action="store_true",
                        help="skip knowledge-view regeneration")
    parser.add_argument("--skip-snapshot", action="store_true",
                        help="skip snapshot conversion/validation")
    args = parser.parse_args(argv)

    knowledge = Path(args.knowledge_dir).expanduser().resolve()
    output = Path(args.output_dir).expanduser().resolve()
    tools = Path(__file__).resolve().parent
    for name in ("build_single_file_viewer.py", "verify_all_views.py",
                 "pack_knowledge_rag.py", "views/search-vocabulary.json"):
        if not (knowledge / name).exists():
            raise SystemExit(f"missing {knowledge / name}")

    if not args.skip_build:
        run([sys.executable, "build_single_file_viewer.py"], cwd=knowledge)

    verify = last_json(run([sys.executable, "verify_all_views.py"],
                           cwd=knowledge))
    failures = {
        key: verify.get(key)
        for key in ("brokenLinkCount", "emptySectionCount",
                    "titleSuffixCount", "crossLinkMissingEndpoints")
        if verify.get(key)
    }
    if verify.get("jsonBad"):
        failures["jsonBad"] = verify["jsonBad"]
    if not verify.get("indexViewerOk"):
        failures["indexViewerOk"] = verify.get("indexViewerOk")
    if failures:
        raise SystemExit(f"view verification failed: {failures}")

    run([sys.executable, "pack_knowledge_rag.py"], cwd=knowledge)
    packed_src = knowledge.parent / "generated" / "packed"
    bundles = sorted((packed_src / "knowledge").glob("bundle-*.txt"))
    if not bundles or not (packed_src / "knowledge-index.txt").exists():
        raise SystemExit(f"packed output not found under {packed_src}")

    (output / "knowledge").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(packed_src / "knowledge-index.txt",
                    output / "knowledge-index.txt")
    for bundle in bundles:
        shutil.copyfile(bundle, output / "knowledge" / bundle.name)
    # Neutralize stale bundles the new pack no longer produces; a leftover
    # bundle would be read by convert_packed.py and resurrect old bodies.
    generated = {b.name for b in bundles}
    neutralized = []
    for stale in sorted((output / "knowledge").glob("bundle-*.txt")):
        if stale.name not in generated:
            stale.write_text(empty_bundle_text())
            neutralized.append(stale.name)
    shutil.copyfile(knowledge / "views" / "search-vocabulary.json",
                    output / "search-vocabulary.json")

    vocabulary = json.loads(
        (output / "search-vocabulary.json").read_text(encoding="utf-8"))
    vocab_entries = vocabulary.get("entries") or vocabulary.get("vocabulary") or []
    summary = {
        "views": verify.get("viewTotalActual"),
        "viewsByType": verify.get("viewCountsActual"),
        "internalLinksChecked": verify.get("internalLinksChecked"),
        "brokenLinkCount": verify.get("brokenLinkCount"),
        "emptySectionCount": verify.get("emptySectionCount"),
        "vocabulary": len(vocab_entries),
        "bundles": [b.name for b in bundles],
        "neutralizedStaleBundles": neutralized,
        "outputDir": str(output),
    }

    if not args.skip_snapshot:
        snapshot = Path(args.snapshot_out).expanduser().resolve()
        run([sys.executable, str(tools / "convert_packed.py"),
             "--data-dir", str(output),
             "--vocabulary", str(output / "search-vocabulary.json"),
             "--out", str(snapshot), "--force"])
        report = last_json(run([sys.executable,
                                str(tools / "validate_snapshot.py"),
                                str(snapshot)]))
        if not report.get("ok"):
            raise SystemExit(f"snapshot validation failed: {report}")
        counts = {}
        for name in ("entities", "views", "aliases", "relations",
                     "chunks", "sources", "vocabulary"):
            path = snapshot / f"{name}.jsonl"
            if path.exists():
                counts[name] = sum(1 for line in
                                   path.read_text(encoding="utf-8").splitlines()
                                   if line.strip())
        summary["snapshot"] = {"counts": counts, "valid": True,
                               "warnings": report.get("warnings", [])}

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
