#! /usr/bin/env bash

.venv/bin/python - $1 $2 <<'PY'
import sys
from update_gds_libraries import read_plain, xor_report

a, b = sys.argv[1:]
result = xor_report(a, b, "comparison_xor.lyrdb")

tops = []
for path in (a, b):
    layout, _ = read_plain(path)
    tops.append({cell.name for cell in layout.top_cells()})

different = {row["top_cell"] for row in result["breakdown"]}
for name in sorted(tops[0] | tops[1]):
    if name not in tops[0]:
        print(f"MISMATCH {name}: not a top cell in {a}")
    elif name not in tops[1]:
        print(f"MISMATCH {name}: not a top cell in {b}")
    elif name in different:
        print(f"MISMATCH {name}: geometry differs")

failed = bool(different or tops[0] != tops[1])
if not failed:
    print("All top cells match.")
print("XOR report: comparison_xor.lyrdb")
sys.exit(1 if failed else 0)
PY
