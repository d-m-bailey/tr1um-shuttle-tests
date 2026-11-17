"""Shared discovery, strict SPICE validation, provenance, and report helpers."""
from pathlib import Path
import hashlib
import json
import os
import re
import tempfile
import klayout.db as kdb

NETLIST_SUFFIXES = {'.cir', '.spice', '.sp', '.extracted'}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def discover(root, predicate):
    root = Path(root).resolve()
    if not root.exists():
        raise ValueError(f'Missing input: {root}')
    if root.is_file():
        if not predicate(root):
            raise ValueError(f'Unsupported input: {root}')
        return [root]
    if not root.is_dir():
        raise ValueError(f'Not a regular file or directory: {root}')
    return sorted(Path(parent) / name for parent, dirs, names in os.walk(root, followlinks=False)
                  for name in sorted(names) if (Path(parent) / name).is_file() and predicate(Path(parent) / name))


def protect(outputs, inputs):
    inputs = [Path(p) for p in inputs]
    resolved, existing_outputs = set(), []
    for output in outputs:
        output = Path(output)
        target = output.resolve()
        if target in resolved:
            raise ValueError(f'Conflicting output paths: {output}')
        resolved.add(target)
        if output.exists():
            if any(os.path.samefile(output, previous) for previous in existing_outputs):
                raise ValueError(f'Output paths alias each other: {output}')
            existing_outputs.append(output)
        for source in inputs:
            if target == source.resolve() or (output.exists() and source.exists() and os.path.samefile(output, source)):
                raise ValueError(f'Output aliases input: {output}')


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(text)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def summary_paths(path):
    path = Path(path)
    md = path.with_suffix('.md')
    return path, md if md != path else path.with_name(path.name + '.md')


def escape(value):
    value = str(value)
    for old, new in [('&', '&amp;'), ('<', '&lt;'), ('>', '&gt;'), ('|', '&#124;'),
                     ('`', '&#96;'), ('_', '&#95;'), ('*', '&#42;'), ('[', '&#91;'), (']', '&#93;')]:
        value = value.replace(old, new)
    return value.replace('\n', ' ').replace('\r', ' ')


