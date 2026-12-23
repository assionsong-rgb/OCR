import unittest
import json
from pathlib import Path
import tempfile
from PIL import Image, ImageDraw
from symbol_review import build_symbol_reviews
from review_preview import create_preview, digest


class SymbolReviewTests(unittest.TestCase):
    def test_text_height_gap_repair_and_adjacent_label_context(self):
        image = Image.new('RGB', (600, 180), 'white')
        draw = ImageDraw.Draw(image)
        for x in (10,160,300,440):
            draw.line((x,10,x,90),fill='black',width=2)
        draw.line((10,10,369,10),fill='black',width=2)
        draw.line((374,10,440,10),fill='black',width=2)
        draw.line((10,90,440,90),fill='black',width=2)
        draw.ellipse((370,57,376,63),outline='black',width=1)
        record = {'method':'ocr','width':600,'height':180,'segments':[
            {'id':0,'text':'o','confidence':.4,'bbox':[369,56,378,65]},
            {'id':1,'text':'字段名称','confidence':.95,'bbox':[180,44,250,64]},
            {'id':2,'text':'无 有','confidence':.95,'bbox':[30,44,110,64]},
            {'id':3,'text':'有 下行','confidence':.95,'bbox':[180,110,250,130]},
        ]}
        review = build_symbol_reviews(image,record)['0']
        self.assertEqual(review['reference_text_height_pixels'],20)
        self.assertEqual(review['text_height_source'],'same_row_text')
        self.assertEqual(review['boundary_status'],'four_sides_detected')
        self.assertEqual(review['region_kind'],'label_context')
        self.assertEqual(review['context_segment_ids'],[1])
        self.assertGreaterEqual(review['detail_pixels'][0],review['cell_pixels'][0])
        self.assertGreater(review['cell_pixels'][0],290)
        self.assertLess(review['region_pixels'][0],170)
        self.assertGreater(review['detail_pixels'][2]-review['detail_pixels'][0],40)
        self.assertNotEqual(review['cell_image'],review['detail_image'])

    def fixture(self):
        image = Image.new('RGB', (400, 220), 'white')
        draw = ImageDraw.Draw(image)
        for y in (10, 100):
            draw.line((5, y, 395, y), fill='black', width=2)
        for x in (160, 290):
            draw.line((x, 10, x, 100), fill='black', width=2)
        draw.line((222, 35, 210, 74), fill='black', width=3)
        draw.line((60, 174, 380, 174), fill='black', width=2)
        draw.ellipse((300, 163, 310, 173), outline='black', width=2)
        return image

    def test_cell_slash_and_option_round_mark(self):
        record = {'method':'ocr','width':400,'height':220,'segments':[
            {'id':0,'text':'7','confidence':.4,'bbox':[208,33,225,76]},
            {'id':1,'text':'o','confidence':.43,'bbox':[298,161,313,176]},
            {'id':2,'text':'无 有','confidence':.95,'bbox':[20,157,90,180]},
        ]}
        reviews = build_symbol_reviews(self.fixture(), record)
        self.assertEqual(reviews['0']['region_kind'], 'detected_cell')
        self.assertEqual(reviews['0']['evidence']['decision'], 'possible_slash')
        self.assertEqual(reviews['0']['original_text'], '7')
        self.assertLess(reviews['0']['region_pixels'][0], 161)
        self.assertGreater(reviews['0']['region_pixels'][2], 290)
        self.assertEqual(reviews['1']['region_kind'], 'option_context')
        self.assertTrue(reviews['1']['evidence']['line_nearby'])
        self.assertTrue(reviews['1']['detail_image'].startswith('data:image/png;base64,'))

    def test_real_digit_not_automatically_replaced_and_native_is_skipped(self):
        image = Image.new('RGB', (100,100), 'white')
        ImageDraw.Draw(image).line((50,20,50,70),fill='black',width=3)
        record = {'method':'ocr','width':100,'height':100,'segments':[
            {'id':0,'text':'1','confidence':.5,'bbox':[47,18,54,73]}]}
        review=build_symbol_reviews(image,record)['0']
        self.assertEqual(review['evidence']['decision'],'uncertain')
        self.assertEqual(review['original_text'],'1')
        self.assertNotIn('corrected_text',review)
        record['method']='native'
        self.assertEqual(build_symbol_reviews(image,record),{})

    def test_preview_embeds_crops_and_preserves_result(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            source = root/'synthetic.png'
            self.fixture().save(source)
            record = {'page':1,'method':'ocr','width':400,'height':220,
                      'coordinate_system':'exif_upright_image_pixels_top_left',
                      'segments':[{'id':3,'text':'7','confidence':.4,'bbox':[208,33,225,76]}]}
            result = root/'extraction.json'
            result.write_text(json.dumps({'document_id':digest(source),'pages':[record]}))
            before = digest(result)
            create_preview(source,result,root/'preview')
            page = (root/'preview'/'page_0001.html').read_text(encoding='utf-8')
            self.assertIn('疑似符号',page)
            self.assertIn('symbol_decisions',page)
            self.assertIn('data:image/png;base64,',page)
            self.assertEqual(digest(result),before)


if __name__=='__main__':
    unittest.main()
