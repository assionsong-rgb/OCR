import csv
import json
from pathlib import Path
import tempfile
import unittest
import os
from PIL import Image
from pdf_extract import extract_pdf
from test_pdf_extract import text_pdf
from review_preview import batch_preview, digest, create_preview


class PreviewTests(unittest.TestCase):
    def test_latest_result_replaces_same_document_and_removes_stale_pages(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root = Path(temp)
            inputs = root/'input'; inputs.mkdir()
            out = root/'output'; out.mkdir()
            source = inputs/'synthetic.png'
            Image.new('RGB',(100,80),'white').save(source)
            document_id = digest(source)
            page = {'page':1,'width':100,'height':80,'method':'ocr','segments':[]}
            old = out/'old'; old.mkdir()
            (old/'extraction.json').write_text(json.dumps({'document_id':document_id,
                'pages':[page, dict(page,page=2)]}))
            self.assertEqual(batch_preview(inputs,out)['created'],1)
            destination = out/'review_preview'/document_id
            self.assertTrue((destination/'page_0002.html').exists())
            new = out/'new'; new.mkdir()
            new_result = new/'extraction.json'
            new_result.write_text(json.dumps({'document_id':document_id,'pages':[page]}))
            os.utime(new_result, ns=(2_000_000_000_000_000_000,2_000_000_000_000_000_000))
            self.assertEqual(batch_preview(inputs,out)['updated'],1)
            self.assertFalse((destination/'page_0002.html').exists())
            index = (out/'review_preview'/'index.html').read_text(encoding='utf-8')
            self.assertIn('new',index)
            self.assertNotIn('old',index)

    def test_batch_existing_results_renamed_source_and_no_changes(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp);inputs=root/'input';inputs.mkdir();out=root/'output';out.mkdir()
            source=inputs/'synthetic.pdf';text_pdf(source)
            batch=out/'batch_synthetic';batch.mkdir()
            result=extract_pdf(source,batch/'pdf_0001')
            result_path=batch/'pdf_0001'/'extraction.json'
            result_hash=digest(result_path)
            state=out/'pdf_batch_state.json';state.write_text('{"synthetic":true}')
            with (batch/'summary.csv').open('w',newline='',encoding='utf-8-sig') as f:
                writer=csv.DictWriter(f,fieldnames=['status','sha256','result']);writer.writeheader()
                writer.writerow({'status':'Success','sha256':result['document_id'],'result':str(result_path.relative_to(out))})
            source.rename(inputs/'renamed.pdf')
            counts=batch_preview(inputs,out)
            self.assertEqual(counts['created'],1)
            preview_page = out/'review_preview'/result['document_id']/'page_0001.html'
            preview_page.write_text('OLD PREVIEW')
            self.assertEqual(batch_preview(inputs,out)['updated'],1)
            self.assertNotEqual(preview_page.read_text(encoding='utf-8'), 'OLD PREVIEW')
            self.assertEqual(digest(result_path),result_hash)
            self.assertEqual(state.read_text(),'{"synthetic":true}')
            self.assertTrue((out/'review_preview'/'index.html').exists())

    def test_image_markup_is_data_not_executable(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp);source=root/'synthetic.png'
            Image.new('RGB',(100,80),'white').save(source)
            payload={'document_id':digest(source),'pages':[{'page':1,'width':100,'height':80,'method':'ocr',
                'segments':[{'id':0,'text':'</script><script>BAD()</script>','bbox':[1,1,50,20],'confidence':.5}]}]}
            result=root/'result.json';result.write_text(json.dumps(payload))
            create_preview(source,result,root/'preview')
            page=(root/'preview'/'page_0001.html').read_text(encoding='utf-8')
            self.assertNotIn('<script>BAD()',page)
            self.assertIn('connect-src \'none\'',page)
            self.assertIn('data:image/jpeg;base64,',page)
            self.assertNotIn('https://',page)


if __name__=='__main__':unittest.main()
