import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from dat_extract import decode_text,extract_dat
from local_test_server import App

class DATTests(unittest.TestCase):
 def test_encodings(self):
  for encoding in ['utf-8','utf-8-sig','utf-16','utf-32','gb18030']:
   text='板厚\t1.60 mm\n层数 4'
   self.assertEqual(decode_text(text.encode(encoding))[0],text)
 def test_binary_not_text(self):
  for raw in [b'\x78\x9f\x3e\x22abc',b'PK\x03\x04file',b'%PDF-1.4',b'abc\x00xyz',b'']:
   with self.subTest(raw=raw), self.assertRaises(ValueError):decode_text(raw)
 def test_line_numbers_and_chinese_json(self):
  with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
   root=Path(tmp);p=root/'a.dat';p.write_bytes('  参数\t1.60\n\nnext'.encode())
   r=extract_dat(p,root/'out');self.assertEqual(r['pages'][0]['segments'][1]['line_number'],3)
   raw=json.loads((root/'out/extraction.json').read_text(encoding='utf-8'))
   self.assertEqual(raw['页面'][0]['文本块'][0]['文字'],'  参数\t1.60')
   self.assertIn('文本编码',raw)
 def test_cam_not_misread_as_text(self):
  with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
   root=Path(tmp);p=root/'a.dat';p.write_text('%FSLAX24Y24*%\n%MOMM*%\nM02*')
   with self.assertRaises(ValueError):extract_dat(p,root/'out')
 def test_web_batch_cache_overwrite_export(self):
  with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
   app=App(Path(tmp)/'data')
   try:
    opts={'mode':'auto','dpi':300,'device':'gpu:0','model_root':'not-installed'}
    statuses=[]
    for setting in [opts,opts,{**opts,'overwrite':True}]:
     key=app.create(setting);data='板厚: 1.6 mm'.encode()
     app.upload(key,'订单.dat',io.BytesIO(data),len(data));app.run(key)
     self.assertEqual(app.jobs[key]['status'],'完成',app.jobs[key]);statuses.append(app.jobs[key]['results'][0]['status'])
    self.assertEqual(statuses,['完成','复用已有结果','完成（已覆盖上次结果）'])
    with zipfile.ZipFile(app.export(key)) as z:
     self.assertIn('documents/订单.dat.json',z.namelist())
     self.assertEqual(json.loads(z.read('documents/订单.dat.json'))['结构版本'],'dat-text-extraction-0.1')
   finally:app.queue.shutdown(wait=True)
 def test_zip_text_and_gerber_dat_routing(self):
  with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
   app=App(Path(tmp)/'data')
   try:
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
     z.writestr('text.dat','Board thickness: 1.6 mm')
     z.writestr('cam.dat','%FSLAX24Y24*%\n%MOMM*%\n%ADD10C,0.2*%\nD10*\nX000000Y000000D03*\nM02*')
    key=app.create({'mode':'native','dpi':300,'device':'cpu','model_root':''})
    raw=buf.getvalue();app.upload(key,'synthetic.zip',io.BytesIO(raw),len(raw));app.run(key)
    self.assertEqual(app.jobs[key]['status'],'完成',app.jobs[key])
    with zipfile.ZipFile(app.export(key)) as z:
     self.assertIn('documents/text.dat.json',z.namelist())
     self.assertIn('gerber/cam.dat/cam.dat.json',z.namelist())
   finally:app.queue.shutdown(wait=True)

if __name__=='__main__':unittest.main()
