#!/usr/bin/env python3
"""Refresh explicitly selected GDS library cells and report embedded-geometry XOR."""
from __future__ import annotations

from input_selection import add_input_arguments, selected_input, gds_inputs, protect_inputs, aliases, submission_path, report_destination

from urllib.parse import quote
import argparse
from fnmatch import fnmatchcase
import ast
from collections import Counter
from fractions import Fraction
import hashlib
import json
from math import gcd, lcm
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pya
import klayout.rdb as rdb

CONTEXT = {'$$$CONTEXT_INFO$$$', '$$$KLAYOUTCONTEXT$$$'}


def records(data):
    offset = 0
    while offset < len(data):
        if offset + 4 > len(data):
            raise ValueError('Truncated GDS record')
        size, kind = struct.unpack('>HH', data[offset:offset + 4])
        if size < 4 or size % 2 or offset + size > len(data):
            raise ValueError('Invalid GDS record length')
        yield kind, data[offset + 4:offset + size], data[offset:offset + size]
        offset += size


def text_record(kind, text):
    data = text.encode('ascii')
    data += b'\0' * (len(data) % 2)
    return struct.pack('>HH', len(data) + 4, kind) + data


def split_context(path):
    """Remove ONLY KLayout's metadata structures before the native GDS reader runs.

    Geometry is never parsed or recomputed here. Keep native context elements for
    KLayout to decode PCell parameters on a separate, explicitly selected read.
    """
    plain, contexts, block = [], [], []
    in_cell = False
    for kind, data, raw in records(path.read_bytes()):
        if kind == 0x0502:
            in_cell = True
            block = []
        if in_cell:
            block.append((kind, data, raw))
            if kind == 0x0700:
                name = next(d.rstrip(b'\0').decode('ascii') for k, d, _ in block if k == 0x0606)
                if name in CONTEXT:
                    contexts.extend(block)
                else:
                    plain.extend(r for _, _, r in block)
                in_cell = False
        else:
            plain.append(raw)
    if in_cell:
        raise ValueError('Unterminated GDS structure')
    identities, element = {}, []
    for kind, data, raw in contexts:
        if kind in (0x0A00, 0x0B00):
            element = []
        element.append((kind, data, raw))
        if kind == 0x1100:
            names = [d.rstrip(b'\0').decode('ascii') for k, d, _ in element if k == 0x1206]
            props = [d.rstrip(b'\0').decode('ascii') for k, d, _ in element if k == 0x2C06]
            lib = next((p[4:] for p in props if p.startswith('LIB=')), None)
            cell = next((p[5:] for p in props if p.startswith('CELL=')), None)
            pc = next((p[6:] for p in props if p.startswith('PCELL=')), None)
            if names and (lib or pc):
                if names[0] in identities:
                    raise ValueError(f'Duplicate saved identity: {names[0]}')
                identities[names[0]] = dict(library=lib, cell=pc or cell, pcell=bool(pc),
                                           parameters=[p for p in props if p.startswith('P(')],
                                           element=list(element))
    return b''.join(plain), identities


def read_plain(path):
    data, identities = split_context(Path(path))
    with tempfile.TemporaryDirectory() as directory:
        stripped = Path(directory) / 'plain.gds'
        stripped.write_bytes(data)
        layout = pya.Layout()
        layout.read(str(stripped))
    if any(c.is_library_cell() or c.is_pcell_variant() for c in layout.each_cell()):
        raise ValueError('Plain read unexpectedly resolved library context')
    return layout, identities


def mapping_options(values, cell=False):
    result = {}
    for value in values:
        source, sep, target = value.partition('->')
        if not sep or not source or not target or '->' in target:
            raise ValueError(f'Invalid mapping: {value}; expected ORIGINAL->DESTINATION (replace ORIGINAL with DESTINATION)')
        if cell and ('/' not in target or not all(target.split('/', 1))):
            raise ValueError(f'Invalid cell destination: {target}; expected LIBRARY/CELL')
        if source in result and result[source] != target:
            raise ValueError(f'Conflicting mapping for {source}')
        result[source] = target
    return result


def load_pdk_libraries(pdk_root, additions):
    macro = pdk_root / 'libs.tech/klayout/tech/pymacros/TR-1um_libraries.lym'
    source = ET.parse(macro).getroot().findtext('text')
    if not source:
        raise ValueError(f'No Python source in {macro}')
    namespace = {'__file__': str(macro), '__name__': '__main__'}
    exec(compile(source, str(macro), 'exec'), namespace)
    sources = {entry['name']: str(pdk_root / 'libs.tech/klayout/libraries' / entry['gds'])
               for entry in namespace.get('libraries', [])}
    sources['TR-1um'] = str(macro)
    for entry in additions:
        name, sep, filename = entry.partition('=')
        if not sep or not name or not filename:
            raise ValueError('--library requires NAME=GDS_PATH')
        if pya.Library.library_by_name(name, 'TR-1um') is not None:
            raise ValueError(f'Duplicate library: {name}')
        lib = pya.Library()
        lib.layout().read(str(Path(filename).resolve()))
        lib.add_technology('TR-1um')
        lib.register(name)
        sources[name] = str(Path(filename).resolve())
    return sources


def library_catalog(technology='TR-1um'):
    return {name: lib for name in sorted(pya.Library.library_names())
            if (lib := pya.Library.library_by_name(name, technology)) is not None}


def known_pcell_base(name, catalog):
    base = pcell_base(name)
    return any(base in lib.layout().pcell_names() for lib in catalog.values())


def classify_pcells(layout, identities, catalog):
    """Recognize flattened/generated cells whose context no longer says PCELL.

    A suffix alone is insufficient: require a known registered declaration.
    Missing saved parameters never authorize regeneration from guessed values.
    """
    for cell in layout.each_cell():
        identity = identities.get(cell.name)
        base = pcell_base((identity or {}).get('cell') or cell.name)
        if not (identity or {}).get('pcell') and known_pcell_base(base, catalog):
            identities[cell.name] = dict(identity or {}, library=(identity or {}).get('library'),
                                        cell=base, pcell=True, parameters=[], inferred=True)
    return identities


def static_candidates(catalog, name, *, ignore_suffix=False):
    comparison = name.split('$', 1)[0] if ignore_suffix else name
    return sorted({f'{libname}/{cell.name}'
                   for libname, lib in catalog.items() for cell in lib.layout().each_cell()
                   if (cell.name.split('$', 1)[0] if ignore_suffix else cell.name) == comparison
                   and not cell.is_pcell_variant() and not known_pcell_base(cell.name, catalog)})


def expand_cell_mappings(layout, identities, cell_maps):
    """Expand globs on original eligible names; never resolve conflicts by order."""
    expanded = {}
    for cell in layout.each_cell():
        if cell.name in identities:
            continue
        patterns = sorted(pattern for pattern in cell_maps if fnmatchcase(cell.name, pattern))
        destinations = {cell_maps[pattern] for pattern in patterns}
        if len(destinations) > 1:
            raise ValueError(f'Conflicting --replace-cell patterns for {cell.name}: {patterns}')
        if patterns:
            expanded[cell.name] = (cell_maps[patterns[0]], patterns)
    return expanded


