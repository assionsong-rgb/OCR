import io,tempfile,unittest,zipfile
from pathlib import Path
import local_test_server as server
from test_pdf_extract import text_pdf
class PreviewTests(unittest.TestCase):
 def test_batch_memory_preview_and_explicit_save(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); source=root/'synthetic.pdf';text_pdf(source)
   app=server.App(root/'data')
   try:
    key=app.create(dict(mode='native',dpi=300,device='cpu',model_root=''))
    raw=source.read_bytes();app.upload(key,'synthetic.pdf',io.BytesIO(raw),len(raw));app.run(key)
    job=app.jobs[key];self.assertEqual(job['status'],'完成');self.assertEqual(len(job['results']),1)
    self.assertTrue(job['results'][0]['can_preview'])
    before={p for p in app.data.rglob('*')}
    result=app.preview(key,0)
    self.assertEqual(result['pages'],[1]);self.assertEqual(before,{p for p in app.data.rglob('*')})
    body=app.previews[result['url'].split('/')[-1]][1]
    self.assertIn(b'data:image/jpeg;base64,',body)
    self.assertIn(b'Board thickness',body)
    with self.assertRaises(ValueError):app.preview(key,0,99)
    saved=app.preview(key,0,save=True)
    with zipfile.ZipFile(saved['path']) as archive:self.assertEqual(archive.namelist(),['page_0001.html'])
    self.assertEqual(saved,app.preview(key,0,save=True))
   finally:app.queue.shutdown(wait=True)
if __name__=='__main__':unittest.main()
