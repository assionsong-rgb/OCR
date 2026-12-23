import tempfile
import unittest
from pathlib import Path
from PIL import Image
from pdf_extract import extract_pdf, candidates_for


def text_pdf(path):
    stream = b'BT /F1 16 Tf 40 150 Td (Board thickness: 1.60 mm) Tj ET'
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
               b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream']
    data=b'%PDF-1.4\n'; offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(data)); data+=f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    start=len(data)
    data+=b'xref\n0 6\n0000000000 65535 f \n'
    data+=b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets[1:])
    data+=f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF'.encode()
    path.write_bytes(data)


class PDFTests(unittest.TestCase):
    def test_native_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/'synthetic.pdf'; text_pdf(source)
            result=extract_pdf(source,root/'out')
            self.assertEqual(result['pages'][0]['method'],'native')
            self.assertEqual(result['parameter_candidates'][0]['raw_value'],'1.60')
            self.assertEqual(result['parameter_candidates'][0]['source']['page'],1)
            self.assertIsNone(result['parameter_candidates'][0]['confidence'])
            with self.assertRaises(FileExistsError): extract_pdf(source,root/'out')

    def test_scan_routing_and_coordinate_scaling(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/'synthetic.pdf'
            Image.new('RGB',(400,200),'white').save(source,'PDF',resolution=72)
            calls=[]
            def fake(image):
                calls.append(image.size)
                return [{'id':0,'text':'Layer count: 4','confidence':0.9,'bbox':[20,20,200,40]}]
            result=extract_pdf(source,root/'out',dpi=144,ocr=fake)
            self.assertEqual(calls,[(800,400)])
            self.assertEqual(result['pages'][0]['segments'][0]['bbox'],[10,10,100,20])
            self.assertEqual(result['parameter_candidates'][0]['raw_value'],'4')

    def test_ambiguous_values_and_unicode(self):
        segments=[{'id':0,'text':'板厚: 1.O mm','confidence':.9,'bbox':[0,0,1,1]},
                  {'id':1,'text':'铜厚: 35 µm','confidence':.9,'bbox':[0,0,1,1]}]
        result=candidates_for(segments,'synthetic',1)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['field'],'copper_thickness')
        self.assertIsNone(result[0]['scope'])


if __name__=='__main__': unittest.main()
