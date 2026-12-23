import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from result_json import dumps_result, loads_result, to_chinese, to_internal, KEYS
from pdf_extract import extract_pdf
from image_extract import extract_image
from xls_extract import extract_xls
from gerber_extract import extract as extract_gerber
from gerber_extract import parse_file
from review_preview import batch_preview
from test_pdf_extract import text_pdf
from test_gerber_extract import GERBER
from PIL import Image


class ChineseResultTests(unittest.TestCase):
    def test_roundtrip_and_source_content_not_translated(self):
        data={'schema_version':'test','status':'needs_review','pages':[{'page':1,'method':'ocr',
            'segments':[{'id':0,'text':'status needs_review / 1.60 mm 中文','raw_value':'failed',
                         'bbox':[1.25,2,3,4],'confidence':.9}]}],
            'file_attributes':{'.FileFunction':['Copper','L1','Top'],'status':'needs_review'},
            'parser_warnings':['raw warning needs_review'], 'source_file':'status.gtl',
            'objects':[{'object_id':0,'data':{'type':'Line','unit':'mm','x1':1,'attrs':{'text':'foo'}}}],
            'object_counts':{'Line':1}}
        encoded=to_chinese(data)
        self.assertEqual(encoded['处理状态'],'待复核')
        self.assertEqual(encoded['页面'][0]['文本块'][0]['文字'],data['pages'][0]['segments'][0]['text'])
        self.assertEqual(encoded['文件原始属性'],data['file_attributes'])
        self.assertEqual(encoded['各类图形操作数量'],{'线段':1})
        self.assertEqual(loads_result(dumps_result(data)),data)
        self.assertEqual(to_chinese(encoded),encoded)
    def test_legacy_and_unknown_version(self):
        self.assertEqual(loads_result('{"pages":[]}'),{'pages':[]})
        with self.assertRaises(ValueError):to_internal({'字段语言':'中文','字段规范版本':'999'})
        with self.assertRaises(ValueError):to_chinese({'pages':[], '页面':[]})
    def test_pdf_chinese_and_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'input').mkdir();source=root/'input/demo.pdf';text_pdf(source)
            extract_pdf(source,root/'out/result',mode='native')
            raw=json.loads((root/'out/result/extraction.json').read_text(encoding='utf-8'))
            self.assertIn('页面',raw);self.assertNotIn('pages',raw)
            self.assertEqual(raw['候选参数'][0]['参数名称'],'板厚')
            self.assertEqual(raw['候选参数'][0]['原始值'],'1.60')
            result=batch_preview(root/'input',root/'out')
            self.assertEqual(result['created'],1)
    def test_image_chinese_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'synthetic.png';Image.new('RGB',(20,20),'white').save(source)
            extract_image(source,root/'out',auto_correct=False,ocr=lambda image:[{'id':0,'text':'PCB/01','confidence':.7,'bbox':[0,0,10,10]}])
            data=json.loads((root/'out/extraction.json').read_text(encoding='utf-8'))
            self.assertEqual(data['页面'][0]['文本块'][0]['文字'],'PCB/01')
            self.assertEqual(data['页面'][0]['提取方式'],'光学文字识别')
    def test_xls_chinese_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'out'
            extract_xls(Path(__file__).with_name('synthetic_fixture.xls'),target)
            data=json.loads((target/'extraction.json').read_text(encoding='utf-8'))
            self.assertIn('工作表名称',data['页面'][0])
            self.assertIn('单元格',data['页面'][0]['文本块'][0])
    def test_gerber_all_generated_keys_translated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'top.gtl';source.write_text(GERBER)
            extract_gerber(source,root/'out')
            raw=json.loads((root/'out/gerber_extraction.json').read_text(encoding='utf-8'))
            self.assertEqual(raw['处理状态'],'待复核')
            detail=json.loads((root/'out'/raw['文件列表'][0]['几何文件']).read_text(encoding='utf-8'))
            self.assertEqual(detail['图形对象数量'],2)
            self.assertEqual(detail['图形对象'][0]['数据']['类型'],'线段')
            def walk(value):
                if isinstance(value,dict):
                    for k,v in value.items():
                        if k in {'文件原始属性','对象原始属性'}:continue
                        self.assertTrue(any('\u4e00'<=c<='\u9fff' for c in k),k)
                        walk(v)
                elif isinstance(value,list):
                    for v in value:walk(v)
            walk(raw);walk(detail)

    def test_aperture_variants_roundtrip(self):
        for aperture in ['%ADD10R,2X1*%', '%ADD10O,2X1*%', '%ADD10P,2X6X30*%',
                         '%AMTEST*1,1,2,0,0*%\n%ADD10TEST*%']:
            text='%FSLAX24Y24*%\n%MOMM*%\n'+aperture+'\nD10*\nX000000Y000000D03*\nM02*'
            data=parse_file('synthetic.gbr',text.encode(),'gerber')
            # JSON round-trip converts tuples to arrays, but does not change their values.
            expected=json.loads(json.dumps(data))
            self.assertEqual(loads_result(dumps_result(data)),expected)

if __name__=='__main__':unittest.main()