def write_summary(path, summary, title):
    def cvc_links(row):
        if title != 'CVC summary':
            return []
        from urllib.parse import quote
        links = []
        for field, label in (('power_file', 'cvc.power'), ('error_file', 'cvc.error')):
            if row.get(field):
                target = Path(row[field])
                if target.is_file():
                    relative = os.path.relpath(target, summary_paths(path)[1].parent)
                    links.append(f'[{label}]({quote(relative, safe="/")})')
        return ['', ' · '.join(links), ''] if links else []

    def power_details(row):
        if title != 'CVC summary' or not row.get('non_default_power'):
            return []
        diff = row.get('power_diff')
        if diff:
            return ['Changes from default cvc.power:', '', '```diff', *diff, '```', '']
        message = ('No content differences from default cvc.power.' if diff == []
                   else 'Power-file changes were not recorded in this result.')
        return [message, '']

    def item_label(row):
        label = row['key']
        if title != 'LVS summary':
            return label
        source = row.get('input_gds')
        if not source:
            for field in ('first', 'second'):
                if not row.get(field):
                    continue
                manifest = Path(row[field]).parent / 'extraction_manifest.json'
                try:
                    source = json.loads(manifest.read_text()).get('source')
                except (OSError, ValueError):
                    continue
                if source:
                    break
        if source:
            if label == '.':
                label = Path(source).parent.name
            label += ' — ' + Path(source).name
        return label

    lines = [f'# {title}', '', '| Item | Status |', '| --- | --- |']
    for row in summary['items']:
        label = row['status'] + (' ' + row['alternate'] if row.get('alternate') else '')
        if title == 'CVC summary' and row.get('non_default_power'):
            label += ' (non-default cvc.power)'
        lines.append(f"| {escape(item_label(row))} | {escape(label)} |")
    for row in summary['items']:
        if row['status'] in ('match', 'success'):
            details = power_details(row)
            if details:
                lines += ['', f"## {escape(item_label(row))}", '', *details]
            continue
        if title == 'CVC summary' and row['status'] == 'mismatch':
            lines += ['', f"## {escape(item_label(row))}", '']
            lines += power_details(row)
            details = row.get('error_count_lines', [])
            if details:
                lines += ['```text', *details, '```']
            else:
                lines += ['Nonzero CVC category counts unavailable.']
            lines += cvc_links(row)
            continue
        lines += ['', f"## {escape(item_label(row))}", '', f"Status: {row['status']}", '']
        lines += power_details(row)
        lines += cvc_links(row)
        for field in ('log', 'report', 'detail_report'):
            if row.get(field):
                lines.append(f"{field}: {escape(row[field])}")
        for message in row.get('errors', []):
            lines.append('- ' + escape(message))
        for entry in row.get('diagnostics', []):
            lines.append('- ' + escape(json.dumps(entry, ensure_ascii=False)))
        for attempt in row.get('attempts', []):
            label = attempt.get('alternate', 'default')
            lines.append(f"- {escape(label)}: {attempt['status']}")
            for field in ('log', 'report', 'detail_report'):
                if attempt.get(field):
                    lines.append(f"  - {field}: {escape(attempt[field])}")
            for message in attempt.get('errors', []):
                lines.append('  - ' + escape(message))
    lines += ['', '## Totals', '', '| Metric | Count |', '| --- | ---: |']
    lines += [f'| {escape(key)} | {value} |' for key, value in summary['totals'].items()]
    if not summary['items']:
        lines += ['', 'No pairs found.' if title == 'LVS summary' else 'No GDS files found.']
    good = [item_label(r) + (' (' + r['alternate'] + ')' if r.get('alternate') else '')
            for r in summary['items'] if r['status'] in ('match', 'success')]
    if good:
        lines += ['', '## Successful files', ''] + ['- ' + escape(key) for key in good]
    js, md = summary_paths(path)
    atomic_json(js, summary)
    from markdown_summary import mask_error_codes
    atomic_text(md, mask_error_codes('\n'.join(lines) + '\n'))


MOS_MODELS = {'NMOS', 'NMOSE', 'PMOS', 'MNE', 'MPE'}
MOS_PARAMETERS = {'L', 'W', 'AS', 'AD', 'PS', 'PD'}
MOS_READER_POLICY = {'models': sorted(MOS_MODELS), 'terminal_order': ['D', 'G', 'S', 'B'],
                     'compared_parameters': sorted(MOS_PARAMETERS), 'format': 'X model calls or native M devices'}


PASSIVE_MODELS = {
    'F_RS': {'terminals': ('A', 'B'), 'parameters': ('R', 'L', 'W', 'M')},
    'F_RR': {'terminals': ('A', 'B', 'W'), 'parameters': ('R', 'L', 'W', 'M')},
    'F_CSIO': {'terminals': ('A', 'B', 'W'), 'parameters': ('C', 'A', 'P', 'L', 'W', 'X', 'Y', 'M')},
}
PASSIVE_READER_POLICY = {
    'models': PASSIVE_MODELS,
    'comparison': 'All listed parameters enabled; M defaults to 1; other omitted parameters default to 0',
    'units': 'L/W/P: SPICE SI to microns; A: SI to square microns; X/Y: PDK micron values; R/C/M unchanged',
}


def validate_passive(model, terminal_count, parameters, allow_unknown_parameters=False):
    definition = PASSIVE_MODELS[model]
    if terminal_count != len(definition['terminals']):
        raise ValueError(f"{model} requires terminals in {' '.join(definition['terminals'])} order")
    unknown = set(parameters) - set(definition['parameters'])
    if unknown and not allow_unknown_parameters:
        raise ValueError(f'{model}: unsupported parameters {sorted(unknown)}')


