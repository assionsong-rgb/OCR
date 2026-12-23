import tempfile
import unittest
from pathlib import Path
from datetime import datetime
import openpyxl
from xls_extract import extract_xls
from result_json import loads_result
from pdf_batch import run_batch


class XlsxTests(unittest.TestCase):
    def make_book(self, path):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = '参数'
        sheet.append(['板厚', 1.6, True, datetime(2026, 1, 2)])
        sheet['A2'] = '=B1*2'
        sheet.merge_cells('A3:C3')
        sheet['A3'] = '合并项'
        book.create_sheet('隐藏资料').sheet_state = 'hidden'
        book['隐藏资料']['A1'] = '测试'
        book.save(path)
        book.close()

    def test_cells_and_missing_formula_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'合成.xlsx'
            self.make_book(source)
            result = extract_xls(source, root/'result')
            cells = {s['cell']: s for s in result['pages'][0]['segments']}
            self.assertEqual(cells['B1']['raw_value'], 1.6)
            self.assertEqual(cells['C1']['text'], 'TRUE')
            self.assertEqual(cells['D1']['text'], '2026-01-02T00:00:00')
            self.assertIsNone(cells['A2']['raw_value'])
            self.assertEqual(cells['A2']['formula'], '=B1*2')
            self.assertTrue(cells['A2']['warnings'])
            self.assertEqual(result['pages'][0]['merged_ranges'], [[2, 3, 0, 3]])
            self.assertEqual(result['pages'][1]['sheet_visibility'], 1)
            text = (root/'result/extraction.json').read_text(encoding='utf-8')
            self.assertIn('公式', text)
            self.assertEqual(loads_result(text), result)

    def test_batch_and_content_cache(self):
        import csv
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = root/'input'
            inputs.mkdir()
            self.make_book(inputs/'合成.xlsx')
            script = Path(__import__('xls_extract').__file__).with_name('pdf_extract.py')
            for expected in ['Success', 'Skipped']:
                run_batch(inputs, root/'output', script, mode='auto')
                latest = sorted((root/'output').glob('batch_*'), key=lambda p: p.stat().st_mtime_ns)[-1]
                with (latest/'summary.csv').open(encoding='utf-8-sig') as stream:
                    self.assertEqual(list(csv.DictReader(stream))[0]['status'], expected)


if __name__ == '__main__':
    unittest.main()
