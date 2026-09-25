"""Saved-output regression checks for dependency reuse and destination naming."""
import json
from pathlib import Path
import tempfile
import unittest

import pya
from update_gds_libraries import (candidate_data_comparison, read_plain,
                                  refresh_files, replace_selected, xor_report)


class LibraryReuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def box(self, layout, name, width=10):
        cell = layout.create_cell(name)
        cell.shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, width, 10))
        return cell

    def instance(self, parent, child, x=0):
        inst = parent.insert(pya.CellInstArray(child.cell_index(), pya.Trans(x, 0)))
        inst.set_property(7, 'preserve')
        return inst

    def save(self, layout, name='out.gds'):
        path = self.root / name
        layout.write(str(path))
        return read_plain(path)[0]

    def fixture(self, child_name='CHILD'):
        layout, library = pya.Layout(), pya.Layout()
        old_child = self.box(layout, child_name)
        child = self.box(library, 'CHILD')
        old = layout.create_cell('OLD')
        new = library.create_cell('NEW')
        self.instance(old, old_child)
        self.instance(new, child)
        self.instance(layout.create_cell('TOP'), old, 100)
        return layout, library, old_child, new

    def test_equal_subcell_reused_and_destination_name_saved(self):
        layout, library, child, new = self.fixture('CHILD$7')
        before = self.save(layout, 'before.gds')
        names = {}
        deps, _, _ = replace_selected(layout, {'OLD': (library, new)}, output_names=names)
        saved = self.save(layout)
        self.assertEqual(names, {'OLD': 'NEW'})
        self.assertIsNone(saved.cell('OLD'))
        self.assertIsNone(saved.cell('CHILD'))
        self.assertEqual(deps[0]['action'], 'reused')
        self.assertEqual(deps[0]['output_cell'], 'CHILD$7')
        self.assertFalse(candidate_data_comparison(before.cell('CHILD$7'), saved.cell('CHILD$7'))['modified'])
        inst = next(saved.cell('TOP').each_inst())
        self.assertEqual(saved.cell(inst.cell_index).name, 'NEW')
        self.assertEqual(inst.trans.disp.x, 100)
        self.assertEqual(inst.property(7), 'preserve')

    def test_text_difference_imports_and_preserves_other_parent(self):
        layout, library, child, new = self.fixture()
        self.instance(layout.cell('TOP'), child, 200)
        library.cell('CHILD').shapes(library.layer(1, 0)).insert(pya.Text('new', pya.Trans()))
        deps, _, _ = replace_selected(layout, {'OLD': (library, new)})
        saved = self.save(layout)
        self.assertEqual(deps[0]['action'], 'imported')
        self.assertNotEqual(deps[0]['output_cell'], 'CHILD')
        self.assertEqual(saved.cell('CHILD').shapes(saved.layer(1, 0)).size(), 1)
        self.assertEqual(saved.cell(deps[0]['output_cell']).shapes(saved.layer(1, 0)).size(), 2)

    def test_many_to_one_and_existing_equal_destination(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                layout, lib = pya.Layout(), pya.Layout()
                top = layout.create_cell('TOP')
                for name in ('A', 'B'):
                    self.instance(top, self.box(layout, name), 20 if name == 'A' else 40)
                new = self.box(lib, 'NEW')
                if existing:
                    self.box(layout, 'NEW')
                replace_selected(layout, {n: (lib, new) for n in ('A', 'B')})
                saved = self.save(layout)
                self.assertEqual(sorted(c.name for c in saved.each_cell()), ['NEW', 'TOP'])
                self.assertEqual([saved.cell(i.cell_index).name for i in saved.cell('TOP').each_inst()], ['NEW', 'NEW'])

    def test_collision_fails_before_mutation(self):
        layout, library, child, new = self.fixture()
        self.box(layout, 'NEW', 50)
        with self.assertRaisesRegex(ValueError, 'Destination name collision'):
            replace_selected(layout, {'OLD': (library, new)})
        self.assertIsNotNone(layout.cell('OLD'))
        self.assertEqual(layout.cell('NEW').bbox().width(), 50)

    def test_swapped_names_do_not_depend_on_selection_order(self):
        outputs = []
        for order in (('A', 'B'), ('B', 'A')):
            layout, lib = pya.Layout(), pya.Layout()
            top = layout.create_cell('TOP')
            for name, width in (('A', 10), ('B', 20)):
                self.instance(top, self.box(layout, name, width), width)
                self.box(lib, name, width + 20)
            replace_selected(layout, {n: (lib, lib.cell('B' if n == 'A' else 'A')) for n in order})
            saved = self.save(layout)
            outputs.append(sorted((saved.cell(i.cell_index).name, i.trans.disp.x, saved.cell(i.cell_index).bbox().width()) for i in saved.cell('TOP').each_inst()))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], [('A', 20, 30), ('B', 10, 40)])

    def test_renamed_top_end_to_end_and_report(self):
        base = self.root / 'base/submission'
        base.mkdir(parents=True)
        layout = pya.Layout()
        self.box(layout, 'OLD')
        layout.write(str(base / 'chip.gds'))
        lib = pya.Library()
        self.box(lib.layout(), 'NEW')
        lib.register('reuse_test_library')
        self.addCleanup(lib.delete)
        output = self.root / 'fix'
        refresh_files(base.parent, output, '', catalog={'reuse_test_library': lib}, cell_maps={'OLD': 'reuse_test_library/NEW'})
        saved, _ = read_plain(output / 'submission/chip.gds')
        self.assertEqual(saved.top_cell().name, 'NEW')
        report = json.loads((output / 'library_replace_report.json').read_text())['files'][0]
        self.assertEqual(report['xor']['markers'], 0)
        self.assertEqual(report['top_mapping'], {'OLD': 'NEW'})
        self.assertFalse(report['replacements'][0]['modified'])
        self.assertEqual(report['replacements'][0]['output_cell'], 'NEW')
        self.assertEqual(report['summary']['renamed_cells'], 1)

    def test_missing_empty_top_reported(self):
        first, second = pya.Layout(), pya.Layout()
        first.create_cell('EMPTY')
        second.create_cell('OTHER')
        self.save(first, 'a.gds')
        self.save(second, 'b.gds')
        result = xor_report(self.root / 'a.gds', self.root / 'b.gds', self.root / 'xor.lyrdb')
        self.assertEqual(result['markers'], 0)
        self.assertEqual(len(result['missing_tops']), 2)

    def test_nested_dependency_shared_by_multiple_replacements(self):
        layout, library, child, new = self.fixture()
        leaf = self.box(layout, 'LEAF')
        lib_leaf = self.box(library, 'LEAF')
        self.instance(child, leaf)
        self.instance(library.cell('CHILD'), lib_leaf)
        other = layout.create_cell('OTHER')
        self.instance(other, child)
        self.instance(layout.cell('TOP'), other, 200)
        second = library.create_cell('SECOND')
        self.instance(second, library.cell('CHILD'))
        deps, _, _ = replace_selected(layout, {'OLD': (library, new), 'OTHER': (library, second)})
        saved = self.save(layout)
        self.assertEqual(sorted(c.name for c in saved.each_cell()), ['CHILD', 'LEAF', 'NEW', 'SECOND', 'TOP'])
        self.assertEqual(len(deps), 1)
        self.assertEqual(deps[0]['action'], 'reused')
        for name in ('NEW', 'SECOND'):
            self.assertEqual(saved.cell(next(saved.cell(name).each_inst()).cell_index).name, 'CHILD')

    def test_selected_dependency_uses_planned_definition(self):
        results = []
        for order in (('OLD', 'CHILD'), ('CHILD', 'OLD')):
            layout, lib, child, new = self.fixture()
            lib.cell('CHILD').shapes(lib.layer(1, 0)).clear()
            lib.cell('CHILD').shapes(lib.layer(1, 0)).insert(pya.Box(0, 0, 30, 10))
            selections = {'OLD': (lib, new), 'CHILD': (lib, lib.cell('CHILD'))}
            replace_selected(layout, {n: selections[n] for n in order})
            saved = self.save(layout)
            self.assertEqual(saved.cell('NEW').bbox().width(), 30)
            self.assertIsNone(saved.cell('CHILD$1'))
            results.append(sorted(c.name for c in saved.each_cell()))
        self.assertEqual(results[0], results[1])

    def test_reuse_does_not_consume_unrelated_original_top(self):
        layout, library, child, new = self.fixture()
        self.box(layout, 'A_TOP')  # Equal data, but must remain a top.
        deps, _, _ = replace_selected(layout, {'OLD': (library, new)})
        saved = self.save(layout)
        self.assertIn('A_TOP', {c.name for c in saved.top_cells()})
        self.assertEqual(deps[0]['output_cell'], 'CHILD')

    def test_exact_unit_conversion_and_array_properties(self):
        layout, library, child, new = self.fixture()
        library.dbu = layout.dbu * 2
        library.cell('CHILD').shapes(library.layer(1, 0)).clear()
        library.cell('CHILD').shapes(library.layer(1, 0)).insert(pya.Box(0, 0, 5, 5))
        top = layout.cell('TOP')
        top.clear()
        array = pya.CellInstArray(layout.cell('OLD').cell_index(), pya.Trans(100, 50),
                                 pya.Vector(30, 0), pya.Vector(0, 40), 2, 3)
        top.insert(array).set_property(9, 'array')
        deps, _, _ = replace_selected(layout, {'OLD': (library, new)})
        saved = self.save(layout)
        inst = next(saved.cell('TOP').each_inst())
        self.assertEqual(sorted([(inst.a.x, inst.a.y, inst.na), (inst.b.x, inst.b.y, inst.nb)]),
                         [(0, 40, 3), (30, 0, 2)])
        self.assertEqual(inst.property(9), 'array')
        self.assertEqual(deps[0]['action'], 'reused')

    def test_conflicting_destinations_do_not_publish_output(self):
        base = self.root / 'base/submission'
        base.mkdir(parents=True)
        layout = pya.Layout()
        self.box(layout, 'OLD')
        self.box(layout, 'NEW', 50)
        layout.write(str(base / 'chip.gds'))
        lib = pya.Library()
        self.box(lib.layout(), 'NEW')
        lib.register('reuse_collision_library')
        self.addCleanup(lib.delete)
        output = self.root / 'fix'
        with self.assertRaises(RuntimeError):
            refresh_files(base.parent, output, '', catalog={'reuse_collision_library': lib},
                          cell_maps={'OLD': 'reuse_collision_library/NEW'})
        self.assertFalse((output / 'submission/chip.gds').exists())
        report = json.loads((output / 'library_replace_report.json').read_text())
        self.assertEqual(report['summary']['files_failed'], 1)
        self.assertIn('Destination name collision', str(report['files'][0]['errors']))

    def test_collision_searches_all_libraries_and_all_cell_names(self):
        for matched_name in ('NEW', 'RECOVERED'):
            with self.subTest(matched_name=matched_name):
                layout, incoming = pya.Layout(), pya.Layout()
                top = layout.create_cell('TOP')
                self.instance(top, self.box(layout, 'OLD', 10), 100)
                self.instance(top, self.box(layout, 'NEW', 50), 200)
                source = self.box(incoming, 'NEW', 30)
                library = pya.Library()
                self.box(library.layout(), matched_name, 50)
                library.register('collision_recovery_test')
                try:
                    names, records = {}, []
                    replace_selected(layout, {'OLD': (incoming, source)},
                                     catalog={'collision_recovery_test': library},
                                     output_names=names, collision_replacements=records)
                    saved = self.save(layout)
                    self.assertEqual(names['OLD'], 'NEW')
                    self.assertEqual(names['NEW'], 'NEW$1' if matched_name == 'NEW' else 'RECOVERED')
                    placed = sorted((i.trans.disp.x, saved.cell(i.cell_index).bbox().width()) for i in saved.cell('TOP').each_inst())
                    self.assertEqual(placed, [(100, 30), (200, 50)])
                    self.assertEqual(records[0]['destination_library'], 'collision_recovery_test')
                    self.assertEqual(records[0]['reason'], 'collision-library-match')
                finally:
                    library.delete()

    def test_collision_geometry_only_match_is_not_enough(self):
        layout, lib, child, new = self.fixture()
        conflict = self.box(layout, 'NEW', 50)
        conflict.shapes(layout.layer(1, 0)).insert(pya.Text('keep me', pya.Trans()))
        library = pya.Library()
        self.box(library.layout(), 'OTHER', 50)
        library.register('collision_text_test')
        try:
            with self.assertRaisesRegex(ValueError, 'no exact static-cell data match'):
                replace_selected(layout, {'OLD': (lib, new)}, catalog={'collision_text_test': library})
            self.assertIsNotNone(layout.cell('OLD'))
        finally:
            library.delete()

    def test_collision_recovery_report_and_output_end_to_end(self):
        base = self.root / 'base/submission'
        base.mkdir(parents=True)
        layout = pya.Layout()
        top = layout.create_cell('TOP')
        self.instance(top, self.box(layout, 'OLD', 10), 100)
        self.instance(top, self.box(layout, 'NEW', 50), 200)
        layout.write(str(base / 'chip.gds'))
        library = pya.Library()
        self.box(library.layout(), 'NEW', 30)
        self.box(library.layout(), 'RECOVERED', 50)
        library.register('collision_report_test')
        self.addCleanup(library.delete)
        output = self.root / 'fix'
        refresh_files(base.parent, output, '', catalog={'collision_report_test': library},
                      cell_maps={'OLD': 'collision_report_test/NEW'})
        report = json.loads((output / 'library_replace_report.json').read_text())['files'][0]
        recovered = next(r for r in report['replacements'] if r['reason'] == 'collision-library-match')
        self.assertEqual(recovered['output_cell'], 'RECOVERED')
        self.assertFalse(recovered['modified'])
        self.assertEqual(report['summary']['replaced_cells'], 2)
        self.assertEqual(report['summary']['unchanged_replacements'], 1)
        saved, _ = read_plain(output / 'submission/chip.gds')
        self.assertIsNotNone(saved.cell('RECOVERED'))
        self.assertEqual(saved.cell('NEW').bbox().width(), 30)

    def test_remove_boundary_only_cells_recursively(self):
        from update_gds_libraries import remove_empty_cells
        layout = pya.Layout()
        boundary = layout.create_cell('BOUNDARY')
        boundary.shapes(layout.layer(235, 0)).insert(pya.Box(0, 0, 30, 30))
        empty = layout.create_cell('EMPTY_PARENT')
        self.instance(empty, boundary)
        top = self.box(layout, 'TOP')
        self.instance(top, empty)
        text = layout.create_cell('TEXT')
        text.shapes(layout.layer(20, 0)).insert(pya.Text('keep', pya.Trans()))
        other = layout.create_cell('OTHER_DATATYPE')
        other.shapes(layout.layer(235, 1)).insert(pya.Box(0, 0, 10, 10))
        self.assertEqual(remove_empty_cells(layout), ['BOUNDARY', 'EMPTY_PARENT'])
        saved = self.save(layout)
        self.assertEqual(sorted(c.name for c in saved.each_cell()), ['OTHER_DATATYPE', 'TEXT', 'TOP'])
        self.assertEqual(sum(1 for _ in saved.cell('TOP').each_inst()), 0)

    def test_boundary_only_collision_removed_before_replacement(self):
        base = self.root / 'base/submission'
        base.mkdir(parents=True)
        layout = pya.Layout()
        top = layout.create_cell('TOP')
        self.instance(top, self.box(layout, 'N$1', 10), 100)
        empty = layout.create_cell('N')
        empty.shapes(layout.layer(235, 0)).insert(pya.Box(0, 0, 30000, 30000))
        self.instance(top, empty, 200)
        layout.write(str(base / 'chip.gds'))
        lib = pya.Library()
        self.box(lib.layout(), 'N', 20)
        lib.register('empty_collision_test')
        self.addCleanup(lib.delete)
        output = self.root / 'fix'
        refresh_files(base.parent, output, '', catalog={'empty_collision_test': lib},
                      cell_maps={'N$1': 'empty_collision_test/N'})
        saved, _ = read_plain(output / 'submission/chip.gds')
        self.assertEqual(sorted(c.name for c in saved.each_cell()), ['N', 'TOP'])
        instances = list(saved.cell('TOP').each_inst())
        self.assertEqual(len(instances), 1)
        self.assertEqual(instances[0].trans.disp.x, 100)
        report = json.loads((output / 'library_replace_report.json').read_text())['files'][0]
        self.assertEqual(report['empty_cells_removed'], ['N'])
        self.assertEqual(report['summary']['empty_cells_removed'], 1)

    def test_empty_top_produces_empty_output_and_removal_report(self):
        base = self.root / 'base/submission'
        base.mkdir(parents=True)
        layout = pya.Layout()
        layout.create_cell('EMPTY')
        layout.write(str(base / 'chip.gds'))
        output = self.root / 'fix'
        refresh_files(base.parent, output, '', catalog={})
        saved, _ = read_plain(output / 'submission/chip.gds')
        self.assertEqual(saved.cells(), 0)
        report = json.loads((output / 'library_replace_report.json').read_text())['files'][0]
        self.assertEqual(report['empty_cells_removed'], ['EMPTY'])
        self.assertEqual(report['xor']['missing_tops'][0]['original_top'], 'EMPTY')
