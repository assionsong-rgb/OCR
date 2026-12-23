import unittest
from unittest.mock import patch
from PIL import Image
from crop_recognition import refine_segments, map_refinement_coordinates
from pdf_extract import LocalOCR


class CropRecognitionTests(unittest.TestCase):
    def review(self, decision='possible_slash'):
        return {'detail_pixels':[10,10,40,40], 'cell_pixels':[0,0,70,60],
                'region_pixels':[0,0,100,60], 'reference_text_height_pixels':20,
                'evidence':{'decision':decision}}

    def test_two_distinct_crops_change_main_text_and_preserve_first_result(self):
        original=[{'id':1,'text':'7','confidence':.4,'bbox':[20,20,30,30]}]
        sizes=[]
        def recognize(image):
            sizes.append(image.size)
            return ('Field /',.99) if image.width==100 else ('/',.96)
        with patch('symbol_review.build_symbol_reviews',return_value={'0':self.review()}):
            result=refine_segments(Image.new('RGB',(100,60),'white'),original,recognize)
        self.assertEqual(result[0]['text'],'/')
        self.assertEqual(original[0]['text'],'7')
        self.assertEqual(result[0]['crop_refinement']['original_text'],'7')
        self.assertEqual(len(set(sizes)),3)
        self.assertFalse(result[0]['crop_refinement']['human_verified'])

    def test_conflicts_and_round_marks_stay_for_review(self):
        for decision in ['possible_slash','round_symbol_or_letter']:
            calls=[]
            def recognize(image):
                calls.append(image.size)
                return ('/' if len(calls)==1 else '0',.96)
            original=[{'id':0,'text':'o','confidence':.4,'bbox':[20,20,30,30]}]
            with patch('symbol_review.build_symbol_reviews',return_value={'0':self.review(decision)}):
                result=refine_segments(Image.new('RGB',(100,60),'white'),original,recognize)
            self.assertEqual(result[0]['text'],'o')
            self.assertEqual(result[0]['crop_refinement']['selection'],'needs_review')

    def test_crop_failure_preserves_first_result_and_coordinates_map(self):
        original=[{'id':0,'text':'7','confidence':.4,'bbox':[20,20,30,30]}]
        with patch('symbol_review.build_symbol_reviews',return_value={'0':self.review()}):
            result=refine_segments(Image.new('RGB',(100,60),'white'),original,
                                   lambda image: (_ for _ in ()).throw(RuntimeError('synthetic')))
        self.assertEqual(result[0]['text'],'7')
        map_refinement_coordinates(result[0],lambda box:[value/2 for value in box],'page_points_top_left')
        self.assertEqual(result[0]['crop_refinement']['candidates'][0]['bbox'],[5,5,20,20])
        self.assertEqual(result[0]['crop_refinement']['candidates'][0]['error_type'],'RuntimeError')

    def test_round_mark_requires_independent_crops_and_narrative_context(self):
        original=[{'id':0,'text':'o','confidence':.4,'bbox':[20,20,30,30]}]
        def recognize(image):
            return ('有。',.96) if image.width==100 else ('。',.96)
        with patch('symbol_review.build_symbol_reviews',return_value={'0':self.review('round_symbol_or_letter')}):
            result=refine_segments(Image.new('RGB',(100,60),'white'),original,recognize)
        self.assertEqual(result[0]['text'],'。')
        # Identical crop coordinates are evaluated once and never count as two votes.
        review=self.review()
        review['cell_pixels']=[10,0,40,60]
        with patch('symbol_review.build_symbol_reviews',return_value={'0':review}):
            result=refine_segments(Image.new('RGB',(100,60),'white'),original,lambda image:('/',.96))
        self.assertEqual(result[0]['text'],'o')

    def test_normal_call_entry_invokes_refinement(self):
        engine=LocalOCR.__new__(LocalOCR)
        engine.crop_refine=True
        engine.detect=lambda image:[{'id':0,'text':'7','confidence':.4,'bbox':[20,20,30,30]}]
        engine.recognize_line=lambda image:('/',.96)
        with patch('symbol_review.build_symbol_reviews',return_value={'0':self.review()}):
            result=engine(Image.new('RGB',(100,60),'white'))
        self.assertEqual(result[0]['text'],'/')

    def test_context_symbol_requires_exact_known_label_alignment(self):
        original=[{'id':1,'text':'7','confidence':.4,'bbox':[20,20,30,30]},
                  {'id':2,'text':'模具费','confidence':.95,'bbox':[0,20,15,30]}]
        review=self.review()
        review['context_segment_ids']=[2]
        def recognize(image):
            if image.width==100:
                return '模具费/',.96
            return ('/' if image.width==30 else '1'),.96
        with patch('symbol_review.build_symbol_reviews',return_value={'0':review}):
            result=refine_segments(Image.new('RGB',(100,60),'white'),original,recognize)
        self.assertEqual(result[0]['text'],'/')
        self.assertEqual(result[0]['crop_refinement']['candidates'][-1]['aligned_symbol'],'/')


if __name__=='__main__':
    unittest.main()
