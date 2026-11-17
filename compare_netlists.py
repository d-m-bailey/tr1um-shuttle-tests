#!/usr/bin/env python3
"""Recursively compare extracted.cir files with KLayout LVS, without extraction."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from netlist_tools import (NETLIST_SUFFIXES, atomic_text, digest, discover,
                           protect, provenance, summary_paths, write_summary)


DEFAULT_RULE = Path.home() / 'TR-1um-prod/libs.tech/klayout/tech/lvs/run_svs.lvs'


class AlternateNotApplicable(ValueError):
    """An alternate contains subcircuits absent from the original netlist."""


def source_gds(netlist):
    """Locate the first netlist's layout context without guessing among GDS files."""
    manifest = netlist.parent / 'extraction_manifest.json'
    if manifest.is_file():
        source = Path(json.loads(manifest.read_text())['source']).expanduser().resolve()
        if not source.is_file() or source.suffix.lower() != '.gds':
            raise ValueError(f'Missing or invalid first source GDS: {source}')
        return source
    candidates = sorted(p.resolve() for p in netlist.parent.iterdir()
                        if p.is_file() and p.suffix.lower() == '.gds')
    if len(candidates) != 1:
        raise ValueError(f'Expected one GDS beside first netlist {netlist}; found {len(candidates)}. '
                         'Provide an extraction manifest identifying its source GDS.')
    return candidates[0]


def subcircuits(data):
    """Find complete, non-nested SPICE subcircuit blocks without rewriting bytes."""
    blocks, active, offset = {}, None, 0
    for line in data.splitlines(keepends=True):
        words = line.split()
        directive = words[0].upper() if words else b''
        if directive == b'.SUBCKT':
            if active or len(words) < 2 or words[1].upper() in blocks:
                raise ValueError('Nested, duplicate, or malformed .SUBCKT definition')
            active = (words[1].upper(), offset)
        elif directive == b'.ENDS':
            if not active or (len(words) > 1 and not words[1].startswith(b'$')
                              and words[1].upper() != active[0]):
                raise ValueError('Unmatched .ENDS definition')
            blocks[active[0]] = (active[1], offset + len(line))
            active = None
        offset += len(line)
    if active:
        raise ValueError('Unterminated .SUBCKT definition')
    return blocks


def replace_subcircuits(original, alternate):
    targets, replacements = subcircuits(original), subcircuits(alternate)
    if not replacements:
        raise ValueError('Alternate contains no .SUBCKT definitions')
    missing = replacements.keys() - targets.keys()
    if missing:
        raise AlternateNotApplicable('Alternate subcircuits absent from first netlist: ' +
                         ', '.join(n.decode(errors='replace') for n in sorted(missing)))
    result = original
    for name in sorted(replacements, key=lambda n: targets[n][0], reverse=True):
        start, end = targets[name]
        a, b = replacements[name]
        block = alternate[a:b]
        if not block.endswith((b'\n', b'\r')):
            block += b'\n'
        result = result[:start] + block + result[end:]
    return result, [n.decode(errors='replace') for n in sorted(replacements)]


