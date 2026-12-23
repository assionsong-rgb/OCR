import csv
import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image, ImageDraw
from symbol_classifier import (FIELDS, save_rows, read_rows, annotation_page, import_labels,
                               export_dataset, assign_splits, train, evaluate, predict_dataset,
                               labeled_rows)
from review_preview import create_preview, digest


class ClassifierTests(unittest.TestCase):
    def test_export_annotation_import_and_no_duplicate_export(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp)
            image=Image.new('RGB',(120,100),'white')
            ImageDraw.Draw(image).line((60,20,45,70),fill='black',width=3)
            source=root/'synthetic.png';image.save(source)
            identifier=digest(source)
            payload={'document_id':identifier,'pages':[{'page':1,'method':'ocr','width':120,'height':100,
                'segments':[{'id':0,'text':'1','confidence':.99,'bbox':[42,18,63,73]}]}]}
            result=root/'extraction.json';result.write_text(json.dumps(payload))
            preview=root/'preview'
            create_preview(source,result,preview/identifier,collect_all_symbols=True)
            dataset=root/'dataset'
            self.assertEqual(export_dataset(preview,dataset),1)
            self.assertEqual(annotation_page(dataset),1)
            rows=read_rows(dataset/'labels.csv')
            progress=root/'progress.json'
            progress.write_text(json.dumps({'rows':[{'sample_id':rows[0]['sample_id'],'label':'slash'}]}))
            self.assertEqual(import_labels(dataset,progress),1)
            self.assertEqual(export_dataset(preview,dataset),1)
            self.assertEqual(read_rows(dataset/'labels.csv')[0]['label'],'slash')
            self.assertIn('connect-src \'none\'',(dataset/'annotate.html').read_text(encoding='utf-8'))

    def test_group_split_real_training_test_and_prediction(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp);dataset=root/'dataset';dataset.mkdir();(dataset/'images').mkdir()
            rows=[]
            for group in range(10):
                for label in ('slash','digit_1'):
                    for variant in range(4):
                        identifier=f'g{group}_{label}_{variant}'
                        image=Image.new('L',(64,64),255)
                        draw=ImageDraw.Draw(image)
                        x=20+variant+group%3
                        endpoints=(x+20,10,x,54) if label=='slash' else (x+10,10,x+10,54)
                        draw.line(endpoints,fill=0,width=2+variant%2)
                        image.putpixel((group,0),200)
                        image.save(dataset/'images'/(identifier+'.png'))
                        row={name:'' for name in FIELDS}
                        row.update(sample_id=identifier,document_id=str(group),page='1',segment_id=str(variant),
                                   ocr_text='1',image='images/'+identifier+'.png',context_image='images/'+identifier+'.png',
                                   label=label,group=str(group))
                        rows.append(row)
            save_rows(dataset/'labels.csv',rows)
            counts=assign_splits(dataset)
            self.assertEqual(sum(counts.values()),80)
            model=root/'model'
            report=train(dataset,model)
            self.assertIn('validation_accepted',report)
            evaluated=evaluate(dataset,model/'model.joblib',root/'evaluation')
            self.assertGreater(evaluated['test_samples'],0)
            self.assertGreaterEqual(evaluated['accuracy_all'],.9)
            self.assertEqual(predict_dataset(dataset,model/'model.joblib',root/'prediction')['samples'],80)
            bad=read_rows(dataset/'labels.csv')
            target=bad[0]['group']
            same_group=[row for row in bad if row['group']==target]
            same_group[0]['split']='test' if same_group[1]['split']!='test' else 'train'
            save_rows(dataset/'labels.csv',bad)
            with self.assertRaises(ValueError):labeled_rows(dataset)


if __name__=='__main__':unittest.main()
