import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
import pya
from input_selection import gds_inputs, protect_inputs, add_input_arguments, selected_input
from copy_gdsii_drawing_files import copy_drawing_files
from run_klayout_drc import run_drc
from convert_gds_to_mdp import convert_gds_files
from check_collinear_edges import check_files
from update_gds_libraries import refresh_files
from gds_merge import merge_manifest_cells_to_aggregate


class FileInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.collection = self.root / 'sources'
        self.source = self.collection / 'ord-1'
        self.source.mkdir(parents=True)
        self.output = self.root / 'output'
        self.output.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def gds(self, name, width=10, bad=False):
        path = self.source / name
        layout = pya.Layout()
        cell = layout.create_cell('TOP')
        if bad:
            points = [(0,0),(10,0),(10,5),(5,5),(15,0),(15,5),(0,5)]
            cell.shapes(layout.layer(1,0)).insert(pya.Polygon([pya.Point(*p) for p in points]))
        else:
            cell.shapes(layout.layer(1,0)).insert(pya.Box(0,0,width,10))
        layout.write(str(path))
        return path

    def test_selection_and_aliases(self):
        first = self.gds('A.GDS')
        self.gds('b.gds')
        (self.source/'ignored.txt').write_text('x')
        self.assertEqual(gds_inputs(first), [first])
        self.assertEqual(len(gds_inputs(self.collection)), 2)
        with self.assertRaises(ValueError):
            gds_inputs(self.source/'ignored.txt')
        with self.assertRaises(FileNotFoundError):
            gds_inputs(self.source/'absent')
        alias = self.output/'alias.gds'
        alias.hardlink_to(first)
        with self.assertRaises(ValueError):
            protect_inputs([alias], [first])

    def test_copy_single_manifest_and_direct_gds(self):
        first = self.gds('A.GDS')
        self.gds('b.gds')
        manifest = self.source/'one.JSON'
        manifest.write_text(json.dumps({'gdsiiDrawingFiles': ['A.GDS']}))
        self.assertEqual(copy_drawing_files(manifest, self.output), 1)
        self.assertEqual([p.relative_to(self.output).as_posix() for p in self.output.rglob('*.GDS')], ['ord-1/A.GDS'])
        self.assertEqual(copy_drawing_files(first, self.output), 1)
        with self.assertRaises(ValueError):
            copy_drawing_files(first, self.collection)

    def test_drc_single_file_summary_and_no_sibling_invocation(self):
        first = self.gds('A.GDS')
        self.gds('b.gds')
        rule = self.root/'run.drc'
        rule.write_text('')
        def fake(command, **kwargs):
            report = next(arg[7:] for arg in command if arg.startswith('report='))
            Path(report).write_text('<report-database><items/></report-database>')
        with patch('run_klayout_drc.subprocess.run', side_effect=fake) as runner:
            self.assertEqual(run_drc(first, self.root), 1)
            self.assertEqual(runner.call_count, 1)
        summary = json.loads((self.source/'drc_summary.json').read_text())
        self.assertEqual(list(summary['reports']), ['ord-1/A.GDS'])
        self.assertTrue((self.source/'drc_summary.md').is_file())
        self.assertFalse((self.source/'b.lyrdb').exists())

    def test_converter_single_file(self):
        first = self.gds('A.GDS')
        self.gds('b.gds')
        rule = self.root/'rule.drc'; rule.touch()
        converter = self.root/'converter.py'; converter.touch()
        with patch('convert_gds_to_mdp.subprocess.run') as runner:
            self.assertEqual(convert_gds_files(first, self.output, converter, rule), 1)
            self.assertEqual(runner.call_count, 1)
            self.assertEqual(runner.call_args.args[0][-1], str(self.output/'ord-1/A.mdp.gds'))

    def test_library_refresh_single_file(self):
        first = self.gds('A.GDS')
        self.gds('b.gds')
        untouched = self.output/'b.gds'; untouched.write_bytes(b'unchanged')
        self.assertEqual(refresh_files(first, self.output, catalog={}), 1)
        summary = json.loads((self.output/'ord-1/library_replace_report.json').read_text())
        self.assertEqual(summary['configuration']['input_type'], 'file')
        self.assertEqual(len(summary['files']), 1)
        self.assertEqual(untouched.read_bytes(), b'unchanged')

    def test_collinear_directory_continues_after_findings(self):
        self.gds('a.gds', bad=True); self.gds('b.GDS', bad=True)
        self.assertEqual(check_files(self.collection), 1)
        self.assertTrue((self.source/'a.collinear.lyrdb').is_file())
        self.assertTrue((self.source/'b.collinear.lyrdb').is_file())
        with self.assertRaises(ValueError):
            check_files(self.source, report=self.output/'one.txt')
        self.assertEqual(check_files(self.output), 0)

    def test_merge_single_ord_only_and_unmapped_rejected(self):
        renamed = self.collection / 'unassigned'
        self.source.rename(renamed)
        self.source = renamed
        source = self.gds('tr_1um_ZEP.mdp.GDS', width=20)
        self.gds('tr_1um_ishikai01.gds', width=99)
        aggregate = self.root/'aggregate.gds'
        layout = pya.Layout()
        for name in ('ZEP','OTHER'):
            layout.create_cell(name).shapes(layout.layer(1,0)).insert(pya.Box(0,0,10,10))
        layout.write(str(aggregate))
        manifest = self.root/'manifest.json'
        manifest.write_text(json.dumps({'entries': [
            {'type':'user','orderId':'ORD-260820-054538-01','gdsTopCell':'ZEP'},
            {'type':'user','orderId':'ORD-260530-202824-01','gdsTopCell':'OTHER'}]}))
        target = self.output/'aggregate.gds'
        self.assertEqual(merge_manifest_cells_to_aggregate(aggregate,target,source,manifest,'replace'),1)
        result=pya.Layout();result.read(str(target))
        self.assertEqual(result.cell('ZEP').bbox().width(),20)
        self.assertEqual(result.cell('OTHER').bbox().width(),10)
        with self.assertRaises(ValueError):
            merge_manifest_cells_to_aggregate(aggregate,target,self.gds('unmapped.gds'),manifest,'replace')

    def test_nested_duplicate_names_and_exact_depth(self):
        first = self.gds('chip.GDS')
        other = self.collection / 'ord-2'
        other.mkdir()
        second = other / first.name
        second.write_bytes(first.read_bytes())
        (self.collection / 'ignored.gds').write_bytes(first.read_bytes())
        deeper = other / 'deep'
        deeper.mkdir()
        (deeper / 'ignored.gds').write_bytes(first.read_bytes())
        self.assertEqual(gds_inputs(self.collection), [first, second])
        rule = self.root / 'run.drc'
        rule.touch()
        def fake(command, **kwargs):
            report = Path(next(arg[7:] for arg in command if arg.startswith('report=')))
            report.write_text('<report-database><items/></report-database>')
        with patch('run_klayout_drc.subprocess.run', side_effect=fake):
            self.assertEqual(run_drc(self.collection, self.root, output_dir=self.output), 2)
        summary = json.loads((self.output / 'drc_summary.json').read_text())
        self.assertEqual(list(summary['reports']), ['ord-1/chip.GDS', 'ord-2/chip.GDS'])
        for item in summary['reports'].values():
            self.assertTrue((self.output / item['report']).is_file())
        self.assertEqual(refresh_files(self.collection, self.output, catalog={}), 2)
        report = json.loads((self.output / 'library_replace_report.json').read_text())
        self.assertEqual([f['source_id'] for f in report['files']], ['ord-1/chip.GDS', 'ord-2/chip.GDS'])
        for submission in ('ord-1', 'ord-2'):
            self.assertTrue((self.output / submission / 'chip.GDS').is_file())
            self.assertTrue((self.output / submission / 'chip_xor.lyrdb').is_file())
        converter = self.root / 'converter.py'
        converter.touch()
        with patch('convert_gds_to_mdp.subprocess.run') as runner:
            self.assertEqual(convert_gds_files(self.collection, self.output, converter, rule), 2)
            self.assertEqual({Path(call.args[0][-1]).parent.name for call in runner.call_args_list}, {'ord-1', 'ord-2'})
        self.assertEqual(check_files(self.collection, output_dir=self.output), 0)
        self.assertTrue((self.output / 'ord-2/chip.collinear.lyrdb').is_file())

    def test_single_report_routing_preserves_batch_summaries(self):
        source = self.gds('chip.gds')
        batch = self.output / 'library_replace_report.json'
        batch.write_text('batch sentinel')
        refresh_files(source, self.output, catalog={})
        self.assertEqual(batch.read_text(), 'batch sentinel')
        report_dir = self.output / 'ord-1'
        report = json.loads((report_dir / 'library_replace_report.json').read_text())
        self.assertEqual(len(report['files']), 1)
        self.assertTrue((report_dir / 'library_replace_report.md').is_file())
        self.assertFalse((self.source / 'library_replace_report.json').exists())
        self.assertFalse((self.source / 'library_replace_report.md').exists())
        self.assertTrue((report_dir / report['files'][0]['xor']['report']).is_file())
        self.assertTrue((report_dir / report['files'][0]['output_report_path']).is_file())
        rule = self.root / 'run.drc'
        rule.touch()
        def fake(command, **kwargs):
            Path(next(arg[7:] for arg in command if arg.startswith('report='))).write_text('<report-database><items/></report-database>')
        batch_drc = self.output / 'drc_summary.json'
        batch_drc.write_text('batch DRC sentinel')
        with patch('run_klayout_drc.subprocess.run', side_effect=fake):
            run_drc(source, self.root, output_dir=self.output)
        self.assertEqual(batch_drc.read_text(), 'batch DRC sentinel')
        self.assertTrue((report_dir / 'drc_summary.md').is_file())
        self.assertFalse((self.source / 'drc_summary.md').exists())
        drc = json.loads((report_dir / 'drc_summary.json').read_text())
        self.assertTrue((report_dir / drc['reports']['ord-1/chip.gds']['report']).is_file())
        self.assertTrue((self.output / 'ord-1/chip.lyrdb').is_file())

    def test_copy_duplicate_names_and_colliding_submission_names(self):
        users = self.root / 'users'
        for name, data in [('ord-1', b'first'), ('ord-2', b'second')]:
            folder = users / name
            folder.mkdir(parents=True)
            (folder / 'chip.gds').write_bytes(data)
            (folder / 'manifest.json').write_text('{"gdsiiDrawingFiles": "chip.gds"}')
        self.assertEqual(copy_drawing_files(users, self.output), 2)
        self.assertEqual((self.output / 'ord-1/chip.gds').read_bytes(), b'first')
        self.assertEqual((self.output / 'ord-2/chip.gds').read_bytes(), b'second')
        duplicate = users / 'nested/ord-1'
        duplicate.mkdir(parents=True)
        (duplicate / 'chip.gds').write_bytes(b'conflict')
        (duplicate / 'manifest.json').write_text('{"gdsiiDrawingFiles": "chip.gds"}')
        target = self.root / 'new-output'
        with self.assertRaisesRegex(ValueError, 'collision'):
            copy_drawing_files(users, target)
        self.assertFalse(target.exists())

    def test_ambiguous_pcell_file_selector_fails_before_output(self):
        first = self.gds('chip.gds')
        other = self.collection / 'ord-2'
        other.mkdir()
        (other / first.name).write_bytes(first.read_bytes())
        target = self.root / 'new-output'
        with self.assertRaisesRegex(ValueError, 'Ambiguous PCell'):
            refresh_files(self.collection, target, catalog={}, pcell_maps={'chip.gds:BASE': 'LIB/BASE'})
        self.assertFalse(target.exists())

    def test_merge_duplicate_filenames_uses_submission_identity(self):
        first = self.gds('chip.gds', width=20)
        first_dir = self.collection / 'ord_260820_054538_01'
        self.source.rename(first_dir)
        self.source = first_dir
        second_dir = self.collection / 'ORD-260530-202824-01'
        second_dir.mkdir()
        second = second_dir / 'chip.gds'
        second.write_bytes((first_dir / first.name).read_bytes())
        aggregate = self.root / 'aggregate.gds'
        layout = pya.Layout()
        for name in ('ZEP', 'OTHER'):
            layout.create_cell(name).shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, 5, 5))
        layout.write(str(aggregate))
        manifest = self.root / 'manifest.json'
        manifest.write_text(json.dumps({'entries': [
            {'type': 'user', 'orderId': 'ORD-260820-054538-01', 'gdsTopCell': 'ZEP'},
            {'type': 'user', 'orderId': 'ORD-260530-202824-01', 'gdsTopCell': 'OTHER'}]}))
        target = self.output / 'aggregate.gds'
        self.assertEqual(merge_manifest_cells_to_aggregate(aggregate, target, self.collection, manifest, 'replace'), 2)
        result = pya.Layout()
        result.read(str(target))
        self.assertEqual([result.cell(name).bbox().width() for name in ('ZEP', 'OTHER')], [20, 20])
        # Single-file mode ignores the sibling submission with the same basename.
        self.assertEqual(merge_manifest_cells_to_aggregate(aggregate, target, second, manifest, 'replace'), 1)
        result = pya.Layout()
        result.read(str(target))
        self.assertEqual(result.cell('ZEP').bbox().width(), 5)
        self.assertEqual(result.cell('OTHER').bbox().width(), 20)
        (first_dir / 'another.gds').write_bytes(second.read_bytes())
        self.assertEqual(merge_manifest_cells_to_aggregate(aggregate, target, self.collection, manifest, 'replace'), 1)
        result = pya.Layout()
        result.read(str(target))
        self.assertEqual(result.cell('ZEP').bbox().width(), 5)

    def test_merge_explicit_ord_and_mapping_diagnostics(self):
        source = self.gds('unmapped.gds', width=20)
        aggregate = self.root / 'aggregate.gds'
        layout = pya.Layout()
        layout.create_cell('TARGET').shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, 5, 5))
        layout.write(str(aggregate))
        manifest = self.root / 'manifest.json'
        entry = {'type': 'user', 'orderId': 'ORD-123', 'gdsTopCell': 'TARGET'}
        manifest.write_text(json.dumps({'entries': [entry]}))
        target = self.output / 'merged.gds'
        self.assertEqual(merge_manifest_cells_to_aggregate(
            aggregate, target, source, manifest, 'replace', order_id='ord_123'), 1)
        result = pya.Layout()
        result.read(str(target))
        self.assertEqual(result.cell('TARGET').bbox().width(), 20)
        original = target.read_bytes()
        with self.assertRaisesRegex(ValueError, 'single GDS'):
            merge_manifest_cells_to_aggregate(aggregate, target, self.collection, manifest, 'replace', order_id='ORD-123')
        for entries, requested, reason in [
            ([entry], 'ORD-404', 'no matching ORD'),
            ([entry, entry], 'ORD-123', 'multiple matching ORD'),
            ([dict(entry, gdsTopCell='')], 'ORD-123', 'no gdsTopCell'),
        ]:
            manifest.write_text(json.dumps({'entries': entries}))
            with self.assertRaisesRegex(ValueError, reason) as caught:
                merge_manifest_cells_to_aggregate(aggregate, target, source, manifest, 'replace', order_id=requested)
            self.assertIn(str(source), str(caught.exception))
            self.assertIn(str(manifest), str(caught.exception))
            self.assertIn(requested, str(caught.exception))
            self.assertEqual(target.read_bytes(), original)

    def test_merge_directory_identity_precedes_filename(self):
        source = self.gds('tr_1um_ZEP.mdp.gds', width=20)
        # Parent ORD wins even though the filename maps to a different entry.
        aggregate = self.root / 'aggregate.gds'
        layout = pya.Layout()
        for name in ('TARGET', 'ZEP'):
            layout.create_cell(name).shapes(layout.layer(1, 0)).insert(pya.Box(0, 0, 5, 5))
        layout.write(str(aggregate))
        manifest = self.root / 'manifest.json'
        manifest.write_text(json.dumps({'entries': [
            {'type': 'user', 'orderId': 'ORD-1', 'gdsTopCell': 'TARGET'},
            {'type': 'user', 'orderId': 'ORD-260820-054538-01', 'gdsTopCell': 'ZEP'}]}))
        target = self.output / 'merged.gds'
        self.assertEqual(merge_manifest_cells_to_aggregate(aggregate, target, source, manifest, 'replace'), 1)
        result = pya.Layout()
        result.read(str(target))
        self.assertEqual(result.cell('TARGET').bbox().width(), 20)
        self.assertEqual(result.cell('ZEP').bbox().width(), 5)
        unknown = self.collection / 'ORD-404'
        self.source.rename(unknown)
        with self.assertRaisesRegex(ValueError, 'no matching ORD'):
            merge_manifest_cells_to_aggregate(aggregate, target, unknown / source.name, manifest, 'replace')

    def test_cli_conflicts_and_legacy_file_rejection(self):
        first=self.gds('a.gds')
        repo=Path(__file__).parents[1]
        for script, legacy in [('run_klayout_drc.py','--gds-dir'),('convert_gds_to_mdp.py','--input-dir'),
                               ('update_gds_libraries.py','--input-dir'),('gds_merge.py','--gds-dir')]:
            for options in [ ['--input',str(first),legacy,str(self.source)], [legacy,str(first)] ]:
                result=subprocess.run([sys.executable,str(repo/script),*options],capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0,(script,options))
        for script in ('check_collinear_edges.py','copy_gdsii_drawing_files.py'):
            result=subprocess.run([sys.executable,str(repo/script),str(first),'--input',str(first)],capture_output=True,text=True)
            self.assertEqual(result.returncode,2,script)

    def test_helper_forwards_selection(self):
        repo=Path(__file__).parents[1]
        bindir=self.root/'.venv/bin';bindir.mkdir(parents=True)
        fake=bindir/'python'
        fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n');fake.chmod(0o755)
        result=subprocess.run(['zsh',str(repo/'update_libraries'),'--input','one file.gds'],cwd=self.root,capture_output=True,text=True,check=True)
        self.assertNotIn('--input-dir',result.stdout)
        self.assertIn('--input\none file.gds\n',result.stdout)


    def test_empty_directories_do_not_invoke_external_tools(self):
        rule=self.root/'run.drc'; rule.touch()
        converter=self.root/'converter.py'; converter.touch()
        with patch('subprocess.run') as runner:
            self.assertEqual(run_drc(self.source, self.root),0)
            self.assertEqual(convert_gds_files(self.source,self.output,converter,rule),0)
            runner.assert_not_called()
        self.assertEqual(copy_drawing_files(self.source,self.output),0)
        self.assertEqual(refresh_files(self.source,self.output,catalog={}),0)
        manifest=self.root/'manifest.json';manifest.write_text('{"entries": []}')
        self.assertEqual(merge_manifest_cells_to_aggregate(self.root/'absent.gds',self.output/'new.gds',self.source,manifest,'replace'),0)
        self.assertFalse((self.output/'new.gds').exists())

    def test_report_destination_collisions_are_rejected(self):
        source = self.gds('same.gds')
        shared = self.output/'shared.report'
        with self.assertRaises(ValueError):
            check_files(source, report=shared, lyrdb=shared)
        self.assertFalse(shared.exists())


if __name__=='__main__':
    unittest.main()