def layouts_match(first, second):
    """Compare filled geometry per layer in cell-local physical coordinates."""
    layouts = (first.layout(), second.layout())
    units = [Fraction(str(layout.dbu)) for layout in layouts]
    denominator = lcm(*(unit.denominator for unit in units))
    grid = Fraction(gcd(*(int(unit * denominator) for unit in units)), denominator)
    layers = sorted({(layout.get_info(i).layer, layout.get_info(i).datatype)
                     for layout in layouts for i in layout.layer_indices()})
    for layer, datatype in layers:
        regions = []
        for cell, layout, unit in zip((first, second), layouts, units):
            index = layout.find_layer(layer, datatype)
            region = pya.Region(cell.begin_shapes_rec(index)) if index is not None else pya.Region()
            factor = int(unit / grid)
            box = region.bbox()
            if not box.empty() and max(abs(v) for v in (box.left, box.right, box.top, box.bottom)) * factor >= 2**31:
                # An unrepresentable comparison must never select a candidate.
                return False
            region.transform(pya.ICplxTrans(factor, 0, False, 0, 0))
            region.merge()
            regions.append(region)
        if not (regions[0] ^ regions[1]).is_empty():
            return False
    return True


def candidate_data_comparison(first, second):
    """Compare hierarchy data on an exact grid, independently of cell names."""
    try:
        if first is None or second is None:
            raise ValueError('Candidate cell unavailable')
        units = [Fraction(str(cell.layout().dbu)) for cell in (first, second)]
        denominator = lcm(*(unit.denominator for unit in units))
        grid = Fraction(gcd(*(int(unit * denominator) for unit in units)), denominator)
        if grid <= 0:
            raise ValueError('Invalid database units')

        def signature(root, factor):
            cache, active = {}, set()
            def coordinate(value):
                result = value * factor
                if abs(result) >= 2**31:
                    raise ValueError('Data cannot be represented on the exact comparison grid')
                return result
            def properties(obj):
                return repr(sorted(obj.properties().items(), key=repr))
            def visit(cell):
                index = cell.cell_index()
                if index in active:
                    raise ValueError('Cyclic cell hierarchy')
                if index in cache:
                    return cache[index]
                active.add(index)
                layout = cell.layout()
                shapes, instances = [], []
                scale = pya.ICplxTrans(factor, 0, False, 0, 0)
                for layer in layout.layer_indices():
                    info = layout.get_info(layer)
                    for shape in cell.shapes(layer):
                        bounds = shape.bbox()
                        for value in (bounds.left, bounds.bottom, bounds.right, bounds.top):
                            coordinate(value)
                        kind = next((kind for kind in ('box', 'polygon', 'path', 'text', 'edge')
                                     if getattr(shape, 'is_' + kind)()), None)
                        if kind is None:
                            raise ValueError('Unsupported shape type in data comparison')
                        geometry = getattr(shape, kind).transformed(scale)
                        shapes.append((info.layer, info.datatype, info.name, kind,
                                       geometry.to_s(), properties(shape)))
                for inst in cell.each_inst():
                    trans = inst.cplx_trans
                    placement = (trans.mag, trans.angle, trans.is_mirror(),
                                 coordinate(trans.disp.x), coordinate(trans.disp.y))
                    array = (coordinate(inst.a.x), coordinate(inst.a.y),
                             coordinate(inst.b.x), coordinate(inst.b.y), inst.na, inst.nb)
                    instances.append((visit(layout.cell(inst.cell_index)), placement, array, properties(inst)))
                result = hashlib.sha256(repr((sorted(shapes), sorted(instances), properties(cell))).encode()).hexdigest()
                active.remove(index)
                cache[index] = result
                return result
            return visit(root)

        return {'modified': signature(first, int(units[0] / grid)) != signature(second, int(units[1] / grid))}
    except (ValueError, RuntimeError, OverflowError, AttributeError, TypeError) as exc:
        return {'modified': None, 'reason': str(exc)}


def narrow_layout_candidates(cell, candidates, catalog):
    if len(candidates) < 2:
        return candidates
    matches = []
    for candidate in candidates:
        library, name = candidate.split('/', 1)
        if layouts_match(cell, catalog[library].layout().cell(name)):
            matches.append(candidate)
    return matches if len(matches) == 1 else candidates


def pcell_base(name):
    return re.sub(r'(?:\$[0-9]+)+$', '', name)


def pcell_mapping_options(values):
    normalized = []
    for value in values:
        source, sep, target = value.partition('->')
        filename, colon, name = source.partition(':')
        if not sep or not colon or not filename or not name or Path(filename).is_absolute() or ".." in Path(filename).parts:
            raise ValueError('--replace-pcell requires FILE.gds:BASE->LIBRARY/DECLARATION')
        normalized.append(f'{filename}:{pcell_base(name)}->{target}')
    return mapping_options(normalized, cell=True)


def pcell_usage(identities, selected, replaced, catalog):
    groups = {}
    for local, identity in identities.items():
        if identity['pcell']:
            key = (identity['library'], pcell_base(identity['cell'] or local))
            groups.setdefault(key, set()).add(local)
    libraries = {}
    for (library, base), variants in groups.items():
        row = libraries.setdefault(library, dict(library=library,
            available=None if library is None else library in catalog,
            used=0, selected=0, fully_replaced=0, partially_replaced=0,
            preserved=0, unresolved_selected=0, base_cells=[]))
        row['base_cells'].append(base)
        row['base_cells'].sort()
        row['used'] += 1
        chosen = variants & selected
        done = variants & replaced
        row['selected'] += bool(chosen)
        row['fully_replaced' if done == variants else 'partially_replaced' if done else 'preserved'] += 1
        row['unresolved_selected'] += bool(chosen - done)
    return [libraries[k] for k in sorted(libraries, key=lambda k: k or '')]


def aggregate_pcell_usage(files):
    groups = {}
    for file in files:
        for usage in file.get('pcell_usage', []):
            row = groups.setdefault(usage['library'], dict(library=usage['library'], available=usage['available']))
            for key, value in usage.items():
                if key == 'base_cells':
                    row[key] = sorted(set(row.get(key, [])) | set(value))
                elif key not in ('library', 'available'):
                    row[key] = row.get(key, 0) + value
    return [groups[k] for k in sorted(groups, key=lambda k: k or '')]


def decode_parameter(encoded):
    if encoded in ('true', 'false', 'nil'):
        return {'true': True, 'false': False, 'nil': None}[encoded]
    if re.fullmatch(r'#[lu]?[-+0-9]+', encoded):
        return int(encoded.lstrip('#lu'))
    if re.fullmatch(r'##[-+0-9.eE]+', encoded):
        return float(encoded[2:])
    if encoded.startswith("'"):
        return ast.literal_eval(encoded)
    if encoded.startswith('[layer:') and encoded.endswith(']'):
        return pya.LayerInfo.from_string(encoded[7:-1])
    raise ValueError(f'Cannot verify saved PCell parameter: {encoded}')


def resolve_pcell(source, identity, destination, catalog, declaration_name=None):
    """Generate from a registered base declaration, never a stored variant."""
    if identity.get('inferred'):
        raise ValueError('Generated PCell has no saved parameters; embedded geometry preserved')
    declaration_name = declaration_name or pcell_base(identity['cell'])
    library = catalog[destination]
    declaration = library.layout().pcell_declaration(declaration_name)
    if declaration is None or declaration_name != pcell_base(declaration_name):
        raise ValueError('Destination must be a registered base PCell declaration')
    supplied = {p[2:p.index(')=')]: decode_parameter(p.split(')=', 1)[1]) for p in identity['parameters']}
    parameters = declaration.get_parameters()
    supported = {p.name for p in parameters}
    if supplied.keys() != supported:
        raise ValueError('Saved PCell parameters do not match destination declaration')
    owner = pya.Layout()
    owner.dbu = library.layout().dbu
    index = owner.add_pcell_variant(library, library.layout().pcell_id(declaration_name),
                                    [supplied[p.name] for p in parameters])
    cell = owner.cell(index)
    if cell.pcell_parameters_by_name() != supplied:
        raise ValueError('PCell parameters were coerced or not reproduced')
    return owner, cell


