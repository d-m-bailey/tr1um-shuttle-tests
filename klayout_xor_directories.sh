#! /usr/bin/env bash

.venv/bin/python - $1 $2 $3 <<'PY'
import sys
from pathlib import Path
from update_gds_libraries import xor_report

a, b, output = map(Path, sys.argv[1:])
if not a.is_dir() or not b.is_dir():
    raise SystemExit("Both input directories must exist.")

def files(root):
    return {
        p.relative_to(root): p
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() == ".gds"
    }

left, right = files(a), files(b)
common = sorted(left.keys() & right.keys())
different = errors = 0

for relative in common:
    report = output / relative.parent / (relative.name + "_xor.lyrdb")
    report.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = xor_report(left[relative], right[relative], report)
        tops = {row["top_cell"] for row in result["breakdown"]}
        tops.update(row["original_top"] for row in result["missing_tops"])
        if tops:
            different += 1
            print(f"DIFFERENT {relative}: {', '.join(sorted(tops))}")
        else:
            print(f"MATCH     {relative}")
    except Exception as exc:
        errors += 1
        print(f"ERROR     {relative}: {exc}", file=sys.stderr)

print(f"\nCompared {len(common)} pairs: {different} different, {errors} failed.")
print(f"Skipped {len(left.keys() ^ right.keys())} unpaired files.")
print(f"XOR reports: {output}")
sys.exit(2 if errors else 1 if different else 0)
PY
