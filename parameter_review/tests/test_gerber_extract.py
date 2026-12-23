from result_json import loads_result
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from gerber_extract import extract, parse_file

GERBER = '''G04 synthetic only*
%FSLAX24Y24*%
%MOMM*%
%TF.FileFunction,Copper,L1,Top*%
%ADD10C,0.200*%
D10*
X000000Y000000D02*
X100000Y000000D01*
X100000Y050000D03*
M02*
'''
DRILL = '''M48
METRIC,TZ
T01C0.8
%
T01
X1.0Y2.0
X3.0Y4.0
M30
'''


class GerberTests(unittest.TestCase):
    def test_metric_bounds_not_board_size(self):
        r = parse_file('top.gbr', GERBER.encode(), 'gerber')
        self.assertEqual(r['object_counts'], {'Line': 1, 'Flash': 1})
        self.assertAlmostEqual(r['parameter_candidates'][0]['raw_value'], 10.2)
        self.assertEqual(r['circular_stroke_widths_mm'][0]['width'], .2)
        self.assertIn('.FileFunction', r['file_attributes'])
        self.assertNotIn('board_width', [c['field'] for c in r['parameter_candidates']])

    def test_inch_conversion(self):
        text = GERBER.replace('MOMM', 'MOIN').replace('0.200', '0.010').replace('X100000', 'X010000')
        r = parse_file('inch.gbr', text.encode(), 'gerber')
        self.assertAlmostEqual(r['parameter_candidates'][0]['raw_value'], 25.654)

    def test_drill(self):
        r = parse_file('holes.drl', DRILL.encode(), 'excellon')
        self.assertEqual(r['drill_tools_mm'], [{'diameter': .8, 'operation_type': 'Flash', 'operations': 2}])

    def test_zip_mixed_and_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root/'input.zip', 'w') as z:
                z.writestr('board/top.gbr', GERBER)
                z.writestr('board/photo.jpg', b'not an image, synthetic')
                z.writestr('board/nested.zip', b'unsupported')
            r = extract(root/'input.zip', root/'out')
            self.assertEqual(r['status'], 'partial')
            self.assertEqual(len(r['skipped_files']), 1)
            saved = loads_result((root/'out/gerber_extraction.json').read_text(encoding='utf-8'))
            self.assertTrue((root/'out'/saved['files'][0]['geometry_file']).is_file())
            with self.assertRaises(ValueError):
                extract(root/'input.zip', root/'out')

    def test_zip_slip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root/'bad.zip', 'w') as z:
                z.writestr('../escape.gbr', GERBER)
            with self.assertRaises(ValueError):
                extract(root/'bad.zip', root/'out')
            self.assertFalse((root/'out').exists())

    def test_include_rejected(self):
        with self.assertRaises(ValueError):
            parse_file('include.gbr', (GERBER + '%IFsecret.gbr*%').encode(), 'gerber')

    def test_region_arc_clear_preserved(self):
        extra = '''G75*
X000000Y000000D02*
G03X010000Y010000I000000J010000D01*
G01*
%LPC*%
G36*
X000000Y000000D02*
X010000Y000000D01*
X010000Y010000D01*
X000000Y000000D01*
G37*
M02*
'''
        r = parse_file('region.gbr', GERBER.replace('M02*', extra).encode(), 'gerber')
        self.assertEqual(r['object_counts']['Arc'], 1)
        self.assertEqual(r['object_counts']['Region'], 1)
        self.assertFalse(r['objects'][-1]['data']['polarity_dark'])
        json.dumps(r, allow_nan=False)

    def test_empty_geometry_is_explained_and_pretty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'empty.gbr').write_text('%FSLAX24Y24*%\n%MOMM*%\n%ADD10C,0.2*%\nM02*\n')
            result = extract(root/'empty.gbr', root/'out')
            self.assertEqual(result['status'], 'failed')
            record = result['files'][0]
            self.assertEqual(record['status'], 'empty')
            raw = (root/'out'/record['geometry_file']).read_text(encoding='utf-8')
            self.assertGreater(len(raw.splitlines()), 5)
            detail = loads_result(raw)
            self.assertEqual(detail['source_file'], 'empty.gbr')
            self.assertEqual(detail['objects'], [])
            self.assertEqual(detail['object_count'], 0)
            self.assertEqual(detail['diagnostic']['code'], 'no_parsed_graphic_objects')

    def test_nonempty_geometry_preserved_with_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'top.gbr').write_text(GERBER)
            result = extract(root/'top.gbr', root/'out')
            detail = loads_result((root/'out'/result['files'][0]['geometry_file']).read_text(encoding='utf-8'))
            self.assertEqual(detail['object_count'], 2)
            self.assertIsNone(detail['diagnostic'])
            self.assertEqual(len(detail['objects']), 2)


if __name__ == '__main__':
    unittest.main()