def cell_signature(cell):
    layout = cell.layout()
    shapes = []
    for layer in layout.layer_indices():
        info = layout.get_info(layer)
        for shape in cell.shapes(layer):
            shapes.append((info.layer, info.datatype, shape.to_s(), repr(sorted(shape.properties().items(), key=repr))))
    instances = []
    for inst in cell.each_inst():
        array = inst.cell_inst.dup()
        array.cell_index = 0
        instances.append((layout.cell(inst.cell_index).name, array.to_s(), repr(sorted(inst.properties().items(), key=repr))))
    return hashlib.sha256(repr((sorted(shapes), sorted(instances), sorted(cell.properties().items(), key=repr))).encode()).hexdigest()


def change_accounting(before, after):
    old = {c.name: cell_signature(c) for c in before.each_cell()}
    new = {c.name: cell_signature(c) for c in after.each_cell()}
    modified = sorted(n for n in old.keys() & new.keys() if old[n] != new[n])
    indirect = set()
    for name in modified:
        cell = after.cell(name)
        todo = list(cell.each_parent_cell())
        while todo:
            parent = after.cell(todo.pop())
            if parent.name not in indirect:
                indirect.add(parent.name)
                todo.extend(parent.each_parent_cell())
    def geometry_changed(name):
        first, second = before.cell(name), after.cell(name)
        if first is None or second is None:
            return True
        layers = {(l.get_info(i).layer, l.get_info(i).datatype)
                  for l in (before, after) for i in l.layer_indices()}
        for layer, datatype in layers:
            regions = []
            for layout, cell in ((before, first), (after, second)):
                index = layout.find_layer(layer, datatype)
                regions.append(pya.Region(cell.begin_shapes_rec(index)) if index is not None else pya.Region())
            if not (regions[0] ^ regions[1]).is_empty():
                return True
        return False
    indirect = {n for n in indirect - set(modified) if geometry_changed(n)}
    return dict(modified=modified, added=sorted(new.keys() - old.keys()),
                removed=sorted(old.keys() - new.keys()),
                indirectly_affected=sorted(indirect - set(modified) - (new.keys() - old.keys())))


def parameter_identity(library, base, parameters):
    def freeze(value):
        if isinstance(value, bool):
            return ('bool', value)
        if isinstance(value, (int, float, str)) or value is None:
            return value
        if isinstance(value, (tuple, list)):
            return tuple(freeze(v) for v in value)
        return (type(value).__name__, str(value))
    return library, pcell_base(base), tuple(sorted((k, freeze(v)) for k, v in parameters.items()))


