import unittest
from PIL import Image, ImageDraw
import numpy as np
from image_correction import estimate_skew, rotate_image, recognize_corrected


class CorrectionTests(unittest.TestCase):
    def test_skew_reduced_on_synthetic_table(self):
        image = Image.new('RGB', (800, 600), 'white')
        draw = ImageDraw.Draw(image)
        for y in range(100, 500, 60):
            draw.line((60, y, 740, y), fill='black', width=3)
        tilted, _ = rotate_image(image, 7)
        skew, _ = estimate_skew(tilted)
        self.assertAlmostEqual(skew, -7, delta=1)
        corrected, _ = rotate_image(tilted, skew)
        after, _ = estimate_skew(corrected)
        self.assertLess(abs(after), .5)

    def test_quarter_turn_choice_and_inverse_bbox(self):
        image = Image.new('RGB', (100, 200), 'white')
        calls = []
        def fake(candidate):
            calls.append(candidate.size)
            # The 90 degree candidate wins decisively.
            return [{'id': 0, 'text': 'SYNTHETIC',
                     'confidence': .99 if len(calls) == 2 else .1,
                     'bbox': [10, 20, 50, 60]}]
        segments, info = recognize_corrected(image, fake)
        self.assertEqual(info['orientation_degrees_ccw'], 90)
        transform = np.array(info['original_to_corrected_matrix'])
        inverse = np.linalg.inv(transform)
        corners = np.array([[10,20,1],[50,20,1],[50,60,1],[10,60,1]]) @ inverse.T
        expected = [max(0,corners[:,0].min()), max(0,corners[:,1].min()),
                    min(100,corners[:,0].max()), min(200,corners[:,1].max())]
        np.testing.assert_allclose(segments[0]['bbox'],expected)
        self.assertEqual(len(calls),4)


if __name__ == '__main__':
    unittest.main()
