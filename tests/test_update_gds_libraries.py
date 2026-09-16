import sys
from pathlib import Path
import tempfile
import unittest

import pya

sys.path.insert(0, str(Path(__file__).parents[1]))
from update_gds_libraries import refresh_files


class RefreshTests(unittest.TestCase):
    def test_refreshes_saved_reference_and_preserves_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_dir = root / 'base/submission'
            source_dir.mkdir(parents=True)
            library = pya.Library()
            lib_layout = library.layout()
            layer = lib_layout.layer(1, 0)
            frame = lib_layout.create_cell('FRAME')
            frame.shapes(layer).insert(pya.Box(0, 0, 10, 10))
            library.register('refresh_test_library')
            try:
                layout = pya.Layout()
                layout.dbu = lib_layout.dbu
                top = layout.create_cell('CHIP')
                proxy = layout.add_lib_cell(library, frame.cell_index())
                top.insert(pya.CellInstArray(proxy, pya.Trans(100, 200)))
                source = source_dir / 'chip.gds'
                layout.write(str(source))
                original = source.read_bytes()
                frame.shapes(layer).clear()
                frame.shapes(layer).insert(pya.Box(0, 0, 30, 40))
                library.refresh()
                self.assertEqual(refresh_files(source_dir.parent, root / 'fix', ''), 1)
                self.assertEqual(source.read_bytes(), original)
                result = pya.Layout()
                result.read(str(root / 'fix/submission/chip.gds'))
                self.assertEqual(result.top_cell().bbox(), pya.Box(100, 200, 130, 240))
                self.assertFalse(any(c.is_library_cell() for c in result.each_cell()))
                # Read with the library unavailable to verify the new geometry was embedded.
                library.delete()
                result = pya.Layout()
                result.read(str(root / 'fix/submission/chip.gds'))
                self.assertEqual(result.top_cell().bbox(), pya.Box(100, 200, 130, 240))
            finally:
                if not library._destroyed():
                    library.delete()

    def test_rejects_input_as_output(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                refresh_files(Path(directory), Path(directory))


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = self.root / 'base/submission'
        self.base.mkdir(parents=True)
        self.libs = []

    def tearDown(self):
        for lib in self.libs:
            if not lib._destroyed():
                lib.delete()
        self.tmp.cleanup()

    def library(self, name, width=30, cellname='FRAME'):
        lib = pya.Library()
        layout = lib.layout()
        cell = layout.create_cell(cellname)
        cell.shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, width, 10))
        lib.register(name)
        self.libs.append(lib)
        return lib

    def submission(self, lib=None, filename='chip.gds'):
        layout = pya.Layout()
        top = layout.create_cell('TOP')
        if lib:
            index = layout.add_lib_cell(lib, lib.layout().cell('FRAME').cell_index())
        else:
            frame = layout.create_cell('FRAME')
            frame.shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, 10, 10))
            index = frame.cell_index()
        top.insert(pya.CellInstArray(index, pya.Trans(100, 200)))
        layout.write(str(self.base / filename))

    def run_refresh(self, **kwargs):
        import json
        output = self.root / 'fix'
        refresh_files(self.base.parent, output, '', **kwargs)
        report = json.loads((output / 'library_replace_report.json').read_text())
        self.assertEqual(report['summary']['files_succeeded'], len(report['files']))
        self.assertTrue((output / 'library_replace_report.md').is_file())
        return report

    def test_defunct_library_requires_mapping(self):
        old = self.library('policy_old', 10)
        self.submission(old)
        old.delete()
        new = self.library('policy_new', 30)
        report = self.run_refresh(catalog={'policy_new': new})
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['summary']['xor_markers'], 0)
        issue = report['files'][0]['library_issues'][0]
        self.assertFalse(issue['available'])
        self.assertEqual(issue['candidates'], ['policy_new/FRAME'])
        report = self.run_refresh(catalog={'policy_new': new}, library_maps={'policy_old': 'policy_new'})
        self.assertEqual(report['summary']['replaced_cells'], 1)
        self.assertGreater(report['summary']['xor_markers'], 0)

    def test_plain_candidates_disabled_unique_and_ambiguous(self):
        self.submission()
        first = self.library('policy_first')
        second = self.library('policy_second', 40)
        catalog = {'policy_first': first, 'policy_second': second}
        report = self.run_refresh(catalog=catalog, replace_plain=True)
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['files'][0]['non_library_candidates'][0]['reason'], 'ambiguous')
        report = self.run_refresh(catalog=catalog, cell_maps={'FRAME': 'policy_second/FRAME'})
        self.assertEqual(report['summary']['replaced_cells'], 1)
        report = self.run_refresh(catalog={'policy_first': first})
        self.assertEqual(report['summary']['replaced_cells'], 0)
        report = self.run_refresh(catalog={'policy_first': first}, replace_plain=True)
        self.assertEqual(report['summary']['replaced_cells'], 1)

    def test_unchanged_refresh_empty_xor_and_no_context(self):
        from update_gds_libraries import split_context
        lib = self.library('policy_same', 10)
        self.submission(lib)
        report = self.run_refresh(catalog={'policy_same': lib})
        self.assertEqual(report['summary']['modified_cells'], 0)
        self.assertEqual(report['summary']['unchanged_replacements'], 1)
        self.assertEqual(report['summary']['xor_markers'], 0)
        self.assertEqual(split_context(self.root / 'fix/submission/chip.gds')[1], {})

    def test_missing_cell_is_preserved(self):
        old = self.library('policy_old')
        self.submission(old)
        new = self.library('policy_new', cellname='OTHER')
        report = self.run_refresh(catalog={'policy_old': old, 'policy_new': new},
                                  library_maps={'policy_old': 'policy_new'})
        self.assertEqual(report['summary']['unresolved_reference_cells'], 1)
        self.assertEqual(report['summary']['xor_markers'], 0)

    def test_bad_file_continues_and_records_failure(self):
        import json
        self.submission()
        (self.base / 'bad.gds').write_bytes(b'bad')
        with self.assertRaises(RuntimeError):
            self.run_refresh(catalog={})
        report = json.loads((self.root / 'fix/library_replace_report.json').read_text())
        self.assertEqual(report['summary']['files_failed'], 1)
        self.assertEqual(report['summary']['files_succeeded'], 1)

    def test_empty_and_invalid_mapping(self):
        from update_gds_libraries import mapping_options
        report = self.run_refresh(catalog={})
        self.assertEqual(report['summary']['files_processed'], 0)
        with self.assertRaises(ValueError):
            mapping_options(['A->B', 'A->C'])
        with self.assertRaises(ValueError):
            refresh_files(self.base.parent, self.root / 'fix', catalog={}, library_maps={'A': 'B'})

    def test_xor_fracturing_paths_multiple_tops_and_units(self):
        from update_gds_libraries import xor_report
        before, after = pya.Layout(), pya.Layout()
        before.dbu, after.dbu = 0.002, 0.001
        a, b = before.create_cell('TOP'), after.create_cell('TOP')
        a.shapes(before.layer(1, 0)).insert(pya.Box(0, 0, 10, 10))
        b.shapes(after.layer(1, 0)).insert(pya.Box(0, 0, 10, 20))
        b.shapes(after.layer(1, 0)).insert(pya.Box(10, 0, 20, 20))
        before.write(str(self.root / 'a.gds'))
        after.write(str(self.root / 'b.gds'))
        result = xor_report(self.root / 'a.gds', self.root / 'b.gds', self.root / 'xor.lyrdb')
        self.assertEqual(result['markers'], 0)
        extra = after.create_cell('EXTRA')
        extra.shapes(after.layer(2, 1)).insert(pya.Path([pya.Point(0, 0), pya.Point(20, 0)], 10))
        after.write(str(self.root / 'b.gds'))
        result = xor_report(self.root / 'a.gds', self.root / 'b.gds', self.root / 'xor.lyrdb')
        self.assertEqual(result['markers'], 1)
        self.assertEqual(result['breakdown'][0]['top_cell'], 'EXTRA')
        self.assertAlmostEqual(result['area_um2'], 0.0002)

    def test_dependency_collision_does_not_overwrite_user_cell(self):
        self.submission()
        layout, _ = __import__('update_gds_libraries').read_plain(self.base / 'chip.gds')
        user = layout.create_cell('CHILD')
        user.shapes(layout.layer(2, 0)).insert(pya.Box(0, 0, 8, 8))
        layout.cell('TOP').insert(pya.CellInstArray(user.cell_index(), pya.Trans()))
        layout.write(str(self.base / 'chip.gds'))
        lib = self.library('policy_deps')
        child = lib.layout().create_cell('CHILD')
        child.shapes(lib.layout().layer(1, 0)).insert(pya.Box(0, 0, 50, 50))
        lib.layout().cell('FRAME').insert(pya.CellInstArray(child.cell_index(), pya.Trans()))
        report = self.run_refresh(catalog={'policy_deps': lib}, replace_plain=False,
                                  cell_maps={'FRAME': 'policy_deps/FRAME'})
        output, _ = __import__('update_gds_libraries').read_plain(self.root / 'fix/submission/chip.gds')
        self.assertEqual(output.cell('CHILD').bbox(), pya.Box(0, 0, 8, 8))
        self.assertTrue(any(r['output_cell'] != 'CHILD' for r in report['files'][0]['dependencies']))

    def test_pcell_regeneration_and_incompatible_parameters(self):
        class BoxPCell(pya.PCellDeclarationHelper):
            def __init__(self):
                super().__init__()
                self.param('width', self.TypeDouble, 'Width', default=10.0)
                self.multiplier = 1
            def produce_impl(self):
                self.cell.shapes(self.layout.layer(1, 0)).insert(pya.Box(0, 0, int(self.width * self.multiplier), 10))
        lib = pya.Library()
        declaration = BoxPCell()
        lib.layout().register_pcell('BOX', declaration)
        lib.register('policy_pcell')
        self.libs.append(lib)
        layout = pya.Layout()
        top = layout.create_cell('TOP')
        index = layout.add_pcell_variant(lib, lib.layout().pcell_id('BOX'), [12.0])
        top.insert(pya.CellInstArray(index, pya.Trans()))
        layout.write(str(self.base / 'chip.gds'))
        declaration.multiplier = 2
        lib.refresh()
        report = self.run_refresh(catalog={'policy_pcell': lib})
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['summary']['xor_markers'], 0)
        report = self.run_refresh(catalog={'policy_pcell': lib},
                                  pcell_maps={'chip.gds:BOX': 'policy_pcell/BOX'})
        self.assertEqual(report['summary']['replaced_cells'], 1, report['files'][0]['warnings'])
        self.assertGreater(report['summary']['xor_markers'], 0)
        destination = self.library('policy_no_pcell')
        report = self.run_refresh(catalog={'policy_pcell': lib, 'policy_no_pcell': destination},
                                  library_maps={'policy_pcell': 'policy_no_pcell'})
        self.assertEqual(report['summary']['unresolved_reference_cells'], 0)
        with self.assertRaises(ValueError):
            self.run_refresh(catalog={'policy_no_pcell': destination},
                             pcell_maps={'chip.gds:BOX': 'policy_no_pcell/BOX'})

    def test_arrays_and_text_only_changes(self):
        from update_gds_libraries import read_plain
        lib = self.library('policy_array', 10)
        self.submission(lib)
        original = pya.Layout()
        original.read(str(self.base / 'chip.gds'))
        top = original.cell('TOP')
        index = next(top.each_inst()).cell_index
        top.clear()
        top.insert(pya.CellInstArray(index, pya.Trans(100, 200), pya.Vector(20, 0), pya.Vector(0, 30), 2, 3))
        original.write(str(self.base / 'chip.gds'))
        lib.layout().cell('FRAME').shapes(lib.layout().layer(1, 0)).insert(pya.Text('new', pya.Trans()))
        lib.refresh()
        report = self.run_refresh(catalog={'policy_array': lib})
        self.assertEqual(report['summary']['modified_cells'], 1)
        self.assertEqual(report['summary']['indirectly_affected_cells'], 0)
        self.assertEqual(report['summary']['xor_markers'], 0)
        output, _ = read_plain(self.root / 'fix/submission/chip.gds')
        instance = next(output.cell('TOP').each_inst())
        self.assertEqual({(t.disp.x, t.disp.y) for t in instance.cell_inst.each_trans()},
                         {(x, y) for x in (100, 120) for y in (200, 230, 260)})

    def test_pair_publication_rolls_back_on_failure(self):
        from unittest.mock import patch
        from update_gds_libraries import publish_pair
        first, second = self.root / 'first', self.root / 'second'
        first.write_text('old first')
        second.write_text('old second')
        new_first, new_second = self.root / 'new_first', self.root / 'new_second'
        new_first.write_text('new first')
        new_second.write_text('new second')
        original_replace = Path.replace
        def fail_second(path, target):
            if path == new_second:
                raise OSError('simulated failure')
            return original_replace(path, target)
        with patch.object(Path, 'replace', fail_second):
            with self.assertRaises(OSError):
                publish_pair([new_first, new_second], [first, second])
        self.assertEqual(first.read_text(), 'old first')
        self.assertEqual(second.read_text(), 'old second')

    def pcell_submission(self, libraryless=False):
        class Sized(pya.PCellDeclarationHelper):
            def __init__(self):
                super().__init__()
                self.param('width', self.TypeDouble, 'Width', default=10.0)
                self.factor = 1
            def produce_impl(self):
                self.cell.shapes(self.layout.layer(1, 0)).insert(pya.Box(0, 0, int(self.width * self.factor), 10))
        lib = pya.Library()
        decl = Sized()
        lib.layout().register_pcell('SIZE1', decl)
        lib.register('policy_sizes')
        self.libs.append(lib)
        layout = pya.Layout()
        top = layout.create_cell('TOP')
        for width in (10.0, 20.0, 30.0):
            index = layout.add_pcell_variant(lib, lib.layout().pcell_id('SIZE1'), [width])
            top.insert(pya.CellInstArray(index, pya.Trans(int(width * 10), 0)))
        path = self.base / 'chip.gds'
        layout.write(str(path))
        if libraryless:
            from update_gds_libraries import records
            chunks = []
            last_prop = None
            for kind, data, raw in records(path.read_bytes()):
                if kind == 0x2B02:
                    last_prop = raw
                    continue
                if kind == 0x2C06 and data.startswith(b'LIB='):
                    last_prop = None
                    continue
                if last_prop:
                    chunks.append(last_prop)
                    last_prop = None
                chunks.append(raw)
            path.write_bytes(b''.join(chunks))
        return lib, decl

    def test_pcell_base_counting_and_default_detail_suppression(self):
        import json
        lib, decl = self.pcell_submission()
        decl.factor = 2
        lib.refresh()
        report = self.run_refresh(catalog={'policy_sizes': lib}, replace_plain=True,
                                  library_maps={'policy_sizes': 'policy_sizes'})
        self.assertEqual(report['schema_version'], 2)
        usage = report['files'][0]['pcell_usage'][0]
        self.assertEqual((usage['used'], usage['preserved'], usage['selected']), (1, 1, 0))
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['summary']['xor_markers'], 0)
        self.assertNotIn('SIZE1$', json.dumps(report))
        self.assertNotIn('SIZE1$', (self.root / 'fix/library_replace_report.md').read_text())

    def test_pcell_suffix_selector_replaces_all_variants_from_declaration(self):
        from update_gds_libraries import read_plain, pcell_mapping_options
        lib, decl = self.pcell_submission()
        decl.factor = 2
        lib.refresh()
        report = self.run_refresh(catalog={'policy_sizes': lib},
                                  pcell_maps={'submission/chip.gds:SIZE1$99': 'policy_sizes/SIZE1'})
        self.assertEqual(report['summary']['replaced_cells'], 3)
        self.assertEqual(report['pcell_usage'][0]['fully_replaced'], 1)
        after, _ = read_plain(self.root / 'fix/submission/chip.gds')
        self.assertEqual(sorted(after.cell(i.cell_index).bbox().width() for i in after.cell('TOP').each_inst()), [20, 40, 60])
        with self.assertRaises(ValueError):
            pcell_mapping_options(['chip.gds:SIZE1->A/B', 'chip.gds:SIZE1$2->A/C'])
        with self.assertRaises(ValueError):
            self.run_refresh(catalog={'policy_sizes': lib},
                             pcell_maps={'chip.gds:SIZE1': 'policy_sizes/SIZE1$1'})

    def test_libraryless_pcell_usage_and_explicit_replacement(self):
        lib, decl = self.pcell_submission(libraryless=True)
        report = self.run_refresh(catalog={})
        self.assertEqual(report['pcell_usage'][0]['library'], None)
        self.assertEqual(report['pcell_usage'][0]['available'], None)
        self.assertEqual(report['pcell_usage'][0]['used'], 1)
        self.assertEqual(report['files'][0]['warnings'], [])
        decl.factor = 2
        lib.refresh()
        report = self.run_refresh(catalog={'policy_sizes': lib},
                                  pcell_maps={'chip.gds:SIZE1': 'policy_sizes/SIZE1'})
        self.assertEqual(report['pcell_usage'][0]['fully_replaced'], 1)

    def test_parent_replacement_cannot_modify_unselected_pcell(self):
        lib, decl = self.pcell_submission()
        destination = self.library('parent_lib', cellname='TOP')
        report = self.run_refresh(catalog={'parent_lib': destination, 'policy_sizes': lib},
                                  cell_maps={'TOP': 'parent_lib/TOP'})
        self.assertEqual(report['summary']['replaced_cells'], 1)
        self.assertGreater(report['summary']['xor_markers'], 0)

    def test_unavailable_warning_is_deduplicated_and_available_is_false(self):
        from update_gds_libraries import read_plain
        lib = self.library('gone_lib', 10)
        self.submission(lib)
        layout = pya.Layout()
        layout.read(str(self.base / 'chip.gds'))
        # A second distinct cell from the same unavailable library.
        other = lib.layout().create_cell('SECOND')
        other.shapes(lib.layout().layer(1, 0)).insert(pya.Box(0, 0, 20, 20))
        index = layout.add_lib_cell(lib, other.cell_index())
        layout.cell('TOP').insert(pya.CellInstArray(index, pya.Trans()))
        layout.write(str(self.base / 'chip.gds'))
        lib.delete()
        report = self.run_refresh(catalog={})
        file = report['files'][0]
        self.assertEqual(file['warnings'], ['Original library unavailable gone_lib; no authorized destination.'])
        self.assertEqual(len(file['library_issues']), 2)
        self.assertTrue(all(r['available'] is False for r in file['library_issues']))
        md = (self.root / 'fix/library_replace_report.md').read_text()
        self.assertIn('Warning: Original library unavailable', md)
        self.assertNotIn('Warnings:', md)
        self.assertIn('| Available |', md)

    def test_partial_pcell_base_replacement_is_counted_once(self):
        from unittest.mock import patch
        import update_gds_libraries as updater
        lib, decl = self.pcell_submission()
        decl.factor = 2
        lib.refresh()
        original = updater.resolve_pcell
        def fail_one(source, identity, *args):
            if 'P(width)=##20' in identity['parameters']:
                raise ValueError('Incompatible saved parameters')
            return original(source, identity, *args)
        with patch.object(updater, 'resolve_pcell', fail_one):
            report = self.run_refresh(catalog={'policy_sizes': lib},
                                      pcell_maps={'chip.gds:SIZE1': 'policy_sizes/SIZE1'})
        usage = report['pcell_usage'][0]
        self.assertEqual((usage['used'], usage['selected'], usage['partially_replaced'], usage['unresolved_selected']), (1, 1, 1, 1))
        self.assertEqual((usage['fully_replaced'], usage['preserved']), (0, 0))
        self.assertEqual(report['summary']['replaced_cells'], 2)

    def test_unavailable_unselected_pcell_has_usage_but_no_issues(self):
        import json
        lib, decl = self.pcell_submission()
        lib.delete()
        report = self.run_refresh(catalog={})
        self.assertEqual(report['pcell_usage'][0]['available'], False)
        self.assertEqual(report['summary']['unresolved_reference_cells'], 0)
        self.assertEqual(report['summary']['unavailable_libraries'], 1)
        self.assertEqual(report['files'][0]['warnings'], [])
        self.assertEqual(report['files'][0]['library_issues'], [])
        self.assertNotIn('SIZE1$', json.dumps(report))


    def test_flattened_pcell_variants_are_summary_only(self):
        from update_gds_libraries import read_plain
        lib, decl = self.pcell_submission()
        layout, _ = read_plain(self.base / 'chip.gds')
        options = pya.SaveLayoutOptions()
        options.write_context_info = False
        layout.write(str(self.base / 'chip.gds'), options)
        report = self.run_refresh(catalog={'policy_sizes': lib}, replace_plain=True)
        entry = report['files'][0]
        self.assertEqual(entry['non_library_candidates'], [])
        self.assertEqual(entry['replacements'], [])
        self.assertEqual(entry['pcell_usage'][0]['base_cells'], ['SIZE1'])
        self.assertIsNone(entry['pcell_usage'][0]['library'])
        self.assertEqual(entry['pcell_usage'][0]['used'], 1)
        report = self.run_refresh(catalog={'policy_sizes': lib},
                                  pcell_maps={'chip.gds:SIZE1': 'policy_sizes/SIZE1'})
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['pcell_usage'][0]['unresolved_selected'], 1)

    def parent_variant_case(self, new_width):
        from update_gds_libraries import read_plain
        size_lib, decl = self.pcell_submission()
        parent_lib = self.library('parent_with_variant', cellname='PARENT')
        pl = parent_lib.layout()
        parent = pl.cell('PARENT')
        parent.clear()
        old_variant = pl.add_pcell_variant(size_lib, size_lib.layout().pcell_id('SIZE1'), [10.0])
        parent.insert(pya.CellInstArray(old_variant, pya.Trans()))
        original = pya.Layout()
        top = original.create_cell('TOP')
        pi = original.add_lib_cell(parent_lib, parent.cell_index())
        top.insert(pya.CellInstArray(pi, pya.Trans()))
        unrelated = original.add_pcell_variant(size_lib, size_lib.layout().pcell_id('SIZE1'), [10.0])
        top.insert(pya.CellInstArray(unrelated, pya.Trans(100, 0)))
        original.write(str(self.base / 'chip.gds'))
        new_variant = pl.add_pcell_variant(size_lib, size_lib.layout().pcell_id('SIZE1'), [float(new_width)])
        pl.rename_cell(new_variant, 'SIZE1$99')
        parent.clear()
        parent.insert(pya.CellInstArray(new_variant, pya.Trans()))
        report = self.run_refresh(catalog={'policy_sizes': size_lib, 'parent_with_variant': parent_lib})
        output, _ = read_plain(self.root / 'fix/submission/chip.gds')
        instances = list(output.cell('TOP').each_inst())
        untouched = next(i for i in instances if i.trans.disp.x == 100)
        self.assertEqual(output.cell(untouched.cell_index).bbox().width(), 10)
        self.assertEqual(output.cell('PARENT').bbox().width(), new_width)
        self.assertEqual(report['summary']['pcell_bases_selected'], 0)
        return report

    def test_parent_new_parameters_create_isolated_variant(self):
        report = self.parent_variant_case(20)
        variants = report['files'][0]['pcell_dependency_variants']
        self.assertEqual(sum(r['created'] for r in variants), 1)
        self.assertEqual(report['summary']['pcell_bases_fully_replaced'], 0)
        self.assertTrue(all('SIZE1' not in n for n in report['files'][0]['changes']['added']))

    def test_parent_suffix_only_difference_reuses_variant(self):
        report = self.parent_variant_case(10)
        variants = report['files'][0]['pcell_dependency_variants']
        self.assertEqual(sum(r['created'] for r in variants), 0)
        self.assertEqual(sum(r['reused'] for r in variants), 1)
        self.assertEqual(report['summary']['xor_markers'], 0)
        self.assertEqual(report['summary']['modified_cells'], 0)

    def test_unique_layout_match_narrows_candidates_and_can_replace(self):
        self.submission()
        first = self.library('matching_library', 10)
        other = self.library('different_library', 30)
        catalog = {'matching_library': first, 'different_library': other}
        report = self.run_refresh(catalog=catalog)
        record = report['files'][0]['non_library_candidates'][0]
        self.assertEqual(record['candidates'], ['matching_library/FRAME'])
        self.assertEqual(record['candidate_comparisons'], {'matching_library/FRAME': {'modified': False}})
        self.assertEqual(record['action'], 'preserved')
        report = self.run_refresh(catalog=catalog, replace_plain=True)
        self.assertEqual(report['summary']['replaced_cells'], 1)
        self.assertEqual(report['files'][0]['replacements'][0]['reason'], 'unique-layout-match')

    def test_multiple_or_zero_layout_matches_keep_all_candidates_with_breaks(self):
        self.submission()
        first = self.library('candidate_one', 10)
        second = self.library('candidate_two', 10)
        catalog = {'candidate_one': first, 'candidate_two': second}
        for width in (10, 30):
            for lib in (first, second):
                cell = lib.layout().cell('FRAME')
                cell.clear()
                cell.shapes(lib.layout().layer(1, 0)).insert(pya.Box(0, 0, width, 10))
            report = self.run_refresh(catalog=catalog, replace_plain=True)
            record = report['files'][0]['non_library_candidates'][0]
            self.assertEqual(len(record['candidates']), 2)
            self.assertEqual([item['modified'] for item in record['candidate_comparisons'].values()], [width != 10, width != 10])
            self.assertEqual(report['summary']['replaced_cells'], 0)
            md = (self.root / 'fix/library_replace_report.md').read_text()
            self.assertIn('candidate&#95;one/FRAME<br>candidate&#95;two/FRAME', md)
            self.assertNotIn('&lt;br&gt;', md)
            value = str(width != 10).lower()
            self.assertIn(f'{value}<br>{value}', md)

    def test_single_candidate_comparison_without_replacement(self):
        self.submission()
        library = self.library('single_candidate', 10)
        for width in (10, 30):
            cell = library.layout().cell('FRAME')
            cell.clear()
            cell.shapes(library.layout().layer(1, 0)).insert(pya.Box(0, 0, width, 10))
            report = self.run_refresh(catalog={'single_candidate': library})
            record = report['files'][0]['non_library_candidates'][0]
            self.assertEqual(record['candidate_comparisons']['single_candidate/FRAME']['modified'], width != 10)
            self.assertEqual(record['action'], 'preserved')
            self.assertEqual(report['summary']['modified_cells'], 0)
            self.assertEqual(report['summary']['replaced_cells'], 0)

    def test_layout_match_handles_hierarchy_units_and_fracturing(self):
        from update_gds_libraries import layouts_match
        first, second = pya.Layout(), pya.Layout()
        first.dbu, second.dbu = 0.002, 0.001
        a, b = first.create_cell('A'), second.create_cell('B')
        child = first.create_cell('CHILD')
        child.shapes(first.layer(1, 0)).insert(pya.Box(0, 0, 10, 10))
        a.insert(pya.CellInstArray(child.cell_index(), pya.Trans(10, 0)))
        b.shapes(second.layer(1, 0)).insert(pya.Box(20, 0, 30, 20))
        b.shapes(second.layer(1, 0)).insert(pya.Box(30, 0, 40, 20))
        self.assertTrue(layouts_match(a, b))
        b.shapes(second.layer(2, 0)).insert(pya.Box(20, 0, 40, 20))
        self.assertFalse(layouts_match(a, b))

    def suffixed_submission(self, name='FRAME$8$1', filename='chip.gds'):
        from update_gds_libraries import read_plain
        self.submission(filename=filename)
        path = self.base / filename
        layout, _ = read_plain(path)
        layout.rename_cell(layout.cell('FRAME').cell_index(), name)
        layout.write(str(path))

    def test_static_candidates_ignore_all_dollar_suffixes_on_both_sides(self):
        self.suffixed_submission('FRAME$copy')
        first = self.library('suffix_library', 10, cellname='FRAME$original')
        self.library('unused_numbered', 10, cellname='FRAME16')
        report = self.run_refresh(catalog={'suffix_library': first})
        candidate = report['files'][0]['non_library_candidates'][0]
        self.assertEqual(candidate['local_cell'], 'FRAME$copy')
        self.assertEqual(candidate['candidates'], ['suffix_library/FRAME$original'])
        self.assertEqual(candidate['action'], 'preserved')

    def test_glob_replacements_deduplicate_and_report_patterns(self):
        self.suffixed_submission()
        lib = self.library('glob_destination', 30)
        report = self.run_refresh(catalog={'glob_destination': lib}, cell_maps={
            'FRAME$*': 'glob_destination/FRAME',
            'FRAME$[0-9]$?': 'glob_destination/FRAME',
            'missing*': 'glob_destination/FRAME'})
        self.assertEqual(report['summary']['replaced_cells'], 1)
        replacement = report['files'][0]['replacements'][0]
        self.assertEqual(replacement['local_cell'], 'FRAME$8$1')
        self.assertEqual(replacement['matched_patterns'], ['FRAME$*', 'FRAME$[0-9]$?'])
        self.assertEqual(report['unused_mappings']['cells'], ['missing*'])
        self.assertIn('FRAME$*', (self.root / 'fix/library_replace_report.md').read_text())

    def test_glob_does_not_match_unsuffixed_names_or_pcells(self):
        self.submission()
        lib = self.library('glob_destination', 30)
        report = self.run_refresh(catalog={'glob_destination': lib},
                                  cell_maps={'FRAME$*': 'glob_destination/FRAME'})
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['unused_mappings']['cells'], ['FRAME$*'])
        pcell_lib, _ = self.pcell_submission()
        report = self.run_refresh(catalog={'glob_destination': lib, 'policy_sizes': pcell_lib},
                                  cell_maps={'SIZE1*': 'glob_destination/FRAME'})
        self.assertEqual(report['summary']['replaced_cells'], 0)
        self.assertEqual(report['unused_mappings']['cells'], ['SIZE1*'])

    def test_glob_conflict_in_later_file_prevents_all_publication(self):
        self.suffixed_submission('FRAME$1', 'a.gds')
        self.suffixed_submission('FRAME$2', 'z.gds')
        first = self.library('glob_first', 30)
        second = self.library('glob_second', 40)
        with self.assertRaisesRegex(ValueError, 'Conflicting --replace-cell'):
            self.run_refresh(catalog={'glob_first': first, 'glob_second': second}, cell_maps={
                'FRAME$*': 'glob_first/FRAME', 'FRAME$2': 'glob_second/FRAME'})
        self.assertFalse((self.root / 'fix/submission/a.gds').exists())
        self.assertFalse((self.root / 'fix/library_replace_report.json').exists())