def replace_selected(layout, selections, identities=None, catalog=None, output_names=None, collision_replacements=None, name_overrides=None):
    """Plan destination names, reuse equal embedded trees, then redirect instances."""
    identities, catalog = identities or {}, catalog or {}
    output_names = output_names if output_names is not None else {}
    collision_replacements = collision_replacements if collision_replacements is not None else []
    name_overrides = dict(name_overrides or {})
    original = {c.name: c for c in layout.each_cell()}
    selected_indices = {original[n].cell_index() for n in selections}
    comparisons = {}

    def compare(a, b):
        key = (id(a.layout()), a.cell_index(), id(b.layout()), b.cell_index())
        if key not in comparisons:
            comparisons[key] = candidate_data_comparison(a, b)
        return comparisons[key]

    stable_cache = {}

    def stable(cell, visiting=None):
        visiting = set() if visiting is None else visiting
        if cell.cell_index() in visiting:
            raise ValueError('Cyclic input hierarchy')
        index = cell.cell_index()
        if index not in stable_cache:
            if index in selected_indices:
                stable_cache[index] = compare(cell, selections[cell.name][1])['modified'] is False
            else:
                stable_cache[index] = all(stable(layout.cell(i.cell_index), visiting | {index}) for i in cell.each_inst())
        return stable_cache[index]

    def existing_variant_matches(candidate, source):
        identity = identities.get(candidate.name, {})
        if not identity.get('pcell') or identity.get('inferred'):
            return False
        try:
            parameters = {p[2:p.index(')=')]: decode_parameter(p.split(')=', 1)[1]) for p in identity['parameters']}
            library = source.pcell_library() or source.layout().library()
            return parameter_identity(identity['library'], identity['cell'], parameters) == parameter_identity(
                library.name() if library else None, source.pcell_name(), source.pcell_parameters_by_name())
        except (ValueError, KeyError):
            return False

    def same_destination(first, second):
        if first.is_pcell_variant() != second.is_pcell_variant():
            return False
        if first.is_pcell_variant():
            def identity(cell):
                library = cell.pcell_library() or cell.layout().library()
                return parameter_identity(library.name() if library else None,
                                          cell.pcell_name(), cell.pcell_parameters_by_name())
            if identity(first) != identity(second):
                return False
        return compare(first, second)['modified'] is False

    # Validate every source before allocating names or clearing any cells.
    original_top_indices = {c.cell_index() for c in layout.top_cells()}
    groups = {}
    for name, (owner, source) in sorted(selections.items()):
        check = compare(source, source)
        if check['modified'] is None and 'Cyclic' in check.get('reason', ''):
            raise ValueError(check['reason'])
        desired = name_overrides.get(name, pcell_base(source.pcell_name()) if source.is_pcell_variant() else source.name)
        if source.is_pcell_variant():
            base, number = desired, 0
            while ((desired in groups and not same_destination(groups[desired][0][1], source))
                   or (desired in original and desired not in selections and
                       (not existing_variant_matches(original[desired], source)
                        or compare(original[desired], source)['modified'] is not False))):
                number += 1
                desired = f'{base}${number}'
        if desired in groups and not same_destination(groups[desired][0][1], source):
            raise ValueError(f'Conflicting replacement definitions for destination {desired}')
        groups.setdefault(desired, []).append((name, source))
        output_names[name] = desired
    for desired, entries in groups.items():
        existing = original.get(desired)
        if existing is not None and desired not in selections:
            if not stable(existing) or compare(existing, entries[0][1])['modified'] is not False:
                # Search every static definition, not just same-name candidates.
                matches = []
                identity = identities.get(desired, {})
                if stable(existing) and not identity.get('pcell') and not known_pcell_base(desired, catalog):
                    for library_name, library in sorted(catalog.items()):
                        owner = library.layout()
                        for candidate in sorted(owner.each_cell(), key=lambda c: c.name):
                            if candidate.is_pcell_variant() or known_pcell_base(candidate.name, catalog):
                                continue
                            if compare(existing, candidate)['modified'] is False:
                                matches.append((library_name, candidate.name, owner, candidate))
                if not matches:
                    raise ValueError(f'Destination name collision: {desired} belongs to differing unselected data; '
                                     'no exact static-cell data match in available libraries')
                matches.sort(key=lambda m: (m[1] != desired, m[0], m[1]))
                library_name, cell_name, owner, candidate = matches[0]
                # Reserve a separate local identity when the library name is occupied.
                output_name = cell_name
                reserved = set(original) | set(groups) | set(name_overrides.values())
                suffix = 0
                while output_name in reserved:
                    suffix += 1
                    output_name = f'{cell_name}${suffix}'
                collision_replacements.append(dict(
                    local_cell=desired, original_library=identity.get('library'),
                    original_cell=identity.get('cell') or desired,
                    destination_library=library_name, destination_cell=cell_name,
                    output_cell=output_name, reason='collision-library-match',
                    action='replaced', modified=False,
                    matching_libraries=[f'{m[0]}/{m[1]}' for m in matches]))
                expanded = dict(selections, **{desired: (owner, candidate)})
                name_overrides[desired] = output_name
                output_names.clear()
                return replace_selected(layout, expanded, identities, catalog, output_names,
                                        collision_replacements, name_overrides)

    stable_originals = [c for n, c in sorted(original.items()) if n not in selections and stable(c)]

    # Vacate selected names together, so swaps and many-to-one mappings are safe.
    for name in sorted(selections):
        original[name].name = layout.unique_cell_name('__replacement_old')
    roots, targets = {}, {}
    for desired, entries in sorted(groups.items()):
        targets[desired] = original[desired] if desired in original and desired not in selections else layout.create_cell(desired)
        for name, source in entries:
            roots[(id(selections[name][0]), source.cell_index())] = targets[desired]
    hidden = {n for n, i in identities.items() if i['pcell'] and n not in selections}
    imported, dependencies, variants = {}, [], {}
    active, built = set(), set()
    generated_layouts, variant_identities = [], {}

    def variant_record(child, action, embedded=False):
        library = child.pcell_library() or child.layout().library() if child.is_pcell_variant() else None
        libname = library.name() if library is not None else None
        base = pcell_base(child.pcell_name() if child.is_pcell_variant() else child.name)
        key = (id(child.layout()), child.cell_index())
        variants[key] = dict(library=libname, base_cell=base, action=action, embedded_without_parameters=embedded)

    def pcell_compatible(candidate, child):
        library = child.pcell_library() or child.layout().library()
        wanted = parameter_identity(library.name() if library else None, child.pcell_name(), child.pcell_parameters_by_name())
        if candidate.cell_index() in variant_identities:
            return variant_identities[candidate.cell_index()] == wanted
        return existing_variant_matches(candidate, child)

    def dependency(child, owner, inherited_hidden=False):
        key = (id(owner), child.cell_index())
        if key in active:
            raise ValueError('Cyclic replacement hierarchy')
        if key in roots:
            dest = roots[key]
            build(owner, child, dest)
            return dest
        if key in imported:
            return imported[key]
        live = child.is_pcell_variant()
        embedded = not live and known_pcell_base(child.name, catalog)
        conceal = inherited_hidden or live or embedded
        candidates = sorted(stable_originals, key=lambda c: (c.name != child.name, c.name))
        candidates += sorted({c.cell_index(): c for c in imported.values() if c.cell_index() in built}.values(), key=lambda c: c.name)
        reason = 'no equivalent existing definition'
        dest = None
        for candidate in candidates:
            if candidate.cell_index() in original_top_indices:
                continue  # Reuse must not turn an unrelated original top into a dependency.
            if live and not pcell_compatible(candidate, child):
                continue
            comparison = compare(candidate, child)
            if comparison['modified'] is False:
                dest = candidate
                break
            if comparison['modified'] is None:
                reason = 'equivalence unavailable: ' + comparison['reason']
        action = 'reused' if dest is not None else 'imported'
        if dest is None:
            base = pcell_base(child.pcell_name()) if live else child.name
            dest = layout.create_cell(layout.unique_cell_name(base))
            imported[key] = dest
            if live:
                library = child.pcell_library() or child.layout().library()
                if library is None:
                    raise ValueError('Parent PCell dependency has no registered library declaration')
                params = child.pcell_parameters_by_name()
                base = pcell_base(child.pcell_name())
                declaration = library.layout().pcell_declaration(base)
                generated = pya.Layout()
                generated.dbu = library.layout().dbu
                index = generated.add_pcell_variant(library, library.layout().pcell_id(base),
                                                    [params[p.name] for p in declaration.get_parameters()])
                fresh = generated.cell(index)
                if fresh.pcell_parameters_by_name() != params:
                    raise ValueError('Parent PCell parameters were not reproduced')
                generated_layouts.append(generated)
                variant_identities[dest.cell_index()] = parameter_identity(library.name(), base, params)
                build(generated, fresh, dest, conceal)
            else:
                build(owner, child, dest, conceal)
        else:
            imported[key] = dest
        if conceal:
            hidden.add(dest.name)
            if live or embedded:
                variant_record(child, 'reused' if action == 'reused' else 'created', embedded)
        else:
            dependencies.append(dict(source_cell=child.name, output_cell=dest.name, action=action,
                                     reason='equivalent recursive data' if action == 'reused' else reason))
        return dest

    def build(owner, source, target, conceal=False):
        key = (id(owner), source.cell_index())
        if key in active:
            raise ValueError('Cyclic replacement hierarchy')
        if target.cell_index() in built or target in stable_originals:
            return
        active.add(key)
        target.set_properties(source.properties())
        target.copy_shapes(source)
        for inst in source.each_inst():
            dest = dependency(owner.cell(inst.cell_index), owner, conceal)
            array = inst.dcell_inst.dup()
            array.cell_index = dest.cell_index()
            target.insert(array).set_properties(inst.properties())
        active.remove(key)
        built.add(target.cell_index())

    for desired, entries in sorted(groups.items()):
        name, source = entries[0]
        build(selections[name][0], source, targets[desired])
    redirects = {original[n].cell_index(): targets[output_names[n]].cell_index() for n in selections}
    for cell in list(layout.each_cell()):
        if cell.cell_index() in selected_indices:
            continue
        for inst in list(cell.each_inst()):
            if inst.cell_index in redirects:
                inst.cell_index = redirects[inst.cell_index]
    for index in selected_indices:
        layout.delete_cell(index)
    grouped = {}
    for record in variants.values():
        key = record['library'], record['base_cell']
        row = grouped.setdefault(key, dict(library=key[0], base_cell=key[1], created=0, reused=0, embedded_without_parameters=0))
        row[record['action']] += 1
        row['embedded_without_parameters'] += bool(record.get('embedded_without_parameters')) and record['action'] == 'created'
    return dependencies, list(grouped.values()), hidden


def xor_report(before_path, after_path, report_path, top_mapping=None):
    """Called in a fresh Python process; context is stripped before either read."""
    before, _ = read_plain(before_path)
    after, _ = read_plain(after_path)
    units = [Fraction(str(l.dbu)) for l in (before, after)]
    denominator = lcm(*(u.denominator for u in units))
    grid = Fraction(gcd(*(int(u * denominator) for u in units)), denominator)
    factors = [int(u / grid) for u in units]
    report = rdb.ReportDatabase('Library replacement XOR')
    before_tops = {c.name for c in before.top_cells()}
    after_tops = {c.name for c in after.top_cells()}
    mapping = top_mapping or {}
    pairs = [(name, mapping.get(name, name)) for name in sorted(before_tops)]
    paired = {b for _, b in pairs}
    pairs += [(name, name) for name in sorted(after_tops - paired - before_tops)]
    tops = [a for a, _ in pairs]
    missing = [dict(original_top=a, output_top=b, missing_from='before' if a not in before_tops else 'after')
               for a, b in pairs if a not in before_tops or b not in after_tops]
    if len(tops) == 1:
        report.top_cell_name = tops[0]
    layers = sorted({(l.get_info(i).layer, l.get_info(i).datatype)
                     for l in (before, after) for i in l.layer_indices()})
    categories, breakdown = {}, []
    for name, output_name in pairs:
        rc = report.create_cell(name)
        for layer, datatype in layers:
            regions = []
            for layout, factor, cell_name, top_names in zip((before, after), factors, (name, output_name), (before_tops, after_tops)):
                cell = layout.cell(cell_name) if cell_name in top_names else None
                index = layout.find_layer(layer, datatype)
                region = pya.Region()
                if cell is not None and index is not None:
                    region = pya.Region(cell.begin_shapes_rec(index))
                    box = region.bbox()
                    if not box.empty() and max(abs(v) for v in (box.left, box.right, box.top, box.bottom)) * factor >= 2**31:
                        raise ValueError('Exact common XOR grid exceeds supported coordinate range')
                    region.transform(pya.ICplxTrans(factor, 0, False, 0, 0))
                    region.merge()
                regions.append(region)
            difference = regions[0] ^ regions[1]
            difference.merge()
            count = 0
            area = 0.0
            for polygon in difference.each():
                key = (layer, datatype)
                if key not in categories:
                    categories[key] = report.create_category(f'XOR {layer}/{datatype}')
                item = report.create_item(rc.rdb_id(), categories[key].rdb_id())
                item.add_value(polygon.to_dtype(float(grid)))
                count += 1
                area += polygon.area() * float(grid)**2
            if count:
                breakdown.append(dict(top_cell=name, output_top_cell=output_name, layer=layer, datatype=datatype, markers=count, area_um2=area))
    report.save(str(report_path))
    return dict(report=Path(report_path).name, markers=sum(r['markers'] for r in breakdown),
                area_um2=sum(r['area_um2'] for r in breakdown), breakdown=breakdown, top_mapping=mapping, missing_tops=missing)


