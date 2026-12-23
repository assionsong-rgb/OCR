import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from pdf_batch import run_batch, digest


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root/'input'; self.inputs.mkdir()
        self.script = self.root/'extract.py'; self.script.write_text('# synthetic extractor')
        self.calls = 0
        self.fail = False

    def runner(self, command, **kwargs):
        self.calls += 1
        source = Path(command[command.index('--input')+1])
        output = Path(command[command.index('--output')+1]); output.mkdir()
        if self.fail:
            return SimpleNamespace(returncode=1)
        (output/'extraction.json').write_text(json.dumps({'document_id':digest(source), 'pages':[]}))
        return SimpleNamespace(returncode=0)

    def batch(self, **kwargs):
        return run_batch(self.inputs,self.root/'output',self.script,mode='native',runner=self.runner,**kwargs)

    def test_rename_change_config_force_and_damaged_result(self):
        pdf = self.inputs/'original.pdf'; pdf.write_bytes(b'SYNTHETIC A')
        self.assertEqual(self.batch()[1][0]['status'],'Success')
        renamed = pdf.with_name('renamed.PDF'); pdf.rename(renamed)
        self.assertEqual(self.batch()[1][0]['status'],'Skipped')
        self.assertEqual(self.calls,1)
        renamed.write_bytes(b'SYNTHETIC B')
        self.assertEqual(self.batch()[1][0]['status'],'Success')
        self.assertEqual(self.batch(dpi=250)[1][0]['status'],'Success')
        _, rows = self.batch(retest_all=True)
        self.assertEqual(rows[0]['status'],'Success')
        result = self.root/'output'/rows[0]['result']; result.write_text('damaged')
        self.assertEqual(self.batch()[1][0]['status'],'Success')

    def test_duplicate_content_failure_retry_and_lock(self):
        (self.inputs/'one.pdf').write_bytes(b'SYNTHETIC')
        (self.inputs/'two.pdf').write_bytes(b'SYNTHETIC')
        self.fail=True
        self.assertEqual([r['status'] for r in self.batch()[1]],['Failed','Failed'])
        self.fail=False
        self.assertEqual([r['status'] for r in self.batch()[1]],['Success','Skipped'])
        lock=self.root/'output'/'.pdf_batch.lock'; lock.write_text('synthetic lock')
        with self.assertRaises(FileExistsError): self.batch()
        self.assertTrue(lock.exists())

    def test_same_stem_different_extensions_do_not_overwrite(self):
        self.script.with_name('image_extract.py').write_text('# synthetic image adapter')
        models = self.root / 'models'
        for name in ['PP-OCRv6_medium_det_infer', 'PP-OCRv6_medium_rec_infer']:
            (models / name).mkdir(parents=True)
            for filename in ['inference.yml', 'inference.json', 'inference.pdiparams']:
                (models / name / filename).write_bytes(b'SYNTHETIC MODEL')
        (self.inputs / 'same.pdf').write_bytes(b'SYNTHETIC PDF')
        (self.inputs / 'same.jpg').write_bytes(b'SYNTHETIC IMAGE')
        _, rows = run_batch(self.inputs, self.root / 'output', self.script,
                            model_root=models, runner=self.runner)
        names = {Path(row['result']).parent.name for row in rows}
        self.assertEqual(len(names), 2)
        self.assertIn('same', names)
        self.assertTrue(all(row['status'] == 'Success' for row in rows))

    def test_mixed_files_preserve_pdf_cache_and_retry_bad_image(self):
        (self.inputs/'a.pdf').write_bytes(b'SYNTHETIC PDF')
        self.assertEqual(self.batch()[1][0]['status'],'Success')
        self.script.with_name('image_extract.py').write_text('# synthetic image adapter')
        models=self.root/'models'
        for name in ['PP-OCRv6_medium_det_infer','PP-OCRv6_medium_rec_infer']:
            (models/name).mkdir(parents=True)
            for filename in ['inference.yml','inference.json','inference.pdiparams']:
                (models/name/filename).write_bytes(b'SYNTHETIC PUBLIC MODEL')
        for name in ['b.JPG','c.jpeg','d.png']:
            (self.inputs/name).write_bytes(b'SYNTHETIC IMAGE')
        (self.inputs/'ignored.txt').write_text('not supported')
        batch=lambda **kw: run_batch(self.inputs,self.root/'output',self.script,model_root=models,
                                    mode='native',runner=self.runner,**kw)
        _, rows=batch()
        self.assertEqual([r['status'] for r in rows],['Skipped','Success','Skipped','Skipped'])
        self.assertEqual(rows[1]['id'], 'b')
        self.assertTrue(all(r['status']=='Skipped' for r in batch()[1]))
        self.assertTrue(all(r['status']=='Success' for r in batch(retest_all=True)[1]))


if __name__=='__main__': unittest.main()
