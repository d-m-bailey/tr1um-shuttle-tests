#!/usr/bin/env python3
"""Run a KLayout DRC rule against every GDS file in a directory."""

from __future__ import annotations

from input_selection import add_input_arguments, selected_input, gds_inputs, protect_inputs, aliases, submission_path, report_destination

import os
import argparse
from collections import Counter
import json
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET


DEFAULT_RULE_DIR = Path("/Users/kanobailey/TR-1um-prod/libs.tech/klayout/tech/drc")
DEFAULT_RULE_NAME = "run.drc"
DEFAULT_SUMMARY_NAME = "drc_summary.json"


def summarize_report(report_path: Path) -> dict[str, object]:
    """Return the violation totals and rule counts from one KLayout report."""
    root = ET.parse(report_path).getroot()
    rules = Counter(
        item.findtext("category", default="").strip().strip("'")
        for item in root.findall(".//item")
    )
    return {
        "report": report_path.name,
        "violations": sum(rules.values()),
        "rules": dict(sorted(rules.items())),
    }


def format_markdown_summary(summary: dict) -> str:
    """Render counts, error details, totals, and a final list of clean chips."""
    def escape(value: str) -> str:
        return (value.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\\", "&#92;")
                .replace("|", "&#124;").replace("`", "&#96;")
                .replace("*", "&#42;").replace("_", "&#95;")
                .replace("\r", " ").replace("\n", " "))

    reports = summary["reports"]
    lines = ["# DRC summary", "", "## Errors by chip", "",
             "| Chip (GDS file) | Errors | Rules with errors |",
             "| --- | ---: | ---: |"]
    totals = Counter()
    affected = 0
    for chip, result in sorted(reports.items()):
        lines.append(f"| {escape(chip)} | {result['violations']} | {len(result['rules'])} |")
        totals.update(result["rules"])
        affected += result["violations"] > 0
    if not reports:
        lines.extend(["", "No chips were checked."])
    for chip, result in sorted(reports.items()):
        if not result["violations"]:
            continue
        lines.extend(["", f"### {escape(chip)}", ""])
        lines.extend([f"Total errors: **{result['violations']}**", "",
                      "| Rule | Errors |", "| --- | ---: |"])
        for rule, count in sorted(result["rules"].items()):
            lines.append(f"| {escape(rule)} | {count} |")
    lines.extend(["", "## Total summary", "",
                  "| Metric | Count |", "| --- | ---: |",
                  f"| Chips checked | {len(reports)} |",
                  f"| Chips with errors | {affected} |",
                  f"| Chips without errors | {len(reports) - affected} |",
                  f"| Total errors | {sum(r['violations'] for r in reports.values())} |",
                  f"| Rules with errors | {len(totals)} |"])
    if totals:
        lines.extend(["", "### Errors by rule across all chips", "",
                      "| Rule | Errors |", "| --- | ---: |"])
        for rule, count in sorted(totals.items()):
            lines.append(f"| {escape(rule)} | {count} |")
    clean_chips = sorted(chip for chip, result in reports.items() if not result["violations"])
    if clean_chips:
        lines.extend(["", "## Files without DRC errors", ""])
        lines.extend(f"- {escape(chip)}" for chip in clean_chips)
    from markdown_summary import mask_error_codes
    return mask_error_codes("\n".join(lines) + "\n")


def write_summary(summary_path: Path, reports: list[Path], sources: list[Path] | None = None) -> None:
    """Write JSON and Markdown summaries keyed by GDS filename."""
    summary = {
        "reports": {
            (submission_path(sources[index]).as_posix() if sources is not None else report.with_suffix(".gds").name): dict(summarize_report(report), report=os.path.relpath(report, summary_path.parent))
            for index, report in enumerate(reports)
        }
    }
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    markdown_path = summary_path.with_suffix(".md")
    if markdown_path == summary_path:
        markdown_path = summary_path.with_name(summary_path.name + ".md")
    markdown_path.write_text(format_markdown_summary(summary), encoding="utf-8")
    print(f"Wrote Markdown DRC summary: {markdown_path}")