def compare_pair(first, second, output, rule=DEFAULT_RULE, klayout='klayout', alternate=None, pre_align_hook=None):
    """Run the installed PDK SVS deck unchanged in an isolated working directory."""
    first, second, output, rule = [Path(p).resolve() for p in (first, second, output, rule)]
    verified = [provenance(first), provenance(second)]
    if pre_align_hook is not None:
        pre_align_hook = Path(pre_align_hook).expanduser().resolve()
        if not pre_align_hook.is_file():
            raise ValueError(f'Missing pre-align hook: {pre_align_hook}')
    if not rule.is_file():
        raise ValueError(f'Missing SVS rule: {rule}')
    if not first.is_file() or not second.is_file():
        raise ValueError('Both extracted netlists must exist')
    input_gds = source_gds(first)
    output.mkdir(parents=True, exist_ok=True)
    record = dict(provenance=verified, first_sha256=digest(first), second_sha256=digest(second),
                  diagnostics=[], errors=[], warnings=[], rule=str(rule), rule_sha256=digest(rule),
                  log=str(output / 'lvs.log'), input_gds=str(input_gds), input_gds_sha256=digest(input_gds))
    if pre_align_hook is not None:
        record.update(pre_align_hook=str(pre_align_hook), pre_align_hook_sha256=digest(pre_align_hook))
    with tempfile.TemporaryDirectory(prefix='.svs-', dir=output) as directory:
        stage = Path(directory)
        report = stage / 'comparison.lvsdb'
        target = first
        if alternate is not None:
            data, names = replace_subcircuits(first.read_bytes(), alternate.read_bytes())
            target = stage / 'first.cir'
            target.write_bytes(data)
            record.update(alternate=alternate.stem, alternate_file=str(alternate),
                          alternate_sha256=digest(alternate), replaced_subcircuits=names,
                          compared_first_sha256=digest(target))
        command = [klayout, '-b', '-r', str(rule),
                   '-rd', f'input={input_gds}',
                   '-rd', f'target_netlist={target}', '-rd', f'schematic={second}',
                   '-rd', f'report={report}']
        if pre_align_hook is not None:
            command += ['-rd', f'pre_align_hook={pre_align_hook}']
        record.update(command=command, working_directory=str(stage))
        try:
            process = subprocess.run(command, cwd=stage, capture_output=True, text=True)
            log = process.stdout + process.stderr
            record['returncode'] = process.returncode
            # Never infer a pass merely from exit zero or an empty report.
            passed = ('INFO : Congratulations! Netlists match.' in log or
                      'Schematic-vs-Schematic comparison PASSED.' in log)
            failed = ("ERROR : Netlists don't match" in log or
                      'Mismatch found. Generating report...' in log)
            runtime_error = any(line.startswith(('ERROR:', 'FATAL:')) for line in log.splitlines())
            if process.returncode or runtime_error:
                record.update(status='error', errors=[f'PDK SVS execution failed; see {record["log"]}'])
            elif passed and failed:
                record.update(status='error', errors=['PDK SVS emitted conflicting pass/fail results'])
            elif failed:
                record.update(status='mismatch', diagnostics=[dict(kind='pdk-svs', message="Netlists do not match; see SVS log and reports")])
            elif passed:
                record['status'] = 'match'
            else:
                record.update(status='error', errors=['PDK SVS did not emit a definitive comparison result'])
        except OSError as exc:
            log = str(exc)
            record.update(status='error', errors=[str(exc)])
        atomic_text(output / 'lvs.log', json.dumps(command) + '\n' + log)
        for filename, key in [('comparison.lvsdb', 'report'), ('svs_report.txt', 'detail_report')]:
            artifact = stage / filename
            if artifact.is_file():
                artifact.replace(output / filename)
                record[key] = str(output / filename)
    return record


def collect(path):
    path = Path(path).resolve()
    if path.is_file():
        discover(path, lambda p: p.suffix.lower() in NETLIST_SUFFIXES)
        return {'.': path}
    files = discover(path, lambda p: p.name in ('extracted.cir', 'extraction_manifest.json'))
    return {p.parent.relative_to(path).as_posix(): p.parent / 'extracted.cir' for p in files}


