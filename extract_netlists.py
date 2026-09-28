#!/usr/bin/env python3
"""Extract each GDS to extracted.cir beside it using an explicit KLayout LVS deck."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import klayout.db as kdb
from netlist_tools import (PASSIVE_READER_POLICY, MOS_READER_POLICY, atomic_json, atomic_text, counts, digest, discover, protect,
                           read_netlist, summary_paths, write_summary)
from update_gds_libraries import read_plain

RESERVED = {'input', 'top_cell', 'extracted', 'netlist_only', 'report'}
ARTIFACTS = ('extracted.cir', 'extraction.log', 'extraction.lvsdb', 'extraction_manifest.json')


def top_name(path):
    name = Path(path).name
    return name[:-8] if name.lower().endswith('.mdp.gds') else name[:-4]


def normalize_mos_instances(path):
    """Change only the X prefix of four-terminal MOS model calls to M."""
    lines = path.read_bytes().splitlines(keepends=True)
    statements = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(b'*'):
            continue
        if stripped.startswith(b'+') and statements:
            statements[-1][1] += b' ' + stripped[1:]
        else:
            statements.append([index, stripped])
    changed = 0
    for index, statement in statements:
        if re.match(rb'(?i)^X\S*(?:\s+\S+){4}\s+(?:NMOS|NMOSE|PMOS)(?=\s|$)', statement):
            lines[index] = re.sub(rb'^(\s*)[Xx]', rb'\1M', lines[index], count=1)
            changed += 1
    if changed:
        path.write_bytes(b''.join(lines))
    return changed


def rule_variables(values):
    result = {}
    for value in values:
        name, sep, content = value.partition('=')
        if not sep or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
            raise ValueError(f'Invalid rule variable: {value}')
        if name in RESERVED or name in result:
            raise ValueError(f'Reserved or duplicate rule variable: {name}')
        result[name] = content
    return result


def extract_one(source, rule, variables, klayout, version):
    output = source.parent / 'extracted.cir'
    manifest_path = source.parent / 'extraction_manifest.json'
    log_path = source.parent / 'extraction.log'
    record = dict(schema_version=1, source=str(source), output=str(output), netlist_relative_path='extracted.cir', source_sha256=digest(source),
                  rule=str(rule), rule_sha256=digest(rule), rule_variables=variables,
                  klayout_version=version, mos_reader=MOS_READER_POLICY, passive_reader=PASSIVE_READER_POLICY, expected_top=top_name(source), actual_tops=[],
                  status='error', errors=[], warnings=[], log=str(log_path),
                  parameter_validation='Delegated to LVS rule; unknown parameters retained in extracted SPICE',
                  preexisting_output=output.exists())
    log = ''
    try:
        layout, _ = read_plain(source)
        record['actual_tops'] = sorted(c.name for c in layout.top_cells())
        if record['actual_tops'] != [record['expected_top']]:
            raise ValueError(f"{source}: expected sole top {record['expected_top']!r}; actual tops {record['actual_tops']}")
        with tempfile.TemporaryDirectory(prefix='.extraction-', dir=source.parent) as directory:
            stage = Path(directory)
            staged_netlist = stage / 'extracted.cir'
            staged_report = stage / 'extraction.lvsdb'
            params = dict(variables, input=str(source), top_cell=record['expected_top'],
                          extracted=str(staged_netlist), netlist_only='true', report=str(staged_report))
            command = [klayout, '-b', '-r', str(rule)]
            for key, value in sorted(params.items()):
                command += ['-rd', f'{key}={value}']
            record['command'] = command
            record['working_directory'] = str(rule.parent)
            process = subprocess.run(command, cwd=rule.parent, capture_output=True, text=True)
            log = json.dumps(command) + '\nWorking directory: ' + str(rule.parent) + '\n' + process.stdout + process.stderr
            if process.returncode:
                raise ValueError(f'KLayout extraction exited {process.returncode}; see {log_path}')
            if not staged_netlist.is_file():
                raise ValueError('Deck did not generate extracted.cir; use a batch-compatible netlist-only deck')
            converted = normalize_mos_instances(staged_netlist)
            record['mos_instances_converted'] = converted
            log += f'\nPost-processing: converted {converted} MOS instance prefixes from X to M.\n'
            netlist = read_netlist(staged_netlist, allow_unknown_parameters=True)
            tops = {c.name for c in netlist.top_circuits()}
            # SPICE uses case-insensitive circuit identifiers; the GDS check above is exact.
            if record['expected_top'].upper() not in {n.upper() for n in tops}:
                raise ValueError(f"Extracted netlist lacks requested top {record['expected_top']}; got {sorted(tops)}")
            record.update(counts=counts(netlist), netlist_sha256=digest(staged_netlist), status='success')
            staged_netlist.replace(output)
            if staged_report.exists():
                staged_report.replace(source.parent / 'extraction.lvsdb')
                record['report'] = str(source.parent / 'extraction.lvsdb')
    except Exception as exc:
        record.update(status='error', errors=[str(exc)])
        log += '\nError: ' + str(exc) + '\n'
    atomic_text(log_path, log)
    atomic_json(manifest_path, record)
    return record


def run(input_path, rule, variables=None, klayout='klayout', summary_path=None):
    input_path, rule = Path(input_path).resolve(), Path(rule).resolve()
    if not rule.is_file():
        raise ValueError(f'Missing extraction rule: {rule}')
    variables = rule_variables(variables or [])
    sources = discover(input_path, lambda p: p.suffix.lower() == '.gds')
    parents = {}
    for source in sources:
        if source.parent in parents:
            raise ValueError(f'Multiple GDS files target extracted.cir: {parents[source.parent]} and {source}')
        parents[source.parent] = source
    root = input_path if input_path.is_dir() else input_path.parent
    summary_path = Path(summary_path or root / 'extraction_summary.json')
    artifacts = [source.parent / name for source in sources for name in ARTIFACTS]
    protect([*artifacts, *summary_paths(summary_path)], sources + [rule])
    version_process = subprocess.run([klayout, '-v'], capture_output=True, text=True, check=True)
    version = version_process.stdout.strip() or version_process.stderr.strip()
    items = []
    for index, source in enumerate(sources, start=1):
        # Fresh Python worker prevents library and parser state leaking across files.
        with tempfile.TemporaryDirectory(prefix='extraction-worker-') as directory:
            request, response = Path(directory) / 'request.json', Path(directory) / 'result.json'
            atomic_json(request, dict(source=str(source), rule=str(rule), variables=variables,
                                      klayout=klayout, version=version))
            process = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--worker', str(request), str(response)],
                                     capture_output=True, text=True)
            if process.returncode or not response.exists():
                record = dict(source=str(source), output=str(source.parent / 'extracted.cir'), status='error',
                              errors=[process.stderr or process.stdout or 'Extraction worker failed'], warnings=[])
                atomic_json(source.parent / 'extraction_manifest.json', record)
                atomic_text(source.parent / 'extraction.log', '\n'.join(record['errors']))
            else:
                record = json.loads(response.read_text())
        record['key'] = source.relative_to(root).as_posix()
        items.append(record)
        print(f"{index}/{len(sources)} Extracting {record['key']}: {record['status']}", flush=True)
    summary = dict(schema_version=1, configuration=dict(input=str(input_path), rule=str(rule),
                   rule_sha256=digest(rule), rule_variables=variables, klayout_version=version,
                   python_klayout_version=kdb.__version__), items=items,
                   totals=dict(discovered=len(sources), attempted=len(items),
                               success=sum(r['status'] == 'success' for r in items),
                               error=sum(r['status'] == 'error' for r in items)))
    write_summary(summary_path, summary, 'Extraction summary')
    return 2 if summary['totals']['error'] else 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        request = json.loads(Path(sys.argv[2]).read_text())
        request['source'], request['rule'] = Path(request['source']), Path(request['rule'])
        atomic_json(Path(sys.argv[3]), extract_one(**request))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--rule', required=True, type=Path)
    parser.add_argument('--rule-var', action='append', default=[])
    parser.add_argument('--klayout', default='klayout')
    parser.add_argument('--summary', type=Path)
    args = parser.parse_args()
    try:
        return run(args.input, args.rule, args.rule_var, args.klayout, args.summary)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