def publish_pair(staged, destinations):
    """Rollback already published members if replacing a later member fails."""
    backups, published = {}, []
    try:
        for source, target in zip(staged, destinations):
            if target.exists():
                backup = source.with_name(source.name + '.backup')
                target.replace(backup)
                backups[target] = backup
            source.replace(target)
            published.append(target)
    except Exception:
        for target in published:
            target.unlink()
        for target, backup in backups.items():
            backup.replace(target)
        raise


def remove_empty_cells(layout):
    """Delete recursively empty cells; TR-1um prBoundary is not drawing content."""
    empty, active = {}, set()

    def is_empty(cell):
        index = cell.cell_index()
        if index in active:
            raise ValueError('Cyclic cell hierarchy during empty-cell cleanup')
        if index in empty:
            return empty[index]
        if cell.is_ghost_cell():
            return False  # Missing definitions must still trigger normal validation.
        active.add(index)
        has_content = any(not cell.shapes(i).is_empty() for i in layout.layer_indices()
                          if (layout.get_info(i).layer, layout.get_info(i).datatype) != (235, 0))
        children_empty = all(is_empty(layout.cell(i.cell_index)) for i in cell.each_inst())
        active.remove(index)
        empty[index] = not has_content and children_empty
        return empty[index]

    doomed = {c.cell_index(): c.name for c in layout.each_cell() if is_empty(c)}
    for cell in list(layout.each_cell()):
        for inst in list(cell.each_inst()):
            if inst.cell_index in doomed:
                inst.delete()
    for index in doomed:
        layout.delete_cell(index)
    return sorted(doomed.values())


