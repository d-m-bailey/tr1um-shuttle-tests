#!/usr/bin/env python3
"""Check that extracted SPICE netlists have exactly 16 top-level ports."""

import argparse
from pathlib import Path
import sys

from netlist_tools import discover, read_netlist


def check_ports(path):
    """Read without simplifying so the original top-level pins are counted."""
    netlist = read_netlist(path, allow_unknown_parameters=True)
    tops = list(netlist.top_circuits())
    if len(tops) != 1:
        raise ValueError('Expected one top-level circuit; found ' +
                         str(len(tops)) + ': ' + ', '.join(c.name for c in tops))
    top = tops[0]
    pins = [pin.name() for pin in top.each_pin()]
    return top.name, pins


def run(input_path):
    input_path = Path(input_path).expanduser().resolve()
    paths = discover(input_path, lambda p: input_path.is_file() or p.name == 'extracted.cir')
    if not paths:
        print('No extracted.cir files found.')
        return 3
    failed = errors = 0
    for index, path in enumerate(paths, start=1):
        label = path.relative_to(input_path) if input_path.is_dir() else path
        prefix = f'{index}/{len(paths)} Checking {label}'
        try:
            top, pins = check_ports(path)
            valid = len(pins) == 16
            failed += not valid
            print(f'{prefix}: {"PASS" if valid else "FAIL"} — {top}: '
                  f'{len(pins)} ports (expected 16)', flush=True)
            if not valid:
                print('  Ports: ' + (', '.join(pins) or '(none)'), flush=True)
        except Exception as exc:
            errors += 1
            print(f'{prefix}: ERROR — {exc}', flush=True)
    print(f'Files checked: {len(paths)}; passed: {len(paths) - failed - errors}; '
          f'wrong port count: {failed}; read/structure errors: {errors}')
    return 2 if errors else 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='One SPICE file or directory to search recursively')
    args = parser.parse_args()
    try:
        return run(args.input)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
