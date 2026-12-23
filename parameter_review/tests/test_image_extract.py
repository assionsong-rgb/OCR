from pathlib import Path
import tempfile
import unittest
from PIL import Image
from image_extract import extract_image


class ImageTests(unittest.TestCase):
    def test_exif_orientation_and_confidence(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp)
            exif=Image.Exif(); exif[274]=6
            Image.new('RGB',(80,40),'white').save(root/'synthetic.jpg',exif=exif)
            def fake(image):
                self.assertEqual(image.size,(40,80))
                return [{'id':0,'text':'SYNTHETIC','confidence':.95,'bbox':[1,2,20,30]}]
            result=extract_image(root/'synthetic.jpg',root/'out',ocr=fake,auto_correct=False)
            self.assertEqual(result['pages'][0]['segments'][0]['confidence'],.95)
            self.assertEqual(result['pages'][0]['coordinate_system'],'exif_upright_image_pixels_top_left')
            with self.assertRaises(FileExistsError): extract_image(root/'synthetic.jpg',root/'out',ocr=fake,auto_correct=False)

    def test_transparent_image_white_background(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp)
            Image.new('RGBA',(20,20),(0,0,0,0)).save(root/'synthetic.png')
            def fake(image):
                self.assertEqual(image.getpixel((0,0)),(255,255,255))
                return []
            result=extract_image(root/'synthetic.png',root/'out',ocr=fake,auto_correct=False)
            self.assertEqual(len(result['pages']),1)


if __name__=='__main__': unittest.main()
