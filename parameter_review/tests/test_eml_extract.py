import json
from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
import io
import zipfile
from eml_extract import extract_eml
from result_json import loads_result

class EMLTests(unittest.TestCase):
 def run_mail(self,raw):
  temp=tempfile.TemporaryDirectory(dir=Path.cwd());self.addCleanup(temp.cleanup)
  root=Path(temp.name);source=root/'合成.eml';source.write_bytes(raw)
  result=extract_eml(source,root/'out')
  raw_result=json.loads((root/'out/extraction.json').read_text(encoding='utf-8'))
  self.assertIn('邮件信息',raw_result)
  return result,root
 def test_plain_and_headers(self):
  m=EmailMessage();m['Subject']='板厚确认';m['From']='test@example.invalid';m.set_content('板厚 1.6 mm\nEnglish text')
  r,_=self.run_mail(m.as_bytes());self.assertEqual(r['mail_headers']['subject'],['板厚确认'])
  self.assertEqual(r['pages'][0]['segments'][0]['text'],'板厚 1.6 mm')
 def test_html_no_active_content(self):
  m=EmailMessage();m['Subject']='HTML';m.set_content('<style>hidden</style><script>bad()</script><p>板厚</p><table><tr><td>1.6</td><td>mm</td></tr></table><img src="https://example.invalid/tracker">',subtype='html')
  r,_=self.run_mail(m.as_bytes());text='\n'.join(s['text'] for s in r['pages'][0]['segments'])
  self.assertIn('1.6\tmm',text);self.assertNotIn('bad()',text);self.assertNotIn('hidden',text)
 def test_alternative_and_attachment(self):
  m=EmailMessage();m['Subject']='test';m.set_content('main');m.add_alternative('<p>main</p>',subtype='html')
  m.add_attachment(b'secret',maintype='application',subtype='pdf',filename='../private.pdf')
  r,root=self.run_mail(m.as_bytes());self.assertEqual(len(r['pages']),1)
  self.assertEqual(r['attachments'][0]['attachment_name'],'../private.pdf')
  self.assertFalse((root/'private.pdf').exists());self.assertNotIn('secret',json.dumps(r))
 def test_chinese_encoding(self):
  raw=b'Subject: test\r\nContent-Type: text/plain; charset=gb2312\r\n\r\n'+'中文参数'.encode('gb2312')
  r,_=self.run_mail(raw);self.assertEqual(r['pages'][0]['segments'][0]['text'],'中文参数')
 def test_forwarded_attachment_not_merged(self):
  inner=EmailMessage();inner['Subject']='inner';inner.set_content('attachment body')
  m=EmailMessage();m['Subject']='outer';m.set_content('outer body');m.add_attachment(inner)
  r,_=self.run_mail(m.as_bytes());self.assertEqual(len(r['pages']),1);self.assertEqual(len(r['attachments']),1)
 def test_invalid(self):
  with self.assertRaises(ValueError):self.run_mail(b'not mail')
 def test_batch_reuse_overwrite_and_export(self):
  from local_test_server import App
  m=EmailMessage();m['Subject']='合成邮件';m.set_content('Board thickness: 1.6 mm')
  raw=m.as_bytes()
  with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
   app=App(Path(temp)/'data')
   try:
    options={'mode':'auto','dpi':300,'device':'gpu:0','model_root':'does-not-exist'}
    keys=[]
    for settings in [options,options,{**options,'overwrite':True}]:
     key=app.create(settings);keys.append(key)
     app.upload(key,'合成.eml',io.BytesIO(raw),len(raw));app.run(key)
     self.assertEqual(app.jobs[key]['status'],'完成',app.jobs[key])
    self.assertEqual(app.jobs[keys[1]]['results'][0]['status'],'复用已有结果')
    self.assertEqual(app.jobs[keys[2]]['results'][0]['status'],'完成（已覆盖上次结果）')
    with zipfile.ZipFile(app.export(keys[2])) as z:
     self.assertIn('documents/合成.eml.json',z.namelist())
     result=json.loads(z.read('documents/合成.eml.json'))
     self.assertEqual(result['邮件信息']['主题'],['合成邮件'])
     self.assertEqual(result['结构版本'],'eml-extraction-0.1')
   finally:app.queue.shutdown(wait=True)

if __name__=='__main__':unittest.main()
