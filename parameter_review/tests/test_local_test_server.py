import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from local_test_server import App, safe_relative, handler_for

OPTIONS={'mode':'native','dpi':300,'device':'cpu','model_root':'','retest':False}
class UITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.app=App(self.root/'data')
        self.key=self.app.create(OPTIONS)
    def tearDown(self):
        self.app.queue.shutdown(wait=True)
        self.temp.cleanup()
    def test_paths(self):
        for name in ['../x','C:/x','/x','a/../../x','a/NUL.txt','a/file:stream','a/x.']:
            with self.subTest(name=name), self.assertRaises(ValueError): safe_relative(name)
        self.assertEqual(safe_relative('folder/中文.gbr'),Path('folder/中文.gbr'))
    def test_upload_folder_and_duplicate(self):
        self.app.upload(self.key,'folder/a.gbr',io.BytesIO(b'abc'),3)
        self.assertEqual((Path(self.app.jobs[self.key]['base'])/'input/folder/a.gbr').read_bytes(),b'abc')
        with self.assertRaises(ValueError): self.app.upload(self.key,'FOLDER/A.gbr',io.BytesIO(b'x'),1)
    def test_upload_limits(self):
        with self.assertRaises(ValueError): self.app.upload(self.key,'a',io.BytesIO(),65*1024*1024)
    def test_truncated_upload(self):
        with self.assertRaises(ValueError): self.app.upload(self.key,'a',io.BytesIO(b'x'),3)
        self.assertEqual(self.app.jobs[self.key]['files'],[])
    def test_multiple_zip_dispatch(self):
        for number in range(2):
            buff=io.BytesIO()
            with zipfile.ZipFile(buff,'w') as z:
                z.writestr('folder/top.gbr','%FSLAX24Y24*%\n%MOMM*%')
                z.writestr('folder/nested.7z','unsupported')
            raw=buff.getvalue()
            self.app.upload(self.key,f'order{number}.zip',io.BytesIO(raw),len(raw))
        called=[]
        def command(job,args,timeout=1900):
            called.append(args)
            dest=Path(args[args.index('--output')+1]);dest.mkdir(parents=True)
            (dest/'gerber_extraction.json').write_text('{}')
            return 0
        with patch.object(self.app,'command',side_effect=command): self.app.run(self.key)
        j=self.app.jobs[self.key]
        self.assertEqual(len(called),2)
        self.assertEqual(j['completed'],4)
        self.assertEqual(j['status'],'完成（有失败或未处理项）')
    def test_zip_escape(self):
        buff=io.BytesIO()
        with zipfile.ZipFile(buff,'w') as z: z.writestr('../escape','x')
        raw=buff.getvalue();self.app.upload(self.key,'bad.zip',io.BytesIO(raw),len(raw))
        self.app.run(self.key)
        self.assertIn('压缩包失败',self.app.jobs[self.key]['results'][0]['status'])
        self.assertFalse((self.root/'escape').exists())
    def test_invalid_options(self):
        with self.assertRaises(ValueError): self.app.create({**OPTIONS,'dpi':5000})
    def test_doc_pipeline_and_failure(self):
        self.app.upload(self.key,'example.pdf',io.BytesIO(b'synthetic'),9)
        with patch.object(self.app,'command',return_value=1) as command: self.app.run(self.key)
        self.assertIn('pdf_batch.py',str(command.call_args.args[1][0]))
        self.assertIn('失败',self.app.jobs[self.key]['results'][0]['status'])

if __name__=='__main__': unittest.main()
