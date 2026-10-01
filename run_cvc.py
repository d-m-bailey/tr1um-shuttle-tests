#!/usr/bin/env python3
"""Convert extracted.cir to CDL and run CVC for one file or a directory tree."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from netlist_tools import atomic_text, discover, read_netlist, write_summary, protect, summary_paths

DEFAULT_TECH = Path('/Users/kanobailey/github/extra_be_checks/tech/TR-1um')


def adjusted_power(cdl, top, power_text):
    """Adapt exact power definitions to joined top ports, preserving comments."""
    statements = []
    for line in cdl.splitlines():
        line = line.strip()
        if not line or line.startswith('*'):
            continue
        if line.startswith('+') and statements:
            statements[-1] += ' ' + line[1:]
        else:
            statements.append(line)
    headers = [s.split()[2:] for s in statements
               if s.split()[0].upper() == '.SUBCKT' and len(s.split()) > 1
               and s.split()[1] == top]
    if len(headers) != 1:
        return power_text, []
    ports = []
    for token in headers[0]:
        if '=' in token or token.upper() == 'PARAMS:':
            break
        ports.append(token)
    lines = power_text.splitlines(keepends=True)
    definitions = {}
    for i, line in enumerate(lines):
        words = line.split()
        if len(words) >= 2 and not words[0].startswith('#'):
            definitions.setdefault(words[0], []).append((i, words[1]))
    changes, replacements = [], {}
    for port in ports:
        if '|' not in port or port in definitions:
            continue
        members = port.split('|')
        matches = [(name, *entry) for name in members for entry in definitions.get(name, [])]
        if not matches:
            continue
        supplies = [entry for entry in matches if entry[2].lower() == 'power']
        if len(supplies) > 1:
            raise ValueError(f'Cannot automatically choose a power definition for shorted supplies: {port}')
        if any(len(definitions[name]) > 1 for name in members if name in definitions):
            raise ValueError(f'Ambiguous power definitions for {port}')
        chosen = supplies[0] if supplies else matches[0]
        # Non-supply definitions can be combined only if their settings agree.
        if not supplies and len({tuple(lines[i].split()[1:]) for _, i, _ in matches}) > 1:
            raise ValueError(f'Conflicting input definitions for {port}')
        name, index, _ = chosen
        lines[index] = re.sub(r'^(\s*)\S+', lambda m: m[1] + port, lines[index], count=1)
        commented = []
        for other, i, _ in matches:
            replacements[other] = port
            if i != index:
                lines[i] = '#' + lines[i]
                commented.append(other)
        changes.append(dict(port=port, retained=name, commented=commented))
    # Voltage expressions such as min@VSS must refer to the renamed supply.
    for i, line in enumerate(lines):
        if line.lstrip().startswith('#'):
            continue
        lines[i] = re.sub(r'@([^\s@]+)', lambda m: '@' + replacements.get(m[1], m[1]), line)
    return ''.join(lines), changes


def check_one(source, tech, executable, *, retry=True):
    row = dict(source=str(source), status='error', errors=[], warnings=[],
               log=str(source.parent / 'cvc_run.log'))
    log = ''
    try:
        nl = read_netlist(source, allow_unknown_parameters=True)
        tops = list(nl.top_circuits())
        if len(tops) != 1:
            raise ValueError('Expected exactly one top-level circuit')
        parsed_top = tops[0].name
        power = source.parent / 'cvc.power'
        power = power if power.is_file() else tech / 'cvc.power'
        row['power_file'] = str(power)
        with tempfile.TemporaryDirectory(prefix='.cvc-', dir=source.parent) as directory:
            stage = Path(directory)
            # Use a simple staged filename: the technology shell script does
            # not quote its input argument internally.
            shutil.copyfile(source, stage / 'extracted.cir')
            command = [str(tech / 'spi2cdl'), 'extracted.cir']
            result = subprocess.run(command, cwd=stage, capture_output=True, text=True)
            log += json.dumps(command) + '\n' + result.stderr
            if result.returncode or not result.stdout.strip():
                raise ValueError(f'spi2cdl failed (exit {result.returncode}) or produced empty CDL')
            # KLayout's SPICE reader normalizes circuit names to uppercase.
            # CVC is case-sensitive: recover the spelling from the actual CDL.
            declarations = re.findall(r'^\s*\.SUBCKT\s+(\S+)', result.stdout, re.I | re.M)
            matches = [name for name in declarations if name.casefold() == parsed_top.casefold()]
            if len(matches) != 1:
                raise ValueError(f'Cannot uniquely locate top {parsed_top!r} in converted CDL')
            top = matches[0]
            row['top'] = top
            atomic_text(stage / 'extracted.cdl', result.stdout)
            (stage / 'extracted.cdl').replace(source.parent / 'extracted.cdl')
            shutil.copyfile(source.parent / 'extracted.cdl', stage / 'extracted.cdl')
            shutil.copyfile(power, stage / 'cvc.power')
            env = dict(os.environ, DESIGN_NAME=top, LVS_ROOT=str(tech.parent.parent), PDK=tech.name)
            command = [executable, str(tech / 'cvcrc')]
            log += json.dumps(command) + '\n' + f'DESIGN_NAME={top}\nLVS_ROOT={env["LVS_ROOT"]}\nPDK={tech.name}\n'
            result = subprocess.run(command, cwd=stage, env=env, capture_output=True, text=True)
            log += result.stdout + result.stderr
            row['returncode'] = result.returncode
            report = stage / 'cvc.log'
            report_text = report.read_text(errors='replace') if report.exists() else ''
            for artifact in stage.iterdir():
                if artifact.is_file() and artifact.name.startswith('cvc.') and artifact.name != 'cvc.power':
                    protect([source.parent / artifact.name], [source, power, *tech.iterdir()])
                    artifact.replace(source.parent / artifact.name)
            totals = re.findall(r'^CVC: Total:.*?([0-9]+)\s*$', report_text, re.M)
            if result.returncode:
                raise ValueError(f'cvc_rv exited {result.returncode}; see cvc_run.log')
            if not re.search(r'^CVC: End:', report_text, re.M) or not totals:
                if retry:
                    updated, changes = adjusted_power(
                        (stage / 'extracted.cdl').read_text(), top, power.read_text())
                    if changes:
                        local_power = source.parent / 'cvc.power'
                        protect([local_power], [source, *tech.iterdir()])
                        if local_power.exists():
                            # Keep the original local configuration in a unique backup.
                            with tempfile.NamedTemporaryFile(prefix='cvc.power.backup-',
                                                             dir=source.parent, delete=False) as backup:
                                backup.write(local_power.read_bytes())
                            row['power_backup'] = backup.name
                        atomic_text(local_power, updated)
                        log += '\nRetrying with local cvc.power: ' + json.dumps(changes) + '\n'
                        recovered = check_one(source, tech, executable, retry=False)
                        retry_log = Path(recovered['log']).read_text()
                        atomic_text(source.parent / 'cvc_run.log', log + retry_log)
                        recovered['power_adjustments'] = changes
                        recovered['warnings'].append('Adjusted cvc.power for joined top-level ports; retried once')
                        if 'power_backup' in row:
                            recovered['power_backup'] = row['power_backup']
                        return recovered
                raise ValueError('CVC report lacks completion marker or error total')
            row['violations'] = int(totals[-1])
            row['status'] = 'mismatch' if row['violations'] else 'success'
            row['report'] = str(source.parent / 'cvc.log')
    except Exception as exc:
        row['errors'] = [str(exc)]
        log += '\nError: ' + str(exc) + '\n'
    atomic_text(source.parent / 'cvc_run.log', log)
    return row


def run(input_path, tech=DEFAULT_TECH, executable='cvc_rv'):
    root, tech = Path(input_path).resolve(), Path(tech).expanduser().resolve()
    for name in ('spi2cdl', 'cvcrc', 'cvc.models', 'cvc.power'):
        if not (tech / name).is_file():
            raise ValueError(f'Missing technology file: {tech / name}')
    executable = shutil.which(executable)
    if not executable:
        raise ValueError('cvc_rv executable not found')
    sources = discover(root, lambda p: root.is_file() or p.name == 'extracted.cir')
    summary = (root if root.is_dir() else root.parent) / 'cvc_summary.json'
    protect([*summary_paths(summary), *[p.parent / name for p in sources
            for name in ('extracted.cdl', 'cvc_run.log', 'cvc.log')]],
            [*sources, *tech.iterdir(), *[p.parent / 'cvc.power' for p in sources]])
    items = []
    for index, source in enumerate(sources, 1):
        row = check_one(source, tech, executable)
        row['key'] = str(source.relative_to(root)) if root.is_dir() else source.name
        items.append(row)
        print(f'{index}/{len(sources)} Checking CVC {row["key"]}: {row["status"]}' +
              (f' ({row["violations"]} errors)' if 'violations' in row else ''), flush=True)
    totals = {status: sum(r['status'] == status for r in items)
              for status in ('success', 'mismatch', 'error')}
    write_summary(summary, dict(items=items, totals=totals), 'CVC summary')
    print(f'Projects with errors: {totals["mismatch"] + totals["error"]}')
    return 2 if totals['error'] else 1 if totals['mismatch'] else 0 if items else 3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--tech-dir', type=Path, default=DEFAULT_TECH)
    parser.add_argument('--cvc', default='cvc_rv')
    args = parser.parse_args()
    try:
        return run(args.input, args.tech_dir, args.cvc)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
