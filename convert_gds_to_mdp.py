#!/usr/bin/env python3
"""Convert fixed GDS files to IP62 MDP mask-data GDS files."""

from __future__ import annotations

from input_selection import add_input_arguments, selected_input, gds_inputs, protect_inputs, aliases

import argparse
import os
from pathlib import Path
import subprocess
import sys


DEFAULT_INPUT_DIR = Path.cwd() / "gds" / "fix"
DEFAULT_OUTPUT_DIR = Path.cwd() / "gds" / "mdp"
CONVERTER_RELATIVE_PATH = Path("Tools") / "MDP_TR-1um_to_IP62.py"
RULE_RELATIVE_PATH = (
    Path("libs.tech") / "klayout" / "tech" / "drc" / "run_mdp.drc"
)


def pdk_path(relative_path: Path) -> Path:
    """Resolve a default PDK file path from the PDK_ROOT environment variable."""
    pdk_root = os.environ.get("PDK_ROOT")
    if not pdk_root:
        raise EnvironmentError(
            "PDK_ROOT is required when --converter or --rule is not supplied"
        )
    return Path(pdk_root) / relative_path


def converted_path(gds_path: Path, output_dir: Path) -> Path:
    """Return the MDP output path for one input GDS file."""
    return output_dir / gds_path.parent.name / gds_path.with_suffix(".mdp.gds").name


def convert_gds_files(
    input_dir: Path,
    output_dir: Path,
    converter: Path | None = None,
    rule: Path | None = None,
) -> int:
    """Convert a GDS file or directory and return the number processed."""
    input_dir = input_dir.resolve()
    output_dir = output_dir.resolve()
    converter = (converter or pdk_path(CONVERTER_RELATIVE_PATH)).resolve()
    rule = (rule or pdk_path(RULE_RELATIVE_PATH)).resolve()

    gds_files = gds_inputs(input_dir)
    if not converter.is_file():
        raise FileNotFoundError(f"MDP converter not found: {converter}")
    if not rule.is_file():
        raise FileNotFoundError(f"MDP rule file not found: {rule}")

    conversions = [(gds_path, converted_path(gds_path, output_dir)) for gds_path in gds_files]

    protect_inputs([out for _, out in conversions], gds_files)
    output_dir.mkdir(parents=True, exist_ok=True)
    for input_gds, output_gds in conversions:
        output_gds.parent.mkdir(parents=True, exist_ok=True)
        top = input_gds.stem
        command = [
            sys.executable,
            str(converter),
            "--top",
            top,
            str(rule),
            str(input_gds),
            str(output_gds),
        ]
        print(f"Converting: {input_gds.name} -> {output_gds.name}")
        subprocess.run(command, check=True)

    print(f"Converted {len(conversions)} GDS file(s).")
    return len(conversions)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert GDS files from gds/fix to MDP files in gds/mdp."
    )
    add_input_arguments(parser, legacy=('--input-dir',))
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for converted GDS files (default: ./gds/mdp)",
    )
    parser.add_argument(
        "--converter",
        type=Path,
        help="MDP converter path (default: $PDK_ROOT/Tools/MDP_TR-1um_to_IP62.py)",
    )
    parser.add_argument(
        "--rule",
        type=Path,
        help="MDP rule path (default: $PDK_ROOT/libs.tech/klayout/tech/drc/run_mdp.drc)",
    )
    args = parser.parse_args()
    args.input_dir = selected_input(parser, args, DEFAULT_INPUT_DIR)
    return args


def main() -> None:
    args = parse_args()
    convert_gds_files(
        args.input_dir,
        args.output_dir,
        args.converter,
        args.rule,
    )


if __name__ == "__main__":
    main()
