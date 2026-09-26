import json
from pathlib import Path
import tempfile
import unittest
import klayout.db as kdb
from compare_netlists import compare_pair, run as compare
from extract_netlists import run as extract, top_name, rule_variables
from netlist_tools import read_netlist


class NetlistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='netlist tests ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def spice(self, path, body='R1 A B 100', ports='A B', top='chip'):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'* fixture\n.SUBCKT {top} {ports}\n{body}\n.ENDS {top}\n')
        return path

    def gds(self, path, top='chip', layer=1):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        layout = kdb.Layout()
        layout.dbu = 0.001
        c = layout.create_cell(top)
        c.shapes(layout.layer(layer, 0)).insert(kdb.Box(0, 0, 10000, 1000))
        c.shapes(layout.layer(layer + 1, 0)).insert(kdb.Box(-1000, 0, 0, 1000))
        c.shapes(layout.layer(layer + 1, 0)).insert(kdb.Box(10000, 0, 11000, 1000))
        layout.write(str(path))
        return path

    def deck(self, name='drawing.lvs', layer=1):
        path = self.root / name
        path.write_text(f'''source($input, $top_cell)
report_lvs($report)
r = input({layer}, 0)
c = input({layer + 1}, 0)
extract_devices(resistor("RES", 10.0), {{"R" => r, "C" => c}})
connect(c, c)
netlist.make_top_level_pins
netlist.write($extracted, RBA::NetlistSpiceWriter::new)
''')
        return path

    def test_equal_renumbered_and_changed_parameter(self):
        a = self.spice('a.cir', 'R1 A internal 100\nR2 internal B 200')
        b = self.spice('b.cir', 'R9 other B 200\nR8 A other 100')
        self.assertEqual(compare_pair(a, b)['status'], 'match')
        b = self.spice('b.cir', 'R9 other B 201\nR8 A other 100')
        self.assertEqual(compare_pair(a, b)['status'], 'mismatch')

    def test_ports_top_and_connectivity(self):
        a = self.spice('a.cir', 'R1 A B 100\nR2 B C 200', 'A B C')
        for body, ports, top in [('R1 A B 100\nR2 A C 200', 'A B C', 'chip'),
                                 ('R1 A B 100\nR2 B C 200', 'A B C D', 'chip'),
                                 ('R1 A B 100\nR2 B C 200', 'A B C', 'other')]:
            b = self.spice('b.cir', body, ports, top)
            self.assertEqual(compare_pair(a, b)['status'], 'mismatch')

    def test_unsupported_input_is_error(self):
        for body in ['X1 A B UNKNOWN', 'V1 A B 5', 'R1 A B 100 FOO=1', '.include "unknown.cir"']:
            with self.subTest(body=body), self.assertRaises((ValueError, RuntimeError)):
                read_netlist(self.spice('bad.cir', body))

    def test_zero_devices(self):
        a, b = self.spice('a.cir', ''), self.spice('b.cir', '')
        self.assertEqual(compare_pair(a, b)['status'], 'match')

    def test_recursive_comparison_and_summaries(self):
        self.spice('a/ord/nested/extracted.cir')
        self.spice('b/ord/nested/extracted.cir')
        self.spice('a/only/extracted.cir')
        self.spice('a/ord/nested/unrelated.cir', 'V1 A B 10')
        output = self.root / 'reports'
        self.assertEqual(compare(self.root/'a', self.root/'b', output), 1)
        summary = json.loads((output/'lvs_summary.json').read_text())
        self.assertEqual(summary['totals']['match'], 1)
        self.assertEqual(summary['totals']['only-first'], 1)
        self.assertIn('## Successful files', (output/'lvs_summary.md').read_text())

    def test_empty_directories_and_malformed_pair(self):
        for name in ('a', 'b'):
            (self.root/name).mkdir()
        self.assertEqual(compare(self.root/'a', self.root/'b', self.root/'out'), 3)
        self.spice('a/extracted.cir', 'X1 A B UNDEFINED')
        self.spice('b/extracted.cir')
        self.assertEqual(compare(self.root/'a', self.root/'b', self.root/'out'), 2)

    def test_top_names_and_variables(self):
        self.assertEqual(top_name('Chip.mdp.GDS'), 'Chip')
        self.assertEqual(top_name('Chip.GDS'), 'Chip')
        for values in [['input=x'], ['top_cell=x'], ['x=1', 'x=2'], ['not valid=1']]:
            with self.assertRaises(ValueError): rule_variables(values)

    def test_top_error_and_failed_manifest(self):
        source = self.gds('base/ord/chip.gds', top='WRONG')
        rule = self.deck()
        self.assertEqual(extract(source, rule), 2)
        manifest = json.loads((source.parent/'extraction_manifest.json').read_text())
        self.assertEqual(manifest['actual_tops'], ['WRONG'])
        self.assertFalse((source.parent/'extracted.cir').exists())
        self.spice('fix/ord/extracted.cir')
        self.assertEqual(compare(self.root/'base', self.root/'fix', self.root/'reports'), 2)

    def test_multiple_sources_and_path_safety(self):
        a = self.gds('base/ord/chip.gds')
        self.gds('base/ord/chip.mdp.gds')
        with self.assertRaisesRegex(ValueError, 'Multiple GDS'):
            extract(self.root/'base', self.deck())
        self.assertFalse((a.parent/'extracted.cir').exists())
        self.spice('other/ord/extracted.cir')
        with self.assertRaises(ValueError):
            compare(self.root/'base', self.root/'other', self.root/'base/reports')

    def test_real_extraction_independent_drawing_mask_decks(self):
        drawing = self.gds('base/ord/chip.gds')
        edited = self.gds('fix/ord/chip.gds')
        mask = self.gds('mask/ord/chip.mdp.gds', layer=11)
        mask2 = self.gds('mask2/ord/chip.mdp.gds', layer=11)
        draw_rule, mask_rule = self.deck(), self.deck('mask.lvs', 11)
        for source, rule in [(drawing, draw_rule), (edited, draw_rule), (mask, mask_rule), (mask2, mask_rule)]:
            self.assertEqual(extract(source, rule), 0,
                             (source.parent/'extraction.log').read_text())
            manifest = json.loads((source.parent/'extraction_manifest.json').read_text())
            self.assertEqual(manifest['counts']['devices'], 1)
        for first, second in [('base', 'fix'), ('base', 'mask'), ('mask', 'mask2')]:
            self.assertEqual(compare(self.root/first, self.root/second, self.root/'reports'), 0)
        # GDS edits invalidate the extracted netlist, even when its bytes are unchanged.
        drawing.write_bytes(drawing.read_bytes() + b'\0\0')
        self.assertEqual(compare(self.root/'base', self.root/'fix', self.root/'reports'), 2)

    def test_failed_rerun_keeps_stale_netlist_but_rejects_it(self):
        source = self.gds('base/ord/chip.gds')
        rule = self.deck()
        self.assertEqual(extract(source, rule), 0)
        netlist = source.parent/'extracted.cir'
        previous = netlist.read_bytes()
        rule.write_text('raise "fixture failure"\n')
        self.assertEqual(extract(source, rule), 2)
        self.assertEqual(previous, netlist.read_bytes())
        reference = self.spice('reference.cir')
        self.assertEqual(compare(netlist, reference, self.root/'reports'), 2)

    def test_model_mismatch_and_direct_files(self):
        a = self.spice('one.cir', 'M1 D G S B NMOS L=1u W=2u', 'D G S B')
        b = self.spice('other.spice', 'M2 D G S B PMOS L=1u W=2u', 'D G S B')
        self.assertEqual(compare(a, b, self.root/'reports'), 1)
        b = self.spice('other.spice', 'M2 D G S B NMOS L=1u W=2u', 'D G S B')
        self.assertEqual(compare(a, b, self.root/'reports'), 0)

    def test_symlink_and_hardlink_output_protection(self):
        source = self.gds('base/ord/chip.gds')
        output = source.parent/'extracted.cir'
        output.symlink_to(source)
        original = source.read_bytes()
        with self.assertRaises(ValueError): extract(source, self.deck())
        self.assertEqual(source.read_bytes(), original)
        a = self.spice('a/extracted.cir')
        self.spice('b/extracted.cir')
        summary = self.root/'summary.json'
        summary.hardlink_to(a)
        with self.assertRaises(ValueError):
            compare(self.root/'a', self.root/'b', self.root/'reports', summary)

    def test_multiple_tops_and_missing_deck_output(self):
        source = self.gds('base/ord/chip.gds')
        layout = kdb.Layout()
        layout.read(str(source))
        layout.create_cell('EXTRA')
        layout.write(str(source))
        self.assertEqual(extract(source, self.deck()), 2)
        record = json.loads((source.parent/'extraction_manifest.json').read_text())
        self.assertEqual(record['actual_tops'], ['EXTRA', 'chip'])
        source = self.gds('base/ord/chip.gds')
        rule = self.root/'no-output.lvs'
        rule.write_text('source($input, $top_cell)\n')
        self.assertEqual(extract(source, rule), 2)
        record = json.loads((source.parent/'extraction_manifest.json').read_text())
        self.assertIn('did not generate', record['errors'][0])

    def test_failed_item_does_not_stop_other_pairs(self):
        self.spice('a/bad/extracted.cir', 'X1 A B undefined')
        self.spice('b/bad/extracted.cir')
        self.spice('a/good/extracted.cir')
        self.spice('b/good/extracted.cir')
        self.assertEqual(compare(self.root/'a', self.root/'b', self.root/'reports'), 2)
        summary = json.loads((self.root/'reports/lvs_summary.json').read_text())
        self.assertEqual(summary['totals']['match'], 1)
        self.assertEqual(summary['totals']['error'], 1)

    def test_parameterized_mos_subcircuits_and_units(self):
        statement = r'XM$1 \$3 S vdd vdd PMOS L=1u W=5.2u AS=14.56p AD=14.56p PS=16u PD=16u'
        a = self.spice('mos.cir', statement, 'S vdd')
        original = a.read_bytes()
        netlist = read_netlist(a)
        device = next(netlist.top_circuit().each_device())
        self.assertEqual(device.device_class().name, 'PMOS')
        for name, value in dict(L=1, W=5.2, AS=14.56, AD=14.56, PS=16, PD=16).items():
            self.assertAlmostEqual(device.parameter(name), value)
        for terminal, net in [('D', '$3'), ('G', 'S'), ('S', 'VDD'), ('B', 'VDD')]:
            self.assertEqual(device.net_for_terminal(terminal).name, net)
        b = self.spice('native.cir', statement.replace('XM$1', 'M2').replace('1u', '1e-6'), 'S vdd')
        self.assertEqual(compare_pair(a, b)['status'], 'match')
        self.assertEqual(a.read_bytes(), original)

    def test_mos_all_parameters_and_model_are_compared(self):
        base = 'XM1 D G S B NMOS L=1u W=5u AS=2p AD=3p PS=4u PD=5u'
        a = self.spice('a.cir', base, 'D G S B')
        for old, new in [('L=1u', 'L=2u'), ('W=5u', 'W=6u'), ('AS=2p', 'AS=9p'),
                         ('AD=3p', 'AD=9p'), ('PS=4u', 'PS=9u'), ('PD=5u', 'PD=9u'),
                         ('NMOS', 'NMOSE'), ('NMOS', 'PMOS'), ('D G S B', 'D G S S')]:
            with self.subTest(change=new):
                b = self.spice('b.cir', base.replace(old, new), 'D G S B')
                self.assertEqual(compare_pair(a, b)['status'], 'mismatch')

    def test_mos_model_validation(self):
        for body in ['XM1 D G S NMOS L=1u W=2u', 'XM1 D G S B NMOS W=2u',
                     'XM1 D G S B PMOS L=1u W=2u UNKNOWN=1',
                     'XM1 D G S B UNKNOWN L=1u W=2u']:
            with self.subTest(body=body), self.assertRaises((ValueError, RuntimeError)):
                read_netlist(self.spice('invalid.cir', body, 'D G S B'))
