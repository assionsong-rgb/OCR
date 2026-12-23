"""Build offline review pages from existing results. Never imports or invokes OCR."""
from result_json import dumps_result, loads_result
import argparse
import base64
from contextlib import closing
import csv
import hashlib
import html
import io
import json
from pathlib import Path
import tempfile

VERSION = 'preview-4'


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def safe_json(data):
    return json.dumps(data,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')


HEAD = '''<!doctype html><html lang="zh"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>本地识别对照</title><style>
body{font:16px system-ui;margin:20px;background:#f4f6f8;color:#17212b}a{color:#075da8}button,select,input{font:inherit;margin:4px;padding:5px} .layout{display:grid;grid-template-columns: minmax(0,3fr) minmax(300px,2fr);gap:16px}.scan{overflow:auto;max-height:85vh;background:white}.canvas{position:relative}img{display:block;width:100%}svg{position:absolute;inset:0;width:100%;height:100%}rect{fill:#1590ee15;stroke:#1677c8;stroke-width:1.5;cursor:pointer}rect.active{fill:#ff8b0040;stroke:#d45600;stroke-width:3}.rows{overflow:auto;max-height:74vh}.row{padding:10px;background:white;border-bottom:1px solid #ccc;white-space:pre-wrap;cursor:pointer}.row.active{background:#fff0ce}svg text{fill:#b33000;font-size:12px;paint-order:stroke;stroke:white;stroke-width:2px;pointer-events:none}small{color:#506070}.warning{background:#fff0ce;padding:10px}</style>
'''


JS = '''
const d=JSON.parse(document.getElementById('payload').textContent), ns='http://www.w3.org/2000/svg';
const rows=document.querySelector('.rows'), svg=document.querySelector('svg');
svg.setAttribute('viewBox',`0 0 ${d.width} ${d.height}`);
let active=null;const marks={}, symbolDecisions={};
function showSymbol(i) {
    const panel = document.querySelector('#symbol-panel');
    panel.replaceChildren();
    const review = (d.symbol_reviews || {})[i];
    if (!review) return;
    const heading = document.createElement('h3');
    heading.textContent = '疑似符号复核 #' + (Number(i) + 1);
    panel.append(heading);
    const explanation = document.createElement('p');
    const regionNames = {detected_cell:'已检测完整单元格', option_context:'选项上下文',label_context:'左侧字段上下文',local_context:'局部上下文，未检测到完整单元格'};
    explanation.textContent = regionNames[review.region_kind] + '。' + review.explanation;
    panel.append(explanation);
    for (const [name, url] of [['字符局部原图', review.detail_image], ['所在单元格或边界回退区域', review.cell_image], ['相关字段或选项上下文', review.context_image]]) {
        const caption = document.createElement('p'); caption.textContent = name; panel.append(caption);
        const image = document.createElement('img'); image.src = url; image.alt = name;
        image.style.maxHeight = name === '字符局部原图' ? '160px' : '260px';
        image.style.objectFit = 'contain'; panel.append(image);
    }
    const evidence = document.createElement('small');
    evidence.textContent = '形状线索 ' + JSON.stringify(review.evidence) + '；参考字高 ' + review.reference_text_height_pixels + 'px；边界状态 ' + review.boundary_status;
    panel.append(evidence);
    const decision = symbolDecisions[i] || {status:'待核实', corrected_text:''};
    const status = document.createElement('select');
    ['待核实','保留原值','确认修正','确认噪点'].forEach(value => {
        const option = document.createElement('option'); option.textContent = value; status.append(option);
    });
    status.value = decision.status;
    const correction = document.createElement('input');
    correction.placeholder = '人工确认后的字符，例如 / 或 。'; correction.value = decision.corrected_text;
    const save = () => {symbolDecisions[i] = {status:status.value, corrected_text:correction.value};};
    status.onchange = save; correction.oninput = save;
    panel.append(document.createElement('br'), status, correction);
    const note = document.createElement('p');
    note.textContent = '先看原图再确认。修正和噪点标记随本页核对记录导出。'; panel.append(note);
}
function select(i){active=i;document.querySelectorAll('[data-i]').forEach(e=>e.classList.toggle('active',e.dataset.i==i));const row=document.querySelector('.row[data-i="'+i+'"]');if(row)row.scrollIntoView({block:'nearest'});showSymbol(i);}
function draw(){rows.replaceChildren();svg.replaceChildren();const f=document.querySelector('#filter').value,threshold=Number(document.querySelector('#threshold').value);
d.segments.forEach((s,i)=>{if(f==='low'&&!(typeof s.confidence==='number'&&s.confidence<threshold))return;if(f==='numbers'&&!/[0-9±Ωμµ]/.test(s.text))return;if(f==='symbols'&&!(d.symbol_reviews||{})[i])return;
const row=document.createElement('div');row.className='row';row.dataset.i=i;row.onclick=()=>select(i);
const label=document.createElement('div');label.textContent=`#${i+1}（段ID ${s.id}） 置信度：${s.confidence==null?'无／直接提取':s.confidence.toFixed(3)}\n${s.text}`;if((d.symbol_reviews||{})[i])label.textContent+=' 〔疑似符号〕';row.append(label);
if(s.crop_refinement){const info=document.createElement('small');info.textContent='首次识别 '+s.crop_refinement.original_text+'；局部复识别 '+s.crop_refinement.selection+'（待人工核对）';row.append(info);}
const status=document.createElement('select');['待核对','正确','识别错误','无法辨认'].forEach(v=>{let o=document.createElement('option');o.textContent=v;status.append(o)});status.value=marks[i]||'待核对';status.onclick=e=>e.stopPropagation();status.onchange=()=>marks[i]=status.value;row.append(status);rows.append(row);
if(d.overlay&&Array.isArray(s.bbox)&&s.bbox.length===4){const [x,y,r,b]=s.bbox;const box=document.createElementNS(ns,'rect');[['x',x],['y',y],['width',Math.max(0,r-x)],['height',Math.max(0,b-y)]].forEach(([k,v])=>box.setAttribute(k,v));box.dataset.i=i;box.onclick=()=>select(i);svg.append(box);const t=document.createElementNS(ns,'text');t.setAttribute('x',x);t.setAttribute('y',Math.max(12,y));t.textContent=i+1;svg.append(t);}
});if(active!==null)select(active);}
document.querySelector('#filter').onchange=draw;document.querySelector('#threshold').onchange=draw;
document.querySelector('#zoom').oninput=e=>document.querySelector('.canvas').style.width=e.target.value+'%';
document.querySelector('#export').onclick=()=>{
    const decisions = [];
    for (const [index, decision] of Object.entries(symbolDecisions)) {
        if (decision.status === '确认修正' && !decision.corrected_text.trim()) {
            alert('请填写确认修正后的字符，若为噪点请选择确认噪点。'); return;
        }
        const review = d.symbol_reviews[index];
        decisions.push({segment_id:review.segment_id, original_text:review.original_text,
            original_confidence:review.original_confidence, status:decision.status,
            corrected_text:decision.status==='保留原值'?review.original_text:decision.status==='确认噪点'?'':decision.corrected_text,
            bbox:d.segments[index].bbox,coordinate_system:d.coordinate_system,
            evidence:review.evidence,region_pixels:review.region_pixels,
            detail_pixels:review.detail_pixels,cell_pixels:review.cell_pixels,
            boundary_status:review.boundary_status,text_height_source:review.text_height_source,
            reference_text_height_pixels:review.reference_text_height_pixels,
            context_segment_ids:review.context_segment_ids});
    }
    const data={document_id:d.document_id,page:d.page,result_sha256:d.result_sha256,
        segment_marks:marks,symbol_decisions:decisions,page_notes:document.querySelector('textarea').value};
    const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='review_page_'+d.page+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};draw();
'''


def image_data(image):
    buf=io.BytesIO();image.convert('RGB').save(buf,format='JPEG',quality=90)
    return 'data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode()


def create_preview(source,result_path,destination,collect_all_symbols=False,page_number=None):
    from PIL import Image,ImageOps
    data=loads_result(result_path.read_text(encoding='utf-8'))
    if digest(source)!=data['document_id']: raise ValueError('Source fingerprint mismatch')
    result_hash=digest(result_path)
    rendered = {}
    if destination is not None:
        destination.mkdir(parents=True,exist_ok=True)
    pdf=None
    if source.suffix.lower()=='.pdf':
        import pypdfium2
        pdf=pypdfium2.PdfDocument(str(source))
    links=[]
    try:
        for record in data['pages']:
            if page_number is not None and record['page'] != page_number:
                continue
            number=record['page'];overlay=True;warning=''
            if pdf is not None:
                with closing(pdf[number-1]) as page:
                    w,h=page.get_size();scale=min(300/72,(24_000_000/(w*h))**.5)
                    with closing(page.render(scale=scale)) as bitmap:
                        image=bitmap.to_pil().convert('RGB')
                    if page.get_rotation() and record['method']=='native':
                        overlay=False;warning='此页有旋转，旧版文字层坐标可能不匹配，已隐藏文字框，请人工对照。'
            else:
                with Image.open(source) as original:
                    if original.width*original.height>40_000_000:raise ValueError('Image too large')
                    image=ImageOps.exif_transpose(original).convert('RGBA')
                    white=Image.new('RGB',image.size,'white');white.paste(image,mask=image.getchannel('A'));image=white
            filename=f'page_{number:04d}.html'
            links.append(f'<li><a href="{filename}">第 {number} 页（{len(record["segments"])} 段）</a></li>')
            payload=dict(record,overlay=overlay,document_id=data['document_id'],result_sha256=result_hash)
            from symbol_review import build_symbol_reviews
            payload['symbol_reviews'] = build_symbol_reviews(image, record,
                include_high_confidence=collect_all_symbols) if overlay else {}
            preview_image = image.copy()
            preview_image.thumbnail((3000,3000))
            nav='<a href="index.html">返回文档目录</a>' if destination is not None else '临时预览：使用外层页码切换；关闭后核对标记不保留。'
            page_html=HEAD+f'<nav>{nav}</nav><h2>第 {number} 页 · {len(record["segments"])} 段</h2>'
            page_html+='<p>检查原图无框区域以发现漏识别。标记仅保留在当前页面内存，翻页前请导出；导出文件也需保密。</p>'
            if warning:page_html+='<p class="warning">'+warning+'</p>'
            if not record['segments']:page_html+='<p class="warning">本页没有识别文字，请检查原页面。</p>'
            page_html+='<div class="layout"><div><label>放大 <input id="zoom" type="range" min="50" max="300" value="100"></label><div class="scan"><div class="canvas"><img alt="原页面" src="'+image_data(preview_image)+'"><svg></svg></div></div></div>'
            page_html+='<div><select id="filter"><option value="all">全部文字</option><option value="low">低置信度</option><option value="numbers">含数字或参数符号</option><option value="symbols">疑似符号</option></select><label>阈值<input id="threshold" type="number" min="0" max="1" step="0.05" value="0.8"></label><div class="rows" style="max-height:38vh"></div><section id="symbol-panel"></section><textarea placeholder="页面备注：漏识别、错位等"></textarea><button id="export">导出本页核对记录</button></div></div>'
            page_html+='<script id="payload" type="application/json">'+safe_json(payload)+'</script><script>'+JS+'</script></html>'
            if destination is None:
                rendered[filename] = page_html
            else:
                (destination/filename).write_text(page_html,encoding='utf-8')
    finally:
        if pdf is not None:pdf.close()
    if destination is None:
        return rendered
    (destination/'index.html').write_text(HEAD+'<a href="../index.html">返回总目录</a><h2>文档逐页对照</h2><ul>'+''.join(links)+'</ul></html>',encoding='utf-8')
    (destination/'complete.json').write_text(json.dumps({'version':VERSION,'result_sha256':result_hash,'page_count':len(links)}),encoding='utf-8')


def overwrite_preview(source, result_path, destination, collect_all_symbols=False):
    """Render everything before replacing generated files in the existing preview."""
    with tempfile.TemporaryDirectory(prefix='.preview_build_', dir=destination.parent) as temporary:
        staging = Path(temporary) / 'pages'
        create_preview(source, result_path, staging, collect_all_symbols)
        destination.mkdir(exist_ok=True)
        generated_names = {path.name for path in staging.iterdir()}
        # Each replace is atomic on the same volume. Publish the directory index last.
        files = sorted(staging.iterdir(), key=lambda path: path.name == 'index.html')
        for path in files:
            path.replace(destination / path.name)
        for old_page in destination.glob('page_*.html'):
            if old_page.name not in generated_names and old_page.stem[5:].isdigit():
                old_page.unlink()


def batch_preview(input_dir,output_root,collect_all_symbols=False):
    # User runs this locally. No OCR, weights or batch fingerprint/state changes.
    source_map={}
    for path in input_dir.rglob('*'):
        if path.is_file() and path.suffix.lower() in {'.pdf','.jpg','.jpeg','.png'}:
            source_map.setdefault(digest(path),path)
    results={}
    for summary in sorted(output_root.glob('batch_*/summary.csv')):
        with summary.open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f):
                if row['status'] in {'Success','Skipped'} and row['result']:
                    result=(output_root/row['result']).resolve()
                    if result.is_relative_to(output_root.resolve()) and result.is_file():
                        results[(row['sha256'],str(result))]=result
    # Older single-file runs have no batch summary. Match these by document_id too.
    for result in output_root.rglob('extraction.json'):
        if not result.resolve().is_relative_to(output_root.resolve()):continue
        try:
            data=loads_result(result.read_text(encoding='utf-8'))
            source_hash=data['document_id']
            if isinstance(data.get('pages'),list):results[(source_hash,str(result.resolve()))]=result.resolve()
        except (OSError,ValueError,KeyError,TypeError):
            print('Ignoring an unreadable extraction result')
    latest = {}
    for (source_hash, _), result in results.items():
        # mtime records actual result generation/copy time, including older single runs.
        rank = (result.stat().st_mtime_ns, str(result))
        if source_hash not in latest or rank > latest[source_hash][0]:
            latest[source_hash] = (rank, result)
    preview_root=output_root/'review_preview';preview_root.mkdir(exist_ok=True)
    links=[];counts={'created':0,'updated':0,'failed':0,'source_missing':0}
    for source_hash, (_, result) in latest.items():
        source=source_map.get(source_hash)
        if source is None:
            counts['source_missing']+=1;continue
        key=source_hash
        destination=preview_root/key
        try:
            existed = (destination / 'index.html').exists()
            overwrite_preview(source, result, destination, collect_all_symbols)
            counts['updated' if existed else 'created'] += 1
            label=html.escape(str(source.relative_to(input_dir)))+' · '+html.escape(str(result.relative_to(output_root.resolve())))
            links.append(f'<li><a href="{key}/index.html">{label}</a></li>')
        except Exception as exc:
            counts['failed']+=1
            print('Preview failed:',type(exc).__name__)
    report=HEAD+'<h1>本地识别对照目录</h1><p>只读取已有结果，未调用 OCR。预览含原文和图像，应按机密资料管理。</p><p>'+html.escape(str(counts))+'</p><ul>'+''.join(links)+'</ul></html>'
    temporary_index = preview_root / 'index.html.tmp'
    temporary_index.write_text(report, encoding='utf-8')
    temporary_index.replace(preview_root / 'index.html')
    return counts


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input-dir',type=Path,required=True)
    p.add_argument('--output-root',type=Path,required=True)
    p.add_argument('--collect-all-symbols',action='store_true',help='Include high-confidence isolated symbols for classifier labeling')
    a=p.parse_args()
    # No OCR module import. Block Python network operations for preview generation.
    import sys
    def audit(event,args):
        if event in {'socket.connect','socket.getaddrinfo','socket.sendto','socket.sendmsg'}:raise RuntimeError('Network blocked')
    sys.addaudithook(audit)
    try:
        if not a.input_dir.is_dir() or not a.output_root.is_dir():raise ValueError('Directory missing')
        counts=batch_preview(a.input_dir.resolve(),a.output_root.resolve(),a.collect_all_symbols)
        print(counts)
        return 1 if counts['failed'] else 0
    except Exception as exc:
        print('Preview batch failed:',type(exc).__name__);return 1


if __name__=='__main__':raise SystemExit(main())
