import json
from pathlib import Path
import tempfile
import unittest

from xls_extract import extract_xls
from pdf_batch import run_batch


class XLSTests(unittest.TestCase):
    def test_real_xls_cells_merges_and_batch_reuse(self):
        fixture = Path(__file__).with_name('synthetic_fixture.xls')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root = Path(temp)
            inputs = root / 'input'
            inputs.mkdir()
            source = inputs / '参数表.xls'
            source.write_bytes(fixture.read_bytes())
            data = extract_xls(source, root / 'single')
            self.assertEqual(len(data['pages']), 2)
            self.assertEqual(data['pages'][0]['merged_ranges'], [[0, 1, 0, 3]])
            values = {s['cell']: s for s in data['pages'][0]['segments']}
            self.assertEqual(values['B2']['text'], '1.6')
            self.assertEqual(values['B3']['text'], '0012')
            self.assertEqual(values['B4']['number_format'], '0%')
            self.assertEqual(data['pages'][1]['segments'], [])
            # An XLS-only batch needs neither OCR models nor PDF configuration.
            script = Path(__file__).resolve().parents[1] / 'pdf_extract.py'
            if not script.exists():
                script = Path(__file__).with_name('pdf_extract.py')
            _, rows = run_batch(inputs, root / 'output', script)
            self.assertEqual(rows[0]['status'], 'Success')
            self.assertEqual(Path(rows[0]['result']).parent.name, '参数表')
            source.rename(inputs / '改名.xls')
            _, rows = run_batch(inputs, root / 'output', script)
            self.assertEqual(rows[0]['status'], 'Skipped')
            self.assertEqual(Path(rows[0]['result']).parent.name, '改名')


if __name__ == '__main__':
    unittest.main()