class ModelSpiceReader(kdb.NetlistSpiceReaderDelegate):
    """Interpret PDK MOS, resistor, and CSIO X-model calls as devices for LVS only."""
    def __init__(self, allow_unknown_parameters=False):
        super().__init__()
        self.allow_unknown_parameters = allow_unknown_parameters

    def wants_subcircuit(self, name):
        return name.upper() in MOS_MODELS or name.upper() in PASSIVE_MODELS

    def element(self, circuit, element, name, model, value, nets, parameters):
        if element == 'X' and model.upper() in MOS_MODELS:
            if len(nets) != 4:
                raise ValueError(f'{model} requires four terminals in D G S B order')
            unknown = set(parameters) - MOS_PARAMETERS
            if (unknown and not self.allow_unknown_parameters) or not {'L', 'W'}.issubset(parameters):
                raise ValueError(f'{model}: require L/W and only supported MOS parameters; unknown {sorted(unknown)}')
            # Native MOS reader applies SPICE SI-to-micron/area scaling and
            # connects D/G/S/B, including escaped node names.
            return super().element(circuit, 'M', name, model, value, nets,
                                   {key: amount for key, amount in parameters.items() if key in MOS_PARAMETERS})
        if element == 'X' and model.upper() in PASSIVE_MODELS:
            model = model.upper()
            validate_passive(model, len(nets), parameters, self.allow_unknown_parameters)
            definition = PASSIVE_MODELS[model]
            cls = circuit.netlist().device_class_by_name(model)
            if cls is None:
                constructors = {'F_RS': kdb.DeviceClassResistor,
                                'F_RR': kdb.DeviceClassResistorWithBulk,
                                'F_CSIO': kdb.DeviceClassCapacitorWithBulk}
                cls = constructors[model]()
                cls.name = model
                for parameter in definition['parameters']:
                    if not cls.has_parameter(parameter):
                        cls.add_parameter(kdb.DeviceParameterDefinition(
                            parameter, parameter, 1.0 if parameter == 'M' else 0.0, True))
                    cls.enable_parameter(parameter, True)
                if model == 'F_CSIO':
                    cls.clear_equivalent_terminal_ids()
                circuit.netlist().add(cls)
            device = circuit.create_device(cls, name)
            for terminal, net in zip(definition['terminals'], nets):
                device.connect_terminal(terminal, net)
            for parameter, amount in parameters.items():
                if parameter not in definition['parameters']:
                    continue  # Structural extraction validation only; SPICE bytes are retained.
                scale = 1e6 if parameter in ('L', 'W', 'P') else 1e12 if parameter == 'A' else 1
                device.set_parameter(parameter, float(amount) * scale)
            return True
        if self.allow_unknown_parameters:
            known = {'M': MOS_PARAMETERS, 'R': set(), 'C': set(),
                     'D': {'A', 'P'}, 'Q': {'AE', 'PE', 'AB', 'PB', 'AC', 'PC'}}
            if element in known:
                parameters = {key: amount for key, amount in parameters.items() if key in known[element]}
        return super().element(circuit, element, name, model, value, nets, parameters)

    def finish(self, netlist):
        super().finish(netlist)
        for cls in netlist.each_device_class():
            if isinstance(cls, kdb.DeviceClassMOS4Transistor):
                for parameter in MOS_PARAMETERS:
                    cls.enable_parameter(parameter, True)


