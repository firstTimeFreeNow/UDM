#!/usr/bin/env python3
"""Validate, plan, or apply a fixed Terraform root without publishing state/plan files."""
from __future__ import annotations

import argparse
import html
import os
from pathlib import Path
import subprocess
import tempfile

ROOTS = ("bootstrap", "udm")


class TerraformError(RuntimeError):
    pass


def run(arguments, directory, *, accepted=(0,)):
    result = subprocess.run(
        ["terraform", f"-chdir={directory}", *arguments],
        capture_output=True, text=True,
        env={**os.environ, "TF_IN_AUTOMATION": "true", "TF_INPUT": "false"})
    if result.returncode not in accepted:
        # Terraform's human diagnostics redact provider-sensitive attributes.
        print(result.stdout, end="")
        print(result.stderr, end="")
        raise TerraformError(f"terraform {arguments[0]} failed ({result.returncode})")
    return result


def summary(root, mode, result, *, changed=False):
    status = "changes" if changed else "no changes"
    print(f"Terraform {mode}: {root}: {status}", flush=True)
    destination = os.environ.get("GITHUB_STEP_SUMMARY")
    if not destination:
        return
    text = (f"## Terraform {mode}: {root}\n\n"
            f"Commit: `{os.environ.get('GITHUB_SHA', 'local')}`\n\n"
            f"Result: **{status}**\n\n")
    if mode == "plan":
        text += "Read-only speculative plan; apply replans the merged commit.\n\n"
    # Show the human plan, which masks sensitive values. Binary/JSON plans and
    # state are never uploaded as artifacts or copied into the summary.
    text += "<details><summary>Terraform output</summary>\n\n<pre>"
    text += html.escape(result.stdout[:700_000])
    text += "</pre>\n\n</details>\n"
    with open(destination, "a", encoding="utf-8") as stream:
        stream.write(text)


def execute(mode, root, repository):
    if root not in ROOTS or mode not in ("validate", "plan", "apply"):
        raise TerraformError("unsupported Terraform operation or root")
    directory = Path(repository).resolve() / "infra/terraform" / root
    if not directory.is_dir():
        raise TerraformError(f"missing Terraform root: {root}")
    run(["fmt", "-check", "-diff"], directory)
    initialization = ["init", "-input=false", "-no-color", "-lockfile=readonly"]
    if mode == "validate":
        initialization.append("-backend=false")
    run(initialization, directory)
    run(["validate", "-no-color"], directory)
    if mode == "validate":
        return
    with tempfile.TemporaryDirectory(prefix="udm-terraform-plan-") as temporary:
        saved_plan = Path(temporary) / "changes.tfplan"
        arguments = ["plan", "-input=false", "-no-color", "-detailed-exitcode",
                     f"-out={saved_plan}"]
        if mode == "plan":
            # The planner has no storage write permission, including locks.
            # PR plans are advisory; apply refreshes state and locks separately.
            arguments.append("-lock=false")
        else:
            arguments.append("-lock-timeout=300s")
        plan = run(arguments, directory, accepted=(0, 2))
        summary(root, "plan" if mode == "plan" else "apply plan", plan,
                changed=plan.returncode == 2)
        if mode == "apply" and plan.returncode == 2:
            # Never consume an artifact from a PR or run a second implicit plan.
            applied = run(["apply", "-input=false", "-no-color",
                           "-lock-timeout=300s", str(saved_plan)], directory)
            summary(root, "apply", applied, changed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("validate", "plan", "apply"))
    parser.add_argument("root", choices=ROOTS)
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        execute(args.mode, args.root, args.repository)
    except (TerraformError, OSError) as error:
        print(str(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