def run_drc(
    gds_dir: Path,
    rule_dir: Path = DEFAULT_RULE_DIR,
    klayout: str = "klayout",
    rule_name: str = DEFAULT_RULE_NAME,
    summary_path: Path | None = None,
    skip_warnings: bool = False,
    output_dir: Path | None = None,
) -> int:
    """Run DRC on a file or directory and return the selected file count."""
    gds_dir = gds_dir.resolve()
    rule_dir = rule_dir.resolve()
    rule_path = rule_dir / rule_name
    gds_files = gds_inputs(gds_dir)
    report_dir = ((Path(output_dir) if output_dir is not None else gds_dir)
                  if gds_dir.is_dir() else report_destination(gds_dir, output_dir).parent)
    summary_path = (summary_path or report_dir / DEFAULT_SUMMARY_NAME).resolve()
    if not rule_path.is_file():
        raise FileNotFoundError(f"DRC rule file not found: {rule_path}")

    markdown_path = summary_path.with_suffix('.md')
    if markdown_path == summary_path:
        markdown_path = summary_path.with_name(summary_path.name + '.md')
    protect_inputs([summary_path, markdown_path, *[report_destination(p, output_dir).with_suffix('.lyrdb') for p in gds_files]], gds_files)

    reports = []
    files_with_errors = 0
    for index, gds_path in enumerate(gds_files, start=1):
        report_path = report_destination(gds_path, output_dir).with_suffix(".lyrdb")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            klayout,
            "-b",
            "-r",
            str(rule_path),
            "-rd",
            f"input={gds_path}",
            "-rd",
            f"report={report_path}",
            "-rd",
            f"skip_warnings={'true' if skip_warnings else 'false'}",
        ]
        progress = f"{index}/{len(gds_files)} " if gds_dir.is_dir() else ""
        print(f"{progress}Running DRC: {gds_path.name} -> {report_path.name}", flush=True)
        subprocess.run(command, check=True)
        errors = summarize_report(report_path)['violations']
        files_with_errors += errors > 0
        print(f"Total errors: {errors} ({gds_path.name})", flush=True)
        reports.append(report_path)

    write_summary(summary_path, reports, gds_files)
    print(f"Wrote DRC summary: {summary_path}")
    print(f"Processed {len(gds_files)} GDS file(s).")
    print(f"Files with errors: {files_with_errors}", flush=True)
    return len(gds_files)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run KLayout DRC on every GDS file in gds/base."
    )
    parser.add_argument('--output-dir', type=Path, help='Report output root')
    add_input_arguments(parser, legacy=('--gds-dir',))
    parser.add_argument(
        "--rule-dir",
        type=Path,
        default=DEFAULT_RULE_DIR,
        help=f"Directory containing the DRC rule (default: {DEFAULT_RULE_DIR})",
    )
    parser.add_argument(
        "--rule-name",
        default=DEFAULT_RULE_NAME,
        help=f"DRC rule filename (default: {DEFAULT_RULE_NAME})",
    )
    parser.add_argument(
        "--klayout",
        default="klayout",
        help="KLayout executable or path (default: klayout)",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        help=f"Summary JSON path (default: GDS_DIR/{DEFAULT_SUMMARY_NAME}); also writes a sibling .md summary",
    )
    parser.add_argument(
        "--skip-warnings",
        action="store_true",
        help="Disable DRC rules whose output category starts with 'Warning:'",
    )
    args = parser.parse_args()
    args.gds_dir = selected_input(parser, args, Path('gds/base'))
    return args


def main() -> None:
    args = parse_args()
    run_drc(
        args.gds_dir,
        args.rule_dir,
        args.klayout,
        args.rule_name,
        args.summary,
        args.skip_warnings,
        args.output_dir,
    )


if __name__ == "__main__":
    main()