if __name__ == '__main__':
    unittest.main()


class CandidateDataTests(unittest.TestCase):
    def pair(self):
        first, second = pya.Layout(), pya.Layout()
        first.dbu, second.dbu = 0.001, 0.002
        cells = []
        for layout, scale, suffix in ((first, 2, '$2'), (second, 1, '$99')):
            top = layout.create_cell('TOP' + suffix)
            child = layout.create_cell('CHILD' + suffix)
            child.shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, 10 * scale, 10 * scale))
            top.insert(pya.CellInstArray(child.cell_index(), pya.Trans(20 * scale, 0)))
            cells.append(top)
        return first, second, cells

    def test_units_names_and_descendant_data(self):
        from update_gds_libraries import candidate_data_comparison
        first, second, cells = self.pair()
        self.assertEqual(candidate_data_comparison(*cells), {'modified': False})
        second.cell('CHILD$99').set_property('changed', 'yes')
        self.assertEqual(candidate_data_comparison(*cells), {'modified': True})

    def test_text_and_shape_properties_are_data(self):
        from update_gds_libraries import candidate_data_comparison, layouts_match
        first, second, cells = self.pair()
        cells[1].shapes(second.layer(1, 0)).insert(pya.Text('label', pya.Trans()))
        self.assertTrue(layouts_match(*cells))
        self.assertTrue(candidate_data_comparison(*cells)['modified'])
        cells[1].shapes(second.layer(1, 0)).clear()
        shape = next(second.cell('CHILD$99').shapes(second.layer(1, 0)).each())
        shape.set_property('tag', 'different')
        self.assertTrue(candidate_data_comparison(*cells)['modified'])

    def test_unrepresentable_and_missing_comparisons_are_unknown(self):
        from update_gds_libraries import candidate_data_comparison
        first, second, cells = self.pair()
        second.dbu = 1000000
        result = candidate_data_comparison(*cells)
        self.assertIsNone(result['modified'])
        self.assertIn('exact comparison grid', result['reason'])
        self.assertIsNone(candidate_data_comparison(cells[0], None)['modified'])