def process_file(source, output, catalog, library_maps, cell_maps, replace_plain, result=None, pcell_maps=None):
    before, identities = read_plain(source)
    layout, _ = read_plain(source)
    identities = classify_pcells(before, identities, catalog)
    result = {} if result is None else result
    result.update(input=str(source), output=str(output / source.name), status='failed',
                  warnings=[], errors=[], original_cells=before.cells(), replacements=[],
                  library_issues=[], non_library_candidates=[], dependencies=[],
                  changes=dict(modified=[], added=[], removed=[], indirectly_affected=[]),
                  used_cell_mappings=[], used_library_mappings=[],
                  preexisting_output=(output / source.name).exists())
    result['empty_cells_removed'] = remove_empty_cells(layout)
    removed_empty = set(result['empty_cells_removed'])
    pcell_maps = pcell_maps or {}
    chosen = {name for name, identity in identities.items() if identity['pcell']
              and f'{source.name}:{pcell_base(identity["cell"] or name)}' in pcell_maps}
    protected = {name for name, identity in identities.items() if identity['pcell']} - chosen
    result['used_pcell_mappings'] = sorted({f'{source.name}:{pcell_base(identities[n]['cell'] or n)}' for n in chosen})
    result['pcell_usage'] = pcell_usage(identities, chosen, set(), catalog)
    for selector in pcell_maps:
        filename, base = selector.split(':', 1)
        if filename == source.name and any(pcell_base(c.name) == base and not identities.get(c.name, {}).get('pcell', False) for c in before.each_cell()):
            if not any(pcell_base(identities[n]['cell'] or n) == base for n in chosen):
                raise ValueError('PCell selection identifies a non-PCell source')
    expanded_cells = expand_cell_mappings(layout, identities, cell_maps)
    selections = {}
    for name in sorted(identities):
        if name in removed_empty:
            continue
        identity = identities[name]
        if identity['pcell'] and name not in chosen:
            if before.cell(name) is None or before.cell(name).is_ghost_cell():
                raise ValueError('An unselected PCell has no embedded definition')
            continue
        if before.cell(name) is None or before.cell(name).is_ghost_cell():
            raise ValueError(f'No embedded definition for saved reference {name}')
        old = identity['library']
        destination_cell = identity['cell']
        if identity['pcell']:
            selector = f'{source.name}:{pcell_base(identity["cell"] or name)}'
            destination, destination_cell = pcell_maps[selector].split('/', 1)
        else:
            destination = library_maps.get(old, old)
        if not identity['pcell'] and old in library_maps:
            result['used_library_mappings'].append(old)
        candidates = static_candidates(catalog, identity['cell']) if identity['cell'] else []
        issue = dict(original_library=old, local_cell=name, saved_cell=identity['cell'],
                     candidates=candidates, available=old in catalog, reason='', action='preserved')
        try:
            if destination not in catalog:
                raise ValueError('Original library unavailable; no authorized destination')
            if identity['pcell']:
                owner, cell = resolve_pcell(source, identity, destination, catalog, destination_cell)
            else:
                owner = catalog[destination].layout()
                cell = owner.cell(identity['cell'])
                if cell is None:
                    raise ValueError('Destination cell is missing')
            selections[name] = (owner, cell)
            result['replacements'].append(dict(local_cell=name, original_library=old,
                original_cell=identity['cell'], destination_library=destination,
                destination_cell=destination_cell, reason='explicit-pcell-mapping' if identity['pcell'] else 'explicit-library-mapping' if old in library_maps else 'same-name',
                action='replaced', modified=False))
            issue['action'] = 'replaced'
        except (ValueError, RuntimeError) as exc:
            issue['reason'] = str(exc)
            if destination not in catalog and old not in library_maps:
                message = f'Original library unavailable {old}; no authorized destination.'
            else:
                message = f'{name}: {exc}'
            if message not in result['warnings']:
                result['warnings'].append(message)
        if not issue['available'] or issue['reason']:
            result['library_issues'].append(issue)
    for cell in sorted(before.each_cell(), key=lambda c: c.name):
        if cell.name in removed_empty or cell.name in identities:
            continue
        named_candidates = static_candidates(catalog, cell.name, ignore_suffix=True)
        candidates = narrow_layout_candidates(cell, named_candidates, catalog)
        layout_matched = len(named_candidates) > 1 and len(candidates) == 1
        explicit, matched_patterns = expanded_cells.get(cell.name, (None, []))
        if not candidates and not explicit:
            continue
        target = explicit or (candidates[0] if replace_plain and len(candidates) == 1 else None)
        comparisons = {candidate: candidate_data_comparison(cell, catalog[candidate.split('/', 1)[0]].layout().cell(candidate.split('/', 1)[1]))
                       for candidate in candidates}
        record = dict(local_cell=cell.name, candidates=candidates, candidate_comparisons=comparisons, selected=target, matched_patterns=matched_patterns,
                      action='replaced' if target else 'preserved',
                      reason='explicit-cell-mapping' if explicit else 'unique-layout-match' if layout_matched else 'unique-name' if target else 'ambiguous' if len(candidates) > 1 else 'replacement-disabled')
        result['non_library_candidates'].append(record)
        if explicit:
            result['used_cell_mappings'].extend(matched_patterns)
        if target:
            libname, cellname = target.split('/', 1)
            owner = catalog[libname].layout()
            selections[cell.name] = (owner, owner.cell(cellname))
            result['replacements'].append(dict(local_cell=cell.name, original_library=None,
                original_cell=cell.name, destination_library=libname, destination_cell=cellname,
                reason=record['reason'], matched_patterns=matched_patterns, action='replaced', modified=False))
    protected_indices = {before.cell(n).cell_index() for n in protected}
    protected_tree = set(protected_indices)
    for index in protected_indices:
        protected_tree.update(before.cell(index).called_cells())
    for name, (owner, replacement) in list(selections.items()):
        original = before.cell(name)
        original_tree = set(original.called_cells()) | {original.cell_index()}
        destination_tree = [replacement] + [owner.cell(i) for i in replacement.called_cells()]
        if (original.cell_index() in protected_tree
                or (replacement.is_pcell_variant() and name not in chosen)):
            del selections[name]
            reason = 'Replacement skipped to preserve unselected PCell data'
            result['warnings'].append(reason)
            result['replacements'] = [r for r in result['replacements'] if r['local_cell'] != name]
            if name in identities and not any(r['local_cell'] == name for r in result['library_issues']):
                identity = identities[name]
                result['library_issues'].append(dict(original_library=identity['library'], local_cell=name,
                    saved_cell=identity['cell'], candidates=[], available=identity['library'] in catalog,
                    reason=reason, action='preserved'))
            for issue in result['library_issues']:
                if issue['local_cell'] == name:
                    issue.update(action='preserved', reason=reason)
            for record in result['non_library_candidates']:
                if record['local_cell'] == name:
                    record.update(action='preserved', reason=reason)
    result['warnings'] = list(dict.fromkeys(result['warnings']))
    original_tops = {c.name for c in before.top_cells()} - removed_empty
    output_names = {}
    collision_replacements = []
    result['dependencies'], result['pcell_dependency_variants'], hidden_cells = replace_selected(
        layout, selections, {n: i for n, i in identities.items() if n not in removed_empty}, catalog, output_names, collision_replacements)
    result['replacements'].extend(collision_replacements)
    for rescued in collision_replacements:
        for record in result['non_library_candidates']:
            if record['local_cell'] == rescued['local_cell']:
                record.update(action='replaced', reason='collision-library-match',
                              selected=f"{rescued['destination_library']}/{rescued['destination_cell']}")
        for issue in result['library_issues']:
            if issue['local_cell'] == rescued['local_cell']:
                issue.update(action='replaced', reason='collision-library-match')
    result['renames'] = [dict(original_cell=n, output_cell=d) for n, d in sorted(output_names.items()) if n != d]
    result['top_mapping'] = {n: output_names.get(n, n) for n in sorted(original_tops)}
    expected_tops = set(result['top_mapping'].values())
    for record in result['replacements']:
        record['output_cell'] = output_names[record['local_cell']]
    # Remove newly orphaned dependency trees, while retaining original top cells.
    while True:
        orphaned = [c.cell_index() for c in layout.top_cells() if c.name not in expected_tops]
        if not orphaned:
            break
        for index in orphaned:
            layout.delete_cell(index)
    final_empty = remove_empty_cells(layout)
    result['empty_cells_removed_after_replacement'] = final_empty
    expected_tops -= set(final_empty)
    if {c.name for c in layout.top_cells()} != expected_tops:
        raise ValueError('Replacement changed the original top-cell set')
    with tempfile.TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        gds = stage / source.name
        options = pya.SaveLayoutOptions()
        options.format = 'GDS2'
        # Always serialize, even for unchanged layouts, to freeze library/PCell
        # data. Report provenance remains the selected source library and cell.
        options.write_context_info = False
        layout.write(str(gds), options)
        saved, metadata = read_plain(gds)
        if metadata:
            raise ValueError('Output unexpectedly contains library metadata')
        result['changes'] = change_accounting(before, saved)
        result['pcell_variant_definition_changes'] = {}
        for kind, names in result['changes'].items():
            result['pcell_variant_definition_changes'][kind] = sum(n in hidden_cells for n in names)
            result['changes'][kind] = [n for n in names if n not in hidden_cells]
        for record in result['replacements']:
            if saved.cell(record['output_cell']) is None and record['output_cell'] in final_empty:
                record.update(modified=True, action='removed-empty')
                continue
            comparison = candidate_data_comparison(before.cell(record['local_cell']), saved.cell(record['output_cell']))
            if comparison['modified'] is None:
                raise ValueError('Cannot verify replacement data: ' + comparison['reason'])
            record['modified'] = comparison['modified']
        xor = stage / (source.stem + '_xor.lyrdb')
        stats = stage / 'xor.json'
        subprocess.run([sys.executable, str(Path(__file__).resolve()), '--xor-worker',
                        str(source), str(gds), str(xor), str(stats), json.dumps(result['top_mapping'])], check=True, capture_output=True, text=True)
        result['xor'] = json.loads(stats.read_text())
        publish_pair([gds, xor], [output / source.name, output / xor.name])
    result['pcell_usage'] = pcell_usage(identities, chosen, chosen & selections.keys(), catalog)
    result['status'] = 'succeeded'
    result['summary'] = totals([result])
    return result


def totals(files):
    summary = Counter(files_processed=len(files), files_succeeded=0, files_failed=0,
                      original_cells=0, replaced_cells=0, modified_cells=0, added_cells=0,
                      removed_cells=0, indirectly_affected_cells=0, unchanged_replacements=0,
                      unresolved_reference_cells=0, non_library_candidates=0,
                      non_library_replaced=0, xor_markers=0, xor_area_um2=0.0,
                      renamed_cells=0, reused_dependencies=0, imported_dependencies=0, empty_cells_removed=0)
    for key in ('used', 'selected', 'fully_replaced', 'partially_replaced', 'preserved', 'unresolved_selected'):
        summary['pcell_bases_' + key] = 0
    unavailable = set()
    for file in files:
        summary['files_' + file['status']] += 1
        summary['original_cells'] += file.get('original_cells', 0)
        if file['status'] == 'succeeded':
            summary['replaced_cells'] += len(file['replacements'])
            summary['renamed_cells'] += len(file.get('renames', []))
            summary['empty_cells_removed'] += len(file.get('empty_cells_removed', [])) + len(file.get('empty_cells_removed_after_replacement', []))
            for action in ('reused', 'imported'):
                summary[action + '_dependencies'] += len({r['output_cell'] for r in file.get('dependencies', []) if r['action'] == action})
            for variants in file.get('pcell_dependency_variants', []):
                summary['pcell_dependency_variants_created'] += variants['created']
                summary['pcell_dependency_variants_reused'] += variants['reused']
            for kind, values in file['changes'].items():
                summary[kind + '_cells'] += len(values)
            summary['unchanged_replacements'] += sum(not r['modified'] for r in file['replacements'])
            summary['xor_markers'] += file['xor']['markers']
            summary['xor_area_um2'] += file['xor']['area_um2']
        summary['unresolved_reference_cells'] += sum(r['action'] == 'preserved' for r in file.get('library_issues', []))
        candidates = file.get('non_library_candidates', [])
        summary['non_library_candidates'] += sum(bool(r['candidates']) for r in candidates)
        summary['non_library_replaced'] += sum(r['action'] == 'replaced' for r in candidates) if file['status'] == 'succeeded' else 0
        unavailable.update(r['original_library'] for r in file.get('library_issues', []) if not r['available'])
    for usage in aggregate_pcell_usage(files):
        if usage['available'] is False:
            unavailable.add(usage['library'])
        for key, value in usage.items():
            if key not in ('library', 'available', 'base_cells'):
                summary['pcell_bases_' + key] += value
    summary['unavailable_libraries'] = len(unavailable)
    return dict(summary)


