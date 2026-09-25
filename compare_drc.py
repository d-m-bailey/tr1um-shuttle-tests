#! /usr/bin/env bash

.venv/bin/python - $1 $2 <<'PY'
import sys
from pathlib import Path
from run_klayout_drc import summarize_report

a, b = map(Path, sys.argv[1:])
if not a.is_dir() or not b.is_dir():
    raise SystemExit("Both input directories must exist.")

def reports(root):
    return {
        p.relative_to(root): p
        for p in root.rglob("*")
        if p.is_file()
        and p.suffix.lower() == ".lyrdb"
        and not p.stem.lower().endswith("_xor")
    }

left, right = reports(a), reports(b)
common = sorted(left.keys() & right.keys())
different = errors = 0

for relative in common:
    try:
        old = summarize_report(left[relative])
        new = summarize_report(right[relative])
        rules = sorted(old["rules"].keys() | new["rules"].keys())
        changed = [
            (rule, old["rules"].get(rule, 0), new["rules"].get(rule, 0))
            for rule in rules
            if old["rules"].get(rule, 0) != new["rules"].get(rule, 0)
        ]
        if changed:
            different += 1
            print(f"CHANGED {relative}: "
                  f"{old['violations']} -> {new['violations']} errors")
            for rule, before, after in changed:
                print(f"  {rule}: {before} -> {after} ({after-before:+d})")
        else:
            print(f"MATCH   {relative}: {new['violations']} errors")
    except Exception as exc:
        errors += 1
        print(f"ERROR   {relative}: {exc}", file=sys.stderr)

for relative in sorted(left.keys() - right.keys()):
    print(f"ONLY FIRST  {relative}")
for relative in sorted(right.keys() - left.keys()):
    print(f"ONLY SECOND {relative}")

unpaired = len(left.keys() ^ right.keys())
print(f"\nCompared {len(common)} pairs: "
      f"{different} changed, {errors} failed, {unpaired} unpaired.")
sys.exit(2 if errors else 1 if different or unpaired else 0)
PY