def run(first, second, output, summary_path=None, rule=DEFAULT_RULE, klayout="klayout", alternate_spice_dir=None, pre_align_hook=None):
    first, second, output = map(lambda p: Path(p).resolve(), (first, second, output))
    if first.is_file() != second.is_file():
        raise ValueError('Use two files or two directories')
    for root in (first, second):
        if root.is_dir() and output.is_relative_to(root):
            raise ValueError('Comparison output must be outside input collections')
    rule = Path(rule).expanduser().resolve()
    if not rule.is_file():
        raise ValueError(f'Missing SVS rule: {rule}')
    left, right = collect(first), collect(second)
    if pre_align_hook is not None:
        pre_align_hook = Path(pre_align_hook).expanduser().resolve()
        if not pre_align_hook.is_file():
            raise ValueError(f'Missing pre-align hook: {pre_align_hook}')
    alternates = []
    if alternate_spice_dir is not None:
        alternate_spice_dir = Path(alternate_spice_dir).resolve()
        if not alternate_spice_dir.is_dir():
            raise ValueError(f'Missing alternate SPICE directory: {alternate_spice_dir}')
        if output.is_relative_to(alternate_spice_dir):
            raise ValueError('Comparison output must be outside alternate SPICE directory')
        alternates = sorted(p for p in alternate_spice_dir.iterdir()
                            if p.is_file() and p.suffix.lower() in NETLIST_SUFFIXES)
    summary_path = Path(summary_path or output / 'lvs_summary.json')
    inputs = list(left.values()) + list(right.values())
    manifests = [p.parent / 'extraction_manifest.json' for p in inputs]
    protected = inputs + manifests + alternates
    if pre_align_hook is not None:
        protected.append(pre_align_hook)
    for root in (first, second):
        if root.is_dir():
            protected += discover(root, lambda p: p.suffix.lower() in ('.gds', '.lyrdb') or p.name == 'extraction.log')
    artifacts = [output / key / filename for key in left.keys() | right.keys()
                 for filename in ('lvs.log', 'comparison.lvsdb', 'svs_report.txt')]
    artifacts += [output / key / 'alternates' / alt.name / filename
                  for key in left.keys() & right.keys() for alt in alternates
                  for filename in ('lvs.log', 'comparison.lvsdb', 'svs_report.txt')]
    protect([*summary_paths(summary_path), *artifacts], protected + [rule])
    # Cleanup removes whole alternate result trees, including attempts that
    # will not be retried this time. Never remove an input or summary with them.
    for key in left.keys() | right.keys():
        directory = output / key / 'alternates'
        for source in protected + [rule, *summary_paths(summary_path)]:
            if Path(source).resolve().is_relative_to(directory.resolve()):
                raise ValueError(f'Alternate results directory contains a protected file: {source}')
    version_run = subprocess.run([klayout, '-v'], capture_output=True, text=True, check=True)
    version = version_run.stdout.strip() or version_run.stderr.strip()
    output.mkdir(parents=True, exist_ok=True)
    items = []
    keys = sorted(left.keys() | right.keys())
    display_roots = [p if p.is_dir() else p.parent for p in (first, second)]
    # Single-file inputs include the shared submission directory; omit that
    # common suffix to expose the two collections being compared.
    if first.is_file():
        while (display_roots[0] != display_roots[1]
               and display_roots[0].name == display_roots[1].name
               and all(p != p.parent for p in display_roots)):
            display_roots = [p.parent for p in display_roots]
    def display_path(path):
        try:
            return path.relative_to(Path.cwd()).as_posix()
        except ValueError:
            return str(path)
    first_label, second_label = map(display_path, display_roots)
    for index, key in enumerate(keys, start=1):
        gds_name = 'GDS unavailable'
        for side in (left, right):
            if key not in side:
                continue
            try:
                manifest = side[key].parent / 'extraction_manifest.json'
                if manifest.is_file():
                    gds_name = Path(json.loads(manifest.read_text())['source']).name
                else:
                    gds_name = source_gds(side[key]).name
                break
            except (OSError, ValueError, KeyError, TypeError):
                continue
        display = (f"{index}/{len(keys)} Comparing {gds_name} "
                   f"of {first_label} to {second_label}")
        row = dict(key=key, first=str(left[key]) if key in left else None,
                   second=str(right[key]) if key in right else None, errors=[], warnings=[])
        try:
            pair_output = output / key
            for filename in ('lvs.log', 'comparison.lvsdb', 'svs_report.txt'):
                (pair_output / filename).unlink(missing_ok=True)
            old_alternates = pair_output / 'alternates'
            if old_alternates.is_symlink():
                old_alternates.unlink()
            elif old_alternates.exists():
                shutil.rmtree(old_alternates)
            # Check failed producer manifests even when the other side is absent.
            for side in (left, right):
                if key in side:
                    provenance(side[key])
            if key not in left or key not in right:
                row['status'] = 'only-second' if key not in left else 'only-first'
            else:
                row.update(compare_pair(left[key], right[key], output / key, rule, klayout,
                                        pre_align_hook=pre_align_hook))
                if row['status'] == 'mismatch' and alternates:
                    print(f"{display}: mismatch", flush=True)
                    attempts = [dict(row)]
                    for alternate in alternates:
                        try:
                            attempt = compare_pair(left[key], right[key],
                                                   output / key / 'alternates' / alternate.name,
                                                   rule, klayout, alternate, pre_align_hook=pre_align_hook)
                        except AlternateNotApplicable:
                            continue
                        except Exception as exc:
                            attempt = dict(status='error', errors=[str(exc)], alternate=alternate.stem,
                                           alternate_file=str(alternate))
                        print(f"{display}: {attempt['status']} {alternate.stem}", flush=True)
                        attempts.append(attempt)
                        if attempt['status'] == 'match':
                            row = dict(key=key, first=str(left[key]), second=str(right[key]), **attempt)
                            break
                    else:
                        row['attempts'] = attempts
                        if any(a['status'] == 'error' for a in attempts):
                            row['status'] = 'error'
                    items.append(row)
                    continue
        except Exception as exc:
            row.update(status='error', errors=[str(exc)])
        items.append(row)
        print(f"{display}: {row['status']}", flush=True)
    totals = dict(first_files=len(left), second_files=len(right), pairs=len(left.keys() & right.keys()))
    totals.update({status: sum(r['status'] == status for r in items)
                   for status in ('match', 'mismatch', 'error', 'only-first', 'only-second')})
    totals['diagnostics'] = sum(len(r.get('diagnostics', [])) for r in items)
    summary = dict(schema_version=1, configuration=dict(first=str(first), second=str(second),
                   klayout_version=version, rule=str(rule), rule_sha256=digest(rule),
                   alternate_spice_dir=str(alternate_spice_dir) if alternate_spice_dir else None,
                   pre_align_hook=str(pre_align_hook) if pre_align_hook else None,
                   pre_align_hook_sha256=digest(pre_align_hook) if pre_align_hook else None,
                   policy='Installed PDK run_svs.lvs controls reading, normalization, parameters, ports, and comparison'),
                   items=items, totals=totals, status='no-pairs' if not items else 'completed')
    write_summary(summary_path, summary, 'LVS summary')
    if first.is_dir():
        projects_with_errors = sum(totals[status] for status in
                                   ('mismatch', 'error', 'only-first', 'only-second'))
        print(f"Projects with errors: {projects_with_errors}", flush=True)
    return 2 if totals['error'] else 1 if any(totals[k] for k in ('mismatch', 'only-first', 'only-second')) else 0 if totals['pairs'] else 3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path)
    parser.add_argument('second', type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--rule', type=Path, default=DEFAULT_RULE, help='PDK SVS deck (default: ~/TR-1um-prod/libs.tech/klayout/tech/lvs/run_svs.lvs)')
    parser.add_argument('--klayout', default='klayout')
    parser.add_argument('--pre-align-hook', type=Path,
                        help='Ruby hook executed by the SVS deck before align; hook output is saved in lvs.log')
    parser.add_argument('--alternate-spice-dir', type=Path,
                        help='Retry mismatches with subcircuit definitions from each alternate SPICE file')
    args = parser.parse_args()
    try:
        return run(args.first, args.second, args.output_dir, args.summary, args.rule, args.klayout,
                   args.alternate_spice_dir, args.pre_align_hook)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
