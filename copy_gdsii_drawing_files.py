#!/usr/bin/env python3
"""Copy GDSII drawing files named by submission manifests into gds/base."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any


MANIFEST_NAME = "manifest.json"
FIELD_NAME = "gdsiiDrawingFiles"


def drawing_file_names(value: Any, manifest_path: Path) -> list[str]:
    """Return normalized drawing file names from a manifest value."""
    values = value if isinstance(value, list) else [value]
    names = []

    for item in values:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                f"{manifest_path}: {FIELD_NAME} must contain file name strings"
            )
        names.append(item.strip())

    return names


def copy_drawing_files(project_root: Path, destination: Path | None = None) -> int:
    """Copy all manifest-referenced drawing files and return the copy count."""
    project_root = project_root.resolve()
    destination = (destination or project_root / "gds" / "base").resolve()
    copies: dict[Path, Path] = {}

    for manifest_path in sorted(project_root.rglob(MANIFEST_NAME)):
        if destination in manifest_path.parents:
            continue

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {manifest_path}: {exc}") from exc

        if not isinstance(manifest, dict):
            raise ValueError(f"Manifest must contain a JSON object: {manifest_path}")

        if FIELD_NAME not in manifest or manifest[FIELD_NAME] in (None, "", []):
            continue

        for name in drawing_file_names(manifest[FIELD_NAME], manifest_path):
            source_path = Path(name)
            if source_path.is_absolute():
                raise ValueError(
                    f"Drawing file path must be relative: {manifest_path}: {name}"
                )

            source = (manifest_path.parent / source_path).resolve()
            if project_root not in source.parents:
                raise ValueError(
                    f"Drawing file path escapes project root: {manifest_path}: {name}"
                )

            target = destination / Path(name).name

            if not source.is_file():
                raise FileNotFoundError(f"Drawing file not found: {source}")

            previous_source = copies.get(target)
            if previous_source is not None and previous_source != source:
                raise ValueError(
                    f"Destination collision for {target}: "
                    f"{previous_source} and {source}"
                )

            copies[target] = source

    destination.mkdir(parents=True, exist_ok=True)
    for target, source in copies.items():
        shutil.copy2(source, target)
        print(f"Copied {source} -> {target}")

    return len(copies)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Copy gdsiiDrawingFiles from manifest.json files into gds/base."
    )
    parser.add_argument(
        "project_root",
        nargs="?",
        type=Path,
        default=Path.cwd(),
        help="Project directory to scan (default: current directory)",
    )
    parser.add_argument(
        "--destination",
        type=Path,
        help="Destination directory (default: PROJECT_ROOT/gds/base)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    copied = copy_drawing_files(args.project_root, args.destination)
    print(f"Copied {copied} drawing file(s).")


if __name__ == "__main__":
    main()