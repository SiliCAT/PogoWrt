#!/usr/bin/env python3
"""Resolve an explicit ImageBuilder Artifact into download coordinates."""
import argparse
import json
from pathlib import Path
import re
import sys


def resolve(artifact_id, metadata):
    if not re.fullmatch(r"[1-9][0-9]*", artifact_id):
        raise ValueError("Expected one numeric ImageBuilder Artifact ID")
    if not isinstance(metadata, dict) or str(metadata.get("id")) != artifact_id:
        raise ValueError("Artifact metadata does not match requested ID")
    if metadata.get("expired") is not False:
        raise ValueError("Artifact is expired or expiration status is unavailable")
    name = metadata.get("name")
    match = re.fullmatch(r"pogov4-imagebuilder-([1-9][0-9]*)-([1-9][0-9]*)\.tar\.zst", name or "") if isinstance(name, str) else None
    if not match:
        raise ValueError("Selected Artifact is not a PogoWrt ImageBuilder archive")
    run = metadata.get("workflow_run")
    if not isinstance(run, dict) or str(run.get("id")) != match[1]:
        raise ValueError("Artifact filename and source workflow Run ID disagree")
    return {"run_id": match[1], "attempt": match[2], "name": name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-id", required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    args = parser.parse_args()
    try:
        resolved = resolve(args.artifact_id, json.loads(args.metadata.read_text()))
    except (OSError, ValueError) as error:
        print(f"Cannot resolve ImageBuilder input: {error}", file=sys.stderr)
        return 2
    for key, value in resolved.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
