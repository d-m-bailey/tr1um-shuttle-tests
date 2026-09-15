#!/usr/bin/env python3
"""Copy GDSII drawing files named by submission manifests into gds/base."""

from __future__ import annotations

from input_selection import add_input_arguments, selected_input, gds_inputs, protect_inputs, aliases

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
    """Copy a project tree, one manifest, or one GDS; return the copy count."""
    selected = Path(project_root).resolve()
    if not selected.is_dir() and not selected.is_file():
        raise FileNotFoundError(f'Input not found: {selected}')
    if selected.is_file() and selected.suffix.lower() not in ('.gds', '.json'):
        raise ValueError(f'Expected a manifest JSON or GDS: {selected}')
    project_root = selected if selected.is_dir() else selected.parent
    destination = (destination or project_root / "gds" / "base").resolve()
    copies: dict[Path, Path] = {}
    if selected.is_file() and selected.suffix.lower() == '.gds':
        copies[destination / selected.parent.name / selected.name] = selected
        manifests = []
    else:
        manifests = [selected] if selected.is_file() else sorted(project_root.rglob(MANIFEST_NAME))

    for manifest_path in manifests:
        if selected.is_dir() and destination in manifest_path.parents:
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

            target = destination / manifest_path.parent.name / Path(name).name

            if not source.is_file():
                raise FileNotFoundError(f"Drawing file not found: {source}")

            previous_source = copies.get(target)
            if previous_source is not None and previous_source != source:
                raise ValueError(
                    f"Destination collision for {target}: "
                    f"{previous_source} and {source}"
                )

            copies[target] = source

    protect_inputs(copies.keys(), [*copies.values(), *manifests])
    destination.mkdir(parents=True, exist_ok=True)
    for target, source in copies.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        print(f"Copied {source} -> {target}")

    return len(copies)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Copy gdsiiDrawingFiles from manifest.json files into gds/base."
    )
    add_input_arguments(parser, positional='project_root')
    parser.add_argument(
        "--destination",
        type=Path,
        help="Destination directory (default: PROJECT_ROOT/gds/base)",
    )
    args = parser.parse_args()
    args.project_root = selected_input(parser, args, Path.cwd(), positional='project_root')
    return args


def main() -> None:
    args = parse_args()
    copied = copy_drawing_files(args.project_root, args.destination)
    print(f"Copied {copied} drawing file(s).")


if __name__ == "__main__":
    main()