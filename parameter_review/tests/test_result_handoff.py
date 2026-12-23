from result_json import loads_result
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import result_handoff as rh


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.source=self.root/'source.pdf';self.source.write_bytes(b'synthetic source')
        self.sha=rh.digest(self.source)
        self.program=self.root/'program';self.program.mkdir()
        (self.program/'gerber_extract.py').write_text('# synthetic parser')
    def tearDown(self):self.tmp.cleanup()
    def doc(self,n,value='old',config='cfg',overwrite=False):
        base=self.root/'jobs'/n;base.mkdir(parents=True)
        bundle=self.root/'ocr_results'/('batch_'+n)
        target=bundle/'source/extraction.json';target.parent.mkdir(parents=True)
        rh.write_json(target,{'document_id':self.sha,'pages':[{'text':value}],'schema_version':'test'})
        rh.write_json(bundle/'configuration.json',{'fingerprint':config})
        preview=bundle/'review_preview/index.html';preview.parent.mkdir();preview.write_text(value)
        (bundle/'summary.csv').write_text('result,status\n'+str(target.relative_to(self.root/'ocr_results'))+',Success\n')
        state=self.root/'ocr_results/pdf_batch_state.json'
        rh.write_json(state,{'success':{'k':{'result':str(target.relative_to(state.parent)),'result_sha256':rh.digest(target)}}})
        rows=[{'label':'source.pdf','status':'完成','path':str(target)},
              {'label':'preview','status':'完成','path':str(preview)}]
        job={'id':n,'base':str(base),'options':{'overwrite':overwrite},'status':'完成','results':rows}
        return job,rows,target,bundle
    def register(self,job,rows):rh.record_file(self.root,job,rows,self.source,'folder/source.pdf',self.program)
    def test_replace_result_preview_and_cache(self):
        old,rows,target,bundle=self.doc('a');self.register(old,rows)
        new,rows,newtarget,newbundle=self.doc('b','new',overwrite=True);self.register(new,rows)
        self.assertEqual(json.loads(target.read_text())['pages'][0]['text'],'new')
        self.assertEqual((bundle/'review_preview/index.html').read_text(),'new')
        self.assertFalse(newbundle.exists())
        self.assertEqual(Path(rows[0]['path']),target)
        state=json.loads((self.root/'ocr_results/pdf_batch_state.json').read_text())
        self.assertEqual(state['success']['k']['result'],str(target.relative_to(self.root/'ocr_results')))
    def test_changed_config_keeps_both(self):
        a,r,p,b=self.doc('a');self.register(a,r)
        c,r,p2,b2=self.doc('b','new','different',True);self.register(c,r)
        self.assertTrue(b.exists());self.assertTrue(b2.exists())
    def test_failed_retest_keeps_old(self):
        a,r,p,b=self.doc('a');self.register(a,r)
        c,r,p2,b2=self.doc('b','new',overwrite=True);r[0]['status']='失败';self.register(c,r)
        self.assertEqual(json.loads(p.read_text())['pages'][0]['text'],'old')
    def test_manual_edit_not_overwritten(self):
        a,r,p,b=self.doc('a');self.register(a,r);p.write_text('manual')
        c,r,p2,b2=self.doc('b','new',overwrite=True)
        with self.assertRaises(ValueError):self.register(c,r)
        self.assertEqual(p.read_text(),'manual');self.assertTrue(p2.exists())
    def test_rollback_on_index_write_failure(self):
        a,r,p,b=self.doc('a');self.register(a,r)
        c,r,p2,b2=self.doc('b','new',overwrite=True)
        real=rh.write_json
        def fail(path,value):
            if Path(path).name=='result_index.json':raise OSError('synthetic disk error')
            return real(path,value)
        with patch.object(rh,'write_json',side_effect=fail), self.assertRaises(OSError):self.register(c,r)
        self.assertEqual(json.loads(p.read_text())['pages'][0]['text'],'old')
        self.assertTrue(b2.exists())
    def test_compact_export_preserves_local_and_provenance(self):
        job, rows, path, _ = self.doc('compact')
        block = dict(id=0, text='1.6 mm', bbox=[1,2,3,4], confidence=0.8,
                     crop_refinement=dict(original_text='16 mm', candidates=[{}], human_verified=False))
        page = dict(page=1, correction={'enabled':True}, segments=[block],
                    warnings=['manual_verification_required','checkboxes_not_interpreted'])
        from result_json import dumps_result
        path.write_text(dumps_result(dict(document_id=self.sha, pages=[page],
                        parameter_candidates=[{}], limitations=['test'])), encoding='utf8')
        before = path.read_bytes()
        self.register(job, rows)
        with zipfile.ZipFile(rh.export_handoff(self.root, job)) as archive:
            entry = loads_result(archive.read('manifest.json'))['entries'][0]
            raw = archive.read(entry['result'])
            self.assertEqual(rh.hashlib.sha256(raw).hexdigest(), entry['result_sha256'])
            data = loads_result(raw)
            self.assertEqual(data['source_filename'], 'source.pdf')
            self.assertNotIn('parameter_candidates', data)
            self.assertNotIn('correction', data['pages'][0])
            item = data['pages'][0]['segments'][0]
            self.assertNotIn('crop_refinement', item)
            self.assertEqual(item['text'], '1.6 mm')
            self.assertEqual(item['original_text'], '16 mm')
            self.assertTrue(item['warnings'])
            self.assertEqual(item['bbox'], block['bbox'])
        self.assertEqual(before, path.read_bytes())

    def test_compact_locations_and_mixed_pdf(self):
        for ext, loc in [('EML',dict(locator='mime:1/line:2')), ('xls',dict(cell='B5')),
                         ('xlsx',dict(cell='C3')), ('dat',dict(line_number=4))]:
            block=dict(id=0,text='1.6',confidence=None,bbox=[1,2,3,4],**loc)
            data=dict(pages=[dict(method='native',segments=[block])])
            out=rh.compact_document(data,'sample.'+ext)['pages'][0]['segments'][0]
            self.assertEqual(out,dict(id=0,text='1.6',**loc))
            self.assertIn('confidence',block)
            self.assertIn('bbox',block)
        native=dict(text='A',confidence=None,bbox=[0,1,2,3])
        ocr=dict(text='B',confidence=0.92,bbox=[1,2,3,4])
        data=dict(pages=[dict(method='native',segments=[native]),dict(method='ocr',segments=[ocr])])
        pages=rh.compact_document(data,'mixed.PDF')['pages']
        self.assertEqual(pages[0]['segments'][0],dict(text='A',bbox=native['bbox']))
        self.assertEqual(pages[1]['segments'][0],ocr)
        self.assertIn('confidence',native)
        self.assertEqual(rh.compact_document(dict(pages=data['pages'][1:]),'a.jpg')['pages'][0]['segments'][0],ocr)

    def test_export_names_and_exclusion(self):
        a,r,p,b=self.doc('a');self.register(a,r)
        (Path(a['base'])/'input').mkdir();(Path(a['base'])/'input/private.pdf').write_text('secret')
        (Path(a['base'])/'run.log').write_text('secret')
        r.append(dict(r[0]));r.append({'label':'bad.7z','status':'未处理','path':None})
        with zipfile.ZipFile(rh.export_handoff(self.root,a)) as z:
            names=z.namelist()
            self.assertIn('documents/source.pdf.json',names)
            self.assertEqual(len([n for n in names if n.startswith('documents/')]),2)
            self.assertFalse(any(n.endswith(('.html','.pdf','.log')) for n in names))
            manifest=loads_result(z.read('manifest.json'))
            self.assertEqual(manifest['entries'][-1]['export_status'],'not_exported')
    def test_old_job_after_replacement_is_not_exported(self):
        a,r,p,b=self.doc('a');self.register(a,r)
        c,r,p2,b2=self.doc('b','new',overwrite=True);self.register(c,r)
        with zipfile.ZipFile(rh.export_handoff(self.root,a)) as z:
            manifest=loads_result(z.read('manifest.json'))
            self.assertEqual(manifest['entries'][0]['export_status'],'not_exported')
    def cam(self):
        base=self.root/'jobs/c';folder=base/'results/0_top';(folder/'geometry').mkdir(parents=True)
        p=folder/'gerber_extraction.json'
        rh.write_json(folder/'geometry/0000.json',{'objects':[{'x':1}]})
        rh.write_json(p,{'schema_version':'gerber-extraction-0.1','status':'needs_review','parser_version':'test',
            'files':[{'status':'needs_review','document_id':self.sha,'geometry_file':'geometry/0000.json'}]})
        row={'label':'top.gtl','status':'完成','path':str(p)}
        job={'id':'c','base':str(base),'status':'完成','options':{},'results':[row]}
        rh.record_file(self.root,job,[row],self.source,'top.gtl',self.program)
        row['source_filename']='top.gtl'
        return job,p
    def test_geometry_export_relative_links(self):
        a,p=self.cam()
        with zipfile.ZipFile(rh.export_handoff(self.root,a)) as z:
            self.assertIn('gerber/top.gtl/top.gtl.json',z.namelist())
            self.assertIn('gerber/top.gtl/geometry/0000.json',z.namelist())
    def test_missing_geometry_rejects_export(self):
        a,p=self.cam();(p.parent/'geometry/0000.json').unlink()
        with self.assertRaises(ValueError):rh.export_handoff(self.root,a)
        self.assertFalse((Path(a['base'])/'handoff.zip').exists())
    def test_pending_export_rejected(self):
        a,r,p,b=self.doc('a');a['status']='处理中'
        with self.assertRaises(ValueError):rh.export_handoff(self.root,a)

if __name__=='__main__':unittest.main()