def markdown_report(report):
    def esc(value):
        if isinstance(value, (list, tuple)):
            return '<br>'.join(esc(item) for item in value)
        value = str(value).lower() if isinstance(value, bool) else value
        return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('|', '&#124;').replace('\n', ' ').replace('`', '&#96;').replace('_', '&#95;')
    lines = ['# Library replacement report', '', f"Schema version: {report['schema_version']}", '',
             '## Configuration', '', '```json', json.dumps(report['configuration'], indent=2), '```', '',
             '## Library catalog', '', '```json', json.dumps(report['catalog'], indent=2), '```']
    def table(headers, rows):
        lines.extend(['', '| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join('---' for _ in headers) + ' |'])
        lines.extend('| ' + ' | '.join(esc(v) for v in row) + ' |' for row in rows)
    def usage_table(rows):
        table(['Library', 'Available', 'Base cells', 'Used bases', 'Selected bases', 'Fully replaced', 'Partially replaced', 'Preserved', 'Unresolved selected'],
              [(r['library'] if r['library'] is not None else 'none', r['available'] if r['available'] is not None else 'n/a',
                r['base_cells'], r['used'], r['selected'], r['fully_replaced'], r['partially_replaced'], r['preserved'], r['unresolved_selected']) for r in rows])
    for file in report['files']:
        lines.extend(['', f"## {esc(file.get('source_id', submission_path(file['input']).as_posix()))} — {file['status']}", '',
                      f"Input: {esc(file['input'])}", '', f"Output: [{esc(file['output'])}]({quote(file.get('output_report_path', file['output']))})", '',
                      f"Original cells examined: {file.get('original_cells', 0)}", '',
                      f"Output existed before run: {file['preexisting_output']}"])
        for key in ('warnings', 'errors'):
            for message in file.get(key, []):
                lines.extend(['', f"{'Warning' if key == 'warnings' else 'Error'}: {esc(message)}"])
        if file['status'] != 'succeeded':
            lines.extend(['', 'No new output pair published for this file.'])
        lines.extend(['', '### Replacement actions'])
        table(['Cell', 'Original library/cell', 'Destination', 'Output cell', 'Reason', 'Matched patterns', 'Matching libraries', 'Modified'],
              [(r['local_cell'], f"{r['original_library']}/{r['original_cell']}",
                f"{r['destination_library']}/{r['destination_cell']}", r.get('output_cell', ''), r['reason'], r.get('matched_patterns', []), r.get('matching_libraries', []), r['modified']) for r in file.get('replacements', [])])
        for kind, cells in file.get('changes', {}).items():
            lines.extend(['', f"### {kind.replace('_', ' ').title()} cells", '', '<br>'.join(esc(c) for c in cells) or 'None.'])
        lines.extend(['', '### Empty cells removed before replacement', '', '<br>'.join(esc(n) for n in file.get('empty_cells_removed', [])) or 'None.',
                      '', '### Empty cells removed after replacement', '', '<br>'.join(esc(n) for n in file.get('empty_cells_removed_after_replacement', [])) or 'None.'])
        lines.extend(['', '### Renamed cells'])
        table(['Original cell', 'Output cell'], [(r['original_cell'], r['output_cell']) for r in file.get('renames', [])])
        lines.extend(['', '### Dependencies'])
        table(['Source cell', 'Output cell', 'Action', 'Reason'], [(r['source_cell'], r['output_cell'], r['action'], r['reason']) for r in file.get('dependencies', [])])
        issues = file.get('library_issues', [])
        for lib in sorted({r['original_library'] or '(unknown)' for r in issues}):
            lines.extend(['', f'### Unavailable or non-matching library: {esc(lib)}'])
            table(['Local cell', 'Saved cell', 'Available', 'Candidates', 'Action', 'Reason'],
                  [(r['local_cell'], r['saved_cell'], r['available'], r['candidates'], r['action'], r['reason'])
                   for r in issues if (r['original_library'] or '(unknown)') == lib])
        lines.extend(['', '### Non-library candidates'])
        table(['Cell', 'Candidates', 'Modified', 'Selected', 'Action', 'Reason', 'Matched patterns'],
              [(r['local_cell'], r['candidates'],
                [comparison['modified'] if comparison['modified'] is not None else 'unknown: ' + comparison.get('reason', 'Comparison unavailable')
                 for candidate in r['candidates'] for comparison in [r.get('candidate_comparisons', {}).get(candidate, {'modified': None})]],
                r['selected'], r['action'], r['reason'], r.get('matched_patterns', [])) for r in file.get('non_library_candidates', [])])
        lines.extend(['', '### PCell variants used by refreshed parents'])
        table(['Library', 'Base cell', 'Created variants', 'Reused variants', 'Created from embedded data'],
              [(r['library'] or 'none', r['base_cell'], r['created'], r['reused'], r['embedded_without_parameters']) for r in file.get('pcell_dependency_variants', [])])
        lines.extend(['', '### PCell variant definition changes'])
        table(['Change', 'Variant count'], file.get('pcell_variant_definition_changes', {}).items())
        lines.extend(['', '### PCell usage by library'])
        usage_table(file.get('pcell_usage', []))
        if 'summary' in file:
            lines.extend(['', '### File summary'])
            table(['Metric', 'Count'], file['summary'].items())
        if 'xor' in file:
            xor = file['xor']
            lines.extend(['', f"### XOR: [{esc(xor['report'])}]({quote(xor['report'])})", '', f"Markers: {xor['markers']}; summed area: {xor['area_um2']} µm²"])
            table(['Original top', 'Output top'], sorted(xor.get('top_mapping', {}).items()))
            table(['Original top', 'Output top', 'Missing from'],
                  [(r['original_top'], r['output_top'], r['missing_from']) for r in xor.get('missing_tops', [])])
            table(['Original top', 'Output top', 'Layer/datatype', 'Markers', 'Area (µm²)'],
                  [(r['top_cell'], r.get('output_top_cell', r['top_cell']), f"{r['layer']}/{r['datatype']}", r['markers'], r['area_um2']) for r in xor['breakdown']])
    lines.extend(['', '## Unused mappings', '', '```json', json.dumps(report['unused_mappings'], indent=2), '```', '', '## Total summary'])
    table(['Metric', 'Count'], report['summary'].items())
    lines.extend(['', '### Overall PCell usage by library'])
    usage_table(report['pcell_usage'])
    from markdown_summary import mask_error_codes
    return mask_error_codes('\n'.join(lines) + '\n')


def refresh_files(input_dir, output_dir, technology='TR-1um', *, catalog=None,
                  library_maps=None, cell_maps=None, replace_plain=False, configuration=None, pcell_maps=None):
    input_dir, output_dir = Path(input_dir).resolve(), Path(output_dir).resolve()
    sources = gds_inputs(input_dir)
    summary_dir = output_dir if input_dir.is_dir() else output_dir / input_dir.parent.name
    if input_dir == output_dir:
        raise ValueError('Input and output directories must differ')
    catalog = library_catalog(technology) if catalog is None else catalog
    library_maps, cell_maps = library_maps or {}, cell_maps or {}
    pcell_maps = pcell_mapping_options([f'{k}->{v}' for k, v in (pcell_maps or {}).items()])
    source_pcell_maps = {source: {} for source in sources}
    selector_origins = {source: {} for source in sources}
    for selector, destination in pcell_maps.items():
        filename, base = selector.split(':', 1)
        matches = [source for source in sources if filename in (source.name, submission_path(source).as_posix())]
        if len(matches) > 1:
            raise ValueError(f'Ambiguous PCell file selector: {filename}; use submission/file.gds')
        for source in matches:
            local = f'{source.name}:{base}'
            previous = source_pcell_maps[source].get(local)
            if previous is not None and previous != destination:
                raise ValueError(f'Conflicting PCell mappings: {selector}')
            source_pcell_maps[source][local] = destination
            selector_origins[source].setdefault(local, []).append(selector)
    for dest in pcell_maps.values():
        lib, declaration = dest.split('/', 1)
        if (lib not in catalog or declaration != pcell_base(declaration)
                or catalog[lib].layout().pcell_declaration(declaration) is None):
            raise ValueError('PCell destination must be a registered base declaration: ' + dest)
    for dest in library_maps.values():
        if dest not in catalog:
            raise ValueError(f'Missing destination library: {dest}')
    for dest in cell_maps.values():
        lib, cell = dest.split('/', 1)
        if (lib not in catalog or catalog[lib].layout().cell(cell) is None
                or catalog[lib].layout().cell(cell).is_pcell_variant()):
            raise ValueError(f'Missing destination cell: {dest}')
    if cell_maps:
        # Discover conflicts across the full selected batch before publishing anything.
        for source in sources:
            try:
                original, identities = read_plain(source)
            except (ValueError, RuntimeError, OSError):
                continue  # Existing per-file failure reporting handles unreadable inputs.
            classify_pcells(original, identities, catalog)
            remove_empty_cells(original)
            expand_cell_mappings(original, identities, cell_maps)
    protect_inputs([output_dir / source.parent.name / name for source in sources for name in (source.name, source.stem + '_xor.lyrdb')]
                   + [summary_dir / 'library_replace_report.json', summary_dir / 'library_replace_report.md'], sources)
    for source in sources:
        target = output_dir / submission_path(source)
        if target.resolve() == source or (target.exists() and target.samefile(source)):
            raise ValueError(f'Output would overwrite input: {source}')
    output_dir.mkdir(parents=True, exist_ok=True)
    report = dict(schema_version=2, configuration=dict(input_path=str(input_dir), input_type='directory' if input_dir.is_dir() else 'file', input_dir=str(input_dir if input_dir.is_dir() else input_dir.parent), output_dir=str(output_dir),
        technology=technology, library_mappings=library_maps, cell_mappings=cell_maps, pcell_mappings=pcell_maps,
        replace_non_library=replace_plain, **(configuration or {})),
        catalog={name: dict(cells=sorted(c.name for c in lib.layout().each_cell() if not c.is_pcell_variant() and not known_pcell_base(c.name, catalog)),
                            pcell_declaration_count=len(lib.layout().pcell_names())) for name, lib in sorted(catalog.items())}, files=[])
    for source in sources:
        file_output = output_dir / source.parent.name
        file_output.mkdir(parents=True, exist_ok=True)
        result = dict(input=str(source), source_id=submission_path(source).as_posix(), output=str(file_output / source.name), status='failed',
                      warnings=[], errors=[], preexisting_output=(file_output / source.name).exists())
        try:
            process_file(source, file_output, catalog, library_maps, cell_maps, replace_plain, result=result, pcell_maps=source_pcell_maps[source])
        except Exception as exc:
            detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
            result['errors'].append(detail)
        result['output_report_path'] = os.path.relpath(file_output / source.name, summary_dir)
        result['used_pcell_mappings'] = [original for local in result.get('used_pcell_mappings', []) for original in selector_origins[source].get(local, [])]
        if 'xor' in result:
            result['xor']['report'] = os.path.relpath(file_output / (source.stem + '_xor.lyrdb'), summary_dir)
        report['files'].append(result)
        print(f"{source.name}: {result['status']}" + (f"; {len(result['changes']['modified'])} modified cells; {result['xor']['markers']} XOR markers" if result['status'] == 'succeeded' else f"; {result['errors']}"), flush=True)
    report['summary'] = totals(report['files'])
    report['pcell_usage'] = aggregate_pcell_usage(report['files'])
    report['unused_mappings'] = dict(pcells=sorted(set(pcell_maps) - {n for f in report['files'] for n in f.get('used_pcell_mappings', [])}), libraries=sorted(set(library_maps) - {n for f in report['files'] for n in f.get('used_library_mappings', [])}),
                                     cells=sorted(set(cell_maps) - {n for f in report['files'] for n in f.get('used_cell_mappings', [])}))
    for suffix, content in [('json', json.dumps(report, indent=2, ensure_ascii=False) + '\n'), ('md', markdown_report(report))]:
        (summary_dir / ('library_replace_report.' + suffix)).write_text(content, encoding='utf-8')
    print(json.dumps(report['summary'], indent=2))
    if report['summary']['files_failed']:
        raise RuntimeError('One or more files failed; see library_replace_report.json')
    return len(sources)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--xor-worker':
        before, after, report, stats = map(Path, sys.argv[2:6])
        mapping = json.loads(sys.argv[6]) if len(sys.argv) > 6 else None
        stats.write_text(json.dumps(xor_report(before, after, report, mapping)))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    add_input_arguments(parser, legacy=('--input-dir',))
    parser.add_argument('--output-dir', type=Path, default=Path('gds/fix'))
    parser.add_argument('--pdk-root', type=Path, default=os.environ.get('PDK_ROOT'))
    parser.add_argument('--library', action='append', default=[], metavar='NAME=GDS_PATH')
    parser.add_argument('--replace-library', action='append', default=[], metavar='ORIGINAL_LIBRARY->DESTINATION_LIBRARY', help='Replace references to ORIGINAL_LIBRARY using DESTINATION_LIBRARY; quote the mapping')
    parser.add_argument('--replace-cell', action='append', default=[], metavar='ORIGINAL_LOCAL_PATTERN->DESTINATION_LIBRARY/DESTINATION_CELL', help='Replace ORIGINAL with DESTINATION; case-sensitive glob on original non-library names; quote the mapping')
    parser.add_argument('--replace-pcell', action='append', default=[], metavar='FILE:ORIGINAL_BASE->DESTINATION_LIBRARY/DECLARATION', help='Replace selected original PCell variants using the destination declaration; quote the mapping')
    parser.add_argument('--replace-non-library', action='store_true')
    args = parser.parse_args()
    args.input_dir = selected_input(parser, args, Path('gds/base'))
    gds_inputs(args.input_dir)
    if args.pdk_root is None:
        parser.error('--pdk-root or PDK_ROOT is required')
    libraries = mapping_options(args.replace_library)
    cells = mapping_options(args.replace_cell, cell=True)
    sources = load_pdk_libraries(args.pdk_root.resolve(), args.library)
    refresh_files(args.input_dir, args.output_dir, library_maps=libraries, cell_maps=cells,
                  replace_plain=args.replace_non_library, pcell_maps=pcell_mapping_options(args.replace_pcell),
                  configuration=dict(pdk_root=str(args.pdk_root.resolve()), library_sources=sources))


if __name__ == '__main__':
    main()