def read_netlist(path, *, allow_unknown_parameters=False):
    """Fail closed on unsupported SPICE rather than permit implicit black boxes."""
    path = Path(path)
    text = path.read_text()
    if not text.strip():
        raise ValueError(f'Empty netlist: {path}')
    statements = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('*'):
            continue
        if line.startswith('+'):
            if not statements:
                raise ValueError(f'Orphan SPICE continuation at line {number}')
            statements[-1] += ' ' + line[1:]
        else:
            statements.append(line)
    definitions, references, device_count = set(), [], 0
    allowed_parameters = {'M': {'L', 'W', 'AS', 'AD', 'PS', 'PD'}, 'R': set(),
                          'C': set(), 'D': {'A', 'P'}, 'Q': {'AE', 'PE', 'AB', 'PB', 'AC', 'PC'}}
    for line in statements:
        words = line.split()
        head = words[0].upper()
        if head == '.SUBCKT':
            if len(words) < 2 or words[1].upper() in definitions:
                raise ValueError('Invalid or duplicate .SUBCKT: ' + line)
            definitions.add(words[1].upper())
        elif head in ('.ENDS', '.END', '.GLOBAL'):
            pass
        elif head.startswith('.'):
            raise ValueError('Unsupported SPICE directive (no implicit setup): ' + head)
        elif head.startswith('X'):
            parts = ModelSpiceReader().parse_element_components(line.split(None, 1)[1])
            if not parts.strings:
                raise ValueError('Missing subcircuit model: ' + line)
            model = parts.strings[-1].upper()
            if model in MOS_MODELS:
                if len(parts.strings) != 5:
                    raise ValueError(f'{model} requires four terminals in D G S B order')
                unknown = set(parts.parameters) - MOS_PARAMETERS
                if (unknown and not allow_unknown_parameters) or not {'L', 'W'}.issubset(parts.parameters):
                    raise ValueError(f'{model}: require L/W and only supported MOS parameters; unknown {sorted(unknown)}')
                device_count += 1
            elif model in PASSIVE_MODELS:
                validate_passive(model, len(parts.strings) - 1, parts.parameters, allow_unknown_parameters)
                device_count += 1
            else:
                # Parameters on X instances are valid SPICE. Let the reader
                # resolve the subcircuit and its parameters rather than reject
                # the instance merely because it is parameterized.
                references.append(model)
        elif head[0] in allowed_parameters:
            device_count += 1
            parameters = {name.upper() for name in re.findall(r'([A-Za-z][A-Za-z0-9_]*)\s*=', line)}
            unknown = parameters - allowed_parameters[head[0]]
            if unknown and not allow_unknown_parameters:
                raise ValueError(f'Unsupported device parameters {sorted(unknown)}: {line}')
        else:
            raise ValueError('Unsupported SPICE element: ' + head)
    missing = set(references) - definitions
    if missing:
        raise ValueError('Unresolved subcircuits/device models: ' + ', '.join(sorted(missing)))
    netlist = kdb.Netlist()
    netlist.read(str(path), kdb.NetlistSpiceReader(ModelSpiceReader(allow_unknown_parameters)))
    circuits = list(netlist.each_circuit())
    if not circuits:
        raise ValueError('Netlist contains no circuits')
    if not definitions.issubset({c.name.upper() for c in circuits}):
        raise ValueError('SPICE reader omitted a declared circuit')
    if sum(sum(1 for _ in c.each_device()) for c in circuits) != device_count:
        raise ValueError('SPICE reader omitted or transformed devices unexpectedly')
    if sum(sum(1 for _ in c.each_subcircuit()) for c in circuits) != len(references):
        raise ValueError('SPICE reader omitted or transformed subcircuit instances unexpectedly')
    return netlist


def counts(netlist):
    circuits = list(netlist.each_circuit())
    return dict(circuits=len(circuits), nets=sum(sum(1 for _ in c.each_net()) for c in circuits),
                devices=sum(sum(1 for _ in c.each_device()) for c in circuits))


def provenance(path):
    path = Path(path)
    manifest_path = path.parent / 'extraction_manifest.json'
    if not manifest_path.exists():
        return {'verified': False, 'reason': 'No extraction manifest'}
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('status') != 'success':
        raise ValueError(f'Extraction failed or is stale: {manifest_path}')
    if Path(manifest['output']).resolve() != path.resolve() or digest(path) != manifest['netlist_sha256']:
        raise ValueError(f'Stale or missing extracted netlist: {path}')
    source = Path(manifest['source'])
    if source.exists() and digest(source) != manifest['source_sha256']:
        raise ValueError(f'GDS changed since extraction: {source}')
    return {'verified': True, 'source_available': source.exists(), 'manifest': str(manifest_path),
            'rule': manifest.get('rule'), 'rule_sha256': manifest.get('rule_sha256')}
