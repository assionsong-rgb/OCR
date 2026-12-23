"""Offline symbol dataset, annotation, document-group split and baseline training."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import sys


LABELS = {
    'slash': '/', 'digit_1': '数字 1', 'digit_7': '数字 7',
    'period': '中文句号 。', 'letter_o': '小写字母 o', 'letter_O': '大写字母 O',
    'digit_0': '数字 0', 'dash': '横线', 'noise': '噪点／无有效字符',
    'other': '其他有效符号', 'uncertain': '无法确定，暂不训练',
}
FIELDS = ['sample_id', 'document_id', 'page', 'segment_id', 'ocr_text',
          'image', 'context_image', 'label', 'group', 'split', 'result_sha256']


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def save_rows(path, rows):
    temporary = path.with_suffix('.csv.tmp')
    with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def local_path(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Dataset path escapes its directory')
    return path


def png_bytes(data_url):
    from PIL import Image
    if not data_url.startswith('data:image/png;base64,'):
        raise ValueError('Expected an embedded PNG crop')
    content = base64.b64decode(data_url.split(',', 1)[1], validate=True)
    with Image.open(io.BytesIO(content)) as image:
        if image.width * image.height > 2_000_000:
            raise ValueError('Crop too large')
        image.verify()
    return content


def export_dataset(preview_root, dataset):
    dataset.mkdir(parents=True, exist_ok=True)
    (dataset / 'images').mkdir(exist_ok=True)
    labels_file = dataset / 'labels.csv'
    rows = read_rows(labels_file) if labels_file.exists() else []
    known = {row['sample_id'] for row in rows}
    for page in sorted(preview_root.glob('*/page_*.html')):
        # Current preview directories are exactly the full source SHA-256.
        if not re.fullmatch(r'[a-f0-9]{64}', page.parent.name):
            continue
        match = re.search(r'<script id="payload" type="application/json">(.*?)</script>',
                          page.read_text(encoding='utf-8'), re.S)
        if match is None:
            continue
        payload = json.loads(match[1])
        for review in payload.get('symbol_reviews', {}).values():
            detail = png_bytes(review['detail_image'])
            context = png_bytes(review['context_image'])
            identity = f'{payload["document_id"]}:{payload["page"]}:{review["segment_id"]}:'
            sample_id = hashlib.sha256(identity.encode() + detail + context).hexdigest()
            if sample_id in known:
                continue
            relative = 'images/' + sample_id + '.png'
            context_relative = 'images/' + sample_id + '_context.png'
            for name, content in [(relative, detail), (context_relative, context)]:
                path = local_path(dataset, name)
                if path.exists() and path.read_bytes() != content:
                    raise ValueError('Existing crop content differs')
                path.write_bytes(content)
            rows.append({
                'sample_id': sample_id, 'document_id': payload['document_id'],
                'page': str(payload['page']), 'segment_id': str(review['segment_id']),
                'ocr_text': review['original_text'], 'image': relative,
                'context_image': context_relative, 'label': '',
                'group': payload['document_id'], 'split': '',
                'result_sha256': payload['result_sha256'],
            })
            known.add(sample_id)
    save_rows(labels_file, rows)
    return len(rows)


ANNOTATION_JS = r'''
const data=JSON.parse(document.getElementById('data').textContent);
const rows=data.rows; let index=0;
const byId=id=>document.getElementById(id);
const labels=byId('label');
for(const [value,text] of [['','待标注'],...Object.entries(data.labels)]){
  const option=document.createElement('option');option.value=value;option.textContent=text;labels.append(option);
}
function show(){
  if(!rows.length){byId('info').textContent='没有样本，请先生成符号对照并导出样本。';return;}
  const row=rows[index];
  byId('info').textContent=`${index+1}/${rows.length} · 文档 ${row.document_id.slice(0,12)} · 页 ${row.page} · 段 ${row.segment_id}`;
  byId('original').textContent='原 OCR 值（仅供参考） '+row.ocr_text;
  byId('crop').src=data.images[row.image];byId('context').src=data.images[row.context_image];
  labels.value=row.label;
  byId('progress').textContent='已标注 '+rows.filter(r=>r.label).length+' / '+rows.length;
}
labels.onchange=()=>{if(rows.length){rows[index].label=labels.value;byId('progress').textContent='已标注 '+rows.filter(r=>r.label).length+' / '+rows.length;}};
byId('previous').onclick=()=>{index=Math.max(0,index-1);show();};
byId('next').onclick=()=>{index=Math.min(rows.length-1,index+1);show();};
byId('unlabeled').onclick=()=>{const found=rows.findIndex((r,i)=>i>index&&!r.label);index=found<0?Math.max(0,rows.findIndex(r=>!r.label)):found;show();};
byId('resume').onchange=async event=>{
  const file=event.target.files[0];if(!file)return;
  try{
    const saved=JSON.parse(await file.text());const map=new Map(saved.rows.map(r=>[r.sample_id,r.label]));
    for(const row of rows){const value=map.get(row.sample_id);if(value===''||Object.hasOwn(data.labels,value))row.label=value;}
    show();
  }catch{alert('请选择本工具导出的标注进度 JSON。');}
};
byId('save').onclick=()=>{
  const blob=new Blob([JSON.stringify({version:1,rows:rows.map(r=>({sample_id:r.sample_id,label:r.label}))},null,2)],{type:'application/json'});
  const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download='symbol_labels.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};show();
'''


def annotation_page(dataset):
    from review_preview import safe_json
    rows = read_rows(dataset / 'labels.csv')
    images = {}
    for row in rows:
        for column in ('image', 'context_image'):
            name = row[column]
            if name not in images:
                images[name] = 'data:image/png;base64,' + base64.b64encode(local_path(dataset, name).read_bytes()).decode()
    payload = safe_json({'rows': rows, 'labels': LABELS, 'images': images})
    document = '''<!doctype html><html lang="zh"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'">
<title>本地符号标注</title><style>
body{font:17px system-ui;margin:24px;background:#f4f6f8}button,select,input{font:inherit;margin:6px;padding:8px}
.images{display:grid;grid-template-columns:1fr 2fr;gap:20px;background:white;padding:20px}img{width:100%;height:300px;object-fit:contain;image-rendering:auto}
</style><h1>本地符号标注</h1>
<p>根据原图及上下文选择真实类别。看不清请选择无法确定。首次使用可先标注少量样本检查裁剪质量。</p>
<p id="info"></p><p id="original"></p><div class="images"><div>字符局部<img id="crop" alt="字符裁剪"></div><div>单元格及上下文<img id="context" alt="上下文"></div></div>
<select id="label"></select><button id="previous">上一张</button><button id="next">下一张</button><button id="unlabeled">下一个未标注</button><p id="progress"></p>
<button id="save">导出标注进度</button><label>恢复进度<input id="resume" type="file" accept=".json"></label>
<p>关闭前导出进度到批准的本地目录。标注进度须通过 import-labels 命令写入 labels.csv 后才能训练。</p>
<script id="data" type="application/json">''' + payload + '</script><script>' + ANNOTATION_JS + '</script></html>'
    (dataset / 'annotate.html').write_text(document, encoding='utf-8')
    return len(rows)


def import_labels(dataset, source):
    saved = json.loads(source.read_text(encoding='utf-8-sig'))
    rows = read_rows(dataset / 'labels.csv')
    by_id = {row['sample_id']: row for row in rows}
    for item in saved['rows']:
        if item['label'] and item['label'] not in LABELS:
            raise ValueError('Invalid class label')
        if item['sample_id'] not in by_id:
            raise ValueError('Annotation contains a sample outside this dataset')
    for item in saved['rows']:
        by_id[item['sample_id']]['label'] = item['label']
    save_rows(dataset / 'labels.csv', rows)
    return sum(bool(row['label']) for row in rows)


def assign_splits(dataset, seed=42):
    from sklearn.model_selection import GroupShuffleSplit
    rows = read_rows(dataset / 'labels.csv')
    groups = [row['group'] for row in rows]
    existing = {}
    for row in rows:
        if row['split']:
            if row['split'] not in {'train','validation','test'}:
                raise ValueError('Invalid existing split')
            prior = existing.setdefault(row['group'], row['split'])
            if prior != row['split']:
                raise ValueError('A document group has conflicting splits')
    if existing:
        # Appending data must not move prior test documents into training.
        for row in rows:
            group = row['group']
            if group not in existing:
                value = int(hashlib.sha256(f'{seed}:{group}'.encode()).hexdigest()[:8],16) % 10
                existing[group] = 'test' if value < 2 else 'validation' if value < 4 else 'train'
            row['split'] = existing[group]
        save_rows(dataset / 'labels.csv', rows)
        return {name:sum(row['split']==name for row in rows) for name in ('train','validation','test')}
    if len(set(groups)) < 5:
        raise ValueError('Need at least 5 source document groups before splitting')
    first = GroupShuffleSplit(n_splits=1, test_size=.2, random_state=seed)
    development, test = next(first.split(rows, groups=groups))
    second = GroupShuffleSplit(n_splits=1, test_size=.25, random_state=seed+1)
    train_local, validation_local = next(second.split(development, groups=[groups[i] for i in development]))
    for split, indices in [('train', development[train_local]), ('validation', development[validation_local]), ('test', test)]:
        for index in indices:
            rows[index]['split'] = split
    save_rows(dataset / 'labels.csv', rows)
    return {name: sum(row['split'] == name for row in rows) for name in ('train', 'validation', 'test')}


def features(path):
    import cv2
    import numpy as np
    from PIL import Image
    from skimage.feature import hog
    with Image.open(path) as image:
        gray = np.asarray(image.convert('L'))
    normalized = cv2.resize(gray, (64,64), interpolation=cv2.INTER_AREA)
    gradients = hog(normalized, orientations=9, pixels_per_cell=(8,8),
                    cells_per_block=(2,2), block_norm='L2-Hys', feature_vector=True)
    # Retain footprint within the padded crop; tight glyph normalization loses
    # the relative size that can help distinguish a period from o/0.
    foreground = normalized < 180
    return np.concatenate((gradients, np.array([gray.shape[1]/max(gray.shape[0],1), foreground.mean()]))).astype('float32')


def labeled_rows(dataset):
    rows = read_rows(dataset / 'labels.csv')
    groups = {}
    seen = set()
    for row in rows:
        if row['sample_id'] in seen:
            raise ValueError('Duplicate sample ID')
        seen.add(row['sample_id'])
        if row['label'] and row['label'] not in LABELS:
            raise ValueError('Invalid label')
        if row['split'] not in {'train', 'validation', 'test'}:
            raise ValueError('Run split before training')
        prior = groups.setdefault(row['group'], row['split'])
        if prior != row['split']:
            raise ValueError('Source group overlaps across dataset splits')
    return [row for row in rows if row['label'] and row['label'] != 'uncertain']


def predictions(model, x, score_threshold, margin_threshold):
    import numpy as np
    probabilities = model.predict_proba(x)
    order = np.argsort(probabilities, axis=1)
    top = probabilities[np.arange(len(x)), order[:, -1]]
    margin = top - probabilities[np.arange(len(x)), order[:, -2]]
    labels = model.classes_[order[:, -1]]
    accepted = (top >= score_threshold) & (margin >= margin_threshold)
    return labels, top, margin, accepted


def train(dataset, output):
    from collections import Counter
    import joblib
    import numpy as np
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    rows = labeled_rows(dataset)
    training = [row for row in rows if row['split'] == 'train']
    validation = [row for row in rows if row['split'] == 'validation']
    counts = Counter(row['label'] for row in training)
    if len(counts) < 2 or min(counts.values()) < 5 or len(validation) < 5:
        raise ValueError('Need 2+ train classes, 5+ train samples per class and 5+ validation samples')
    if any(row['label'] not in counts for row in validation):
        raise ValueError('A validation class has no training samples')
    x = np.stack([features(local_path(dataset, row['image'])) for row in training])
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight='balanced'))
    model.fit(x, [row['label'] for row in training])
    validation_x = np.stack([features(local_path(dataset, row['image'])) for row in validation])
    truth = np.array([row['label'] for row in validation])
    # Tune rejection using validation only. A separate test evaluates this choice.
    threshold, margin_threshold, coverage = 1.01, 1.01, 0
    for score in [.7, .8, .9, .95, .98, .995]:
        for margin in [.1, .2, .35]:
            predicted, _, _, accepted = predictions(model, validation_x, score, margin)
            count = int(accepted.sum())
            if count >= 5 and float((predicted[accepted] == truth[accepted]).mean()) >= .99 and count > coverage:
                threshold, margin_threshold, coverage = score, margin, count
    output.mkdir(parents=True, exist_ok=False)
    bundle = {'version': 1, 'model': model, 'score_threshold': threshold,
              'margin_threshold': margin_threshold, 'training_sample_ids': [row['sample_id'] for row in training],
              'development_groups': sorted({row['group'] for row in training + validation}),
              'feature_version': 'hog64-footprint-1'}
    joblib.dump(bundle, output / 'model.joblib')
    report = {'training_counts': dict(counts), 'validation_samples': len(validation),
              'validation_accepted': coverage, 'score_threshold': threshold,
              'margin_threshold': margin_threshold,
              'note': 'Scores are not a guarantee of correctness. No automatic OCR replacement enabled.'}
    (output / 'training_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


def evaluate(dataset, model_file, output):
    import joblib
    import numpy as np
    from sklearn.metrics import classification_report, confusion_matrix
    bundle = joblib.load(model_file)
    model = bundle['model']
    rows = [row for row in labeled_rows(dataset) if row['split'] == 'test']
    if not rows or any(row['group'] in bundle['development_groups'] for row in rows):
        raise ValueError('Need an independent document-group test set')
    x = np.stack([features(local_path(dataset, row['image'])) for row in rows])
    truth = np.array([row['label'] for row in rows])
    predicted, top, margin, accepted = predictions(model, x, bundle['score_threshold'], bundle['margin_threshold'])
    classes = sorted(set(truth) | set(predicted))
    report = {
        'test_samples': len(rows), 'accuracy_all': float((predicted == truth).mean()),
        'accepted_samples': int(accepted.sum()), 'coverage': float(accepted.mean()),
        'accepted_accuracy': float((predicted[accepted] == truth[accepted]).mean()) if accepted.any() else None,
        'classification': classification_report(truth, predicted, output_dict=True, zero_division=0),
        'confusion_labels': classes, 'confusion_matrix': confusion_matrix(truth, predicted, labels=classes).tolist(),
        'false_accepts': int(((predicted != truth) & accepted).sum()),
        'note': 'Independent test only. Rejection thresholds were selected using validation.'}
    output.mkdir(parents=True, exist_ok=False)
    (output / 'test_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    with (output / 'test_predictions.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['sample_id','truth','candidate','score','margin','accepted'])
        for row, label, value, gap, accept in zip(rows, predicted, top, margin, accepted):
            writer.writerow([row['sample_id'],row['label'],label,float(value),float(gap),bool(accept)])
    return {key: report[key] for key in ('test_samples','accuracy_all','accepted_samples','accepted_accuracy','false_accepts')}


def predict_dataset(dataset, model_file, output):
    import joblib
    import numpy as np
    bundle = joblib.load(model_file)
    rows = read_rows(dataset / 'labels.csv')
    if not rows:
        raise ValueError('No samples to predict')
    x = np.stack([features(local_path(dataset,row['image'])) for row in rows])
    labels, scores, margins, accepted = predictions(bundle['model'], x,
        bundle['score_threshold'], bundle['margin_threshold'])
    output.mkdir(parents=True, exist_ok=False)
    with (output / 'predictions.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['sample_id','document_id','page','segment_id','ocr_text',
                         'candidate_label','score','margin','accepted'])
        for row, label, score, margin, accept in zip(rows, labels, scores, margins, accepted):
            writer.writerow([row['sample_id'],row['document_id'],row['page'],row['segment_id'],
                             row['ocr_text'],label,float(score),float(margin),bool(accept)])
    return {'samples':len(rows),'accepted_candidates':int(accepted.sum())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    export = sub.add_parser('export')
    export.add_argument('--preview-root', type=Path, required=True)
    export.add_argument('--dataset', type=Path, required=True)
    for name in ('annotate','import-labels','split','train','evaluate','predict'):
        child = sub.add_parser(name)
        child.add_argument('--dataset', type=Path, required=True)
        if name == 'import-labels': child.add_argument('--labels', type=Path, required=True)
        if name in {'train','evaluate','predict'}: child.add_argument('--output', type=Path, required=True)
        if name in {'evaluate','predict'}: child.add_argument('--model', type=Path, required=True)
    args = parser.parse_args()
    # Local processing only. This does not replace OS network restrictions.
    def audit(event, values):
        if event in {'socket.connect','socket.getaddrinfo','socket.sendto','socket.sendmsg'}:
            raise RuntimeError('Python network blocked')
    sys.addaudithook(audit)
    try:
        if args.command == 'export': result = export_dataset(args.preview_root, args.dataset)
        elif args.command == 'annotate': result = annotation_page(args.dataset)
        elif args.command == 'import-labels': result = import_labels(args.dataset, args.labels)
        elif args.command == 'split': result = assign_splits(args.dataset)
        elif args.command == 'train': result = train(args.dataset, args.output)
        elif args.command == 'evaluate': result = evaluate(args.dataset, args.model, args.output)
        else: result = predict_dataset(args.dataset, args.model, args.output)
        print(result)
        return 0
    except Exception as exc:
        print('Symbol classifier failed:', type(exc).__name__, str(exc) if isinstance(exc, ValueError) else '(inspect locally)', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
