#!/usr/bin/env python3
"""Prepare a new, local-state copy for the one-time reviewed bootstrap plan."""
import argparse
from pathlib import Path
import re


def prepare(repository, destination):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    source = Path(repository) / "infra/terraform/bootstrap"
    for path in [*source.glob("*.tf"), source / ".terraform.lock.hcl"]:
        content = path.read_text()
        if path.name == "versions.tf":
            content, count = re.subn(r'\n  backend "gcs" \{[^}]+\}\n', "\n", content)
            if count != 1:
                raise ValueError("expected exactly one bootstrap GCS backend")
        (destination / path.name).write_text(content)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(prepare(Path(__file__).resolve().parents[2], args.destination))
