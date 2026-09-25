import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1]))
from run_klayout_drc import format_markdown_summary, write_summary


class SummaryTests(unittest.TestCase):
    def test_report_counts_and_markdown_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / 'a.lyrdb'
            first.write_text("<report-database><items><item><category>'Width'</category></item><item><category>'Width'</category></item></items></report-database>")
            second = root / 'b.lyrdb'
            second.write_text('<report-database><items /></report-database>')
            third = root / 'c.lyrdb'
            third.write_text("<report-database><items><item><category>'Width'</category></item></items></report-database>")
            destination = root / 'custom.json'
            write_summary(destination, [first, second, third])
            data = json.loads(destination.read_text())
            self.assertEqual(data['reports']['a.gds']['violations'], 2)
            md = destination.with_suffix('.md').read_text()
            for expected in ['| a.gds | 2 | 1 |', '| b.gds | 0 | 0 |',
                             '| Chips checked | 3 |', '| Chips with errors | 2 |',
                             '| Chips without errors | 1 |', '| Total errors | 3 |',
                             '| Width | 3 |', '## Files without DRC errors', '- b.gds']:
                self.assertIn(expected, md)
            self.assertGreater(md.index('## Total summary'), md.index('### c.gds'))
            self.assertGreater(md.index('## Files without DRC errors'), md.index('## Total summary'))
            self.assertNotIn('### b.gds', md)
            self.assertNotIn('No DRC errors.', md)
            self.assertNotIn('KLayout report', md)
            self.assertNotIn('.lyrdb', md)

    def test_empty_summary_and_markdown_escaping(self):
        empty = format_markdown_summary({'reports': {}})
        self.assertIn('| Total errors | 0 |', empty)
        self.assertIn('No chips were checked.', empty)
        md = format_markdown_summary({'reports': {'a|b.gds': {
            'violations': 1, 'rules': {'<width>|test\nnext': 1}}}})
        self.assertIn('a&#124;b.gds', md)
        self.assertIn('&lt;width&gt;&#124;test next', md)


if __name__ == '__main__':
    unittest.main()
