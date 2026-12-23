"""Loopback-only testing UI. Uploads and outputs remain on this computer."""
from result_json import dumps_result, loads_result
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import time
import io
import zipfile
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import uuid
import webbrowser
from result_handoff import record_file, export_handoff, READY

ROOT = Path(__file__).resolve().parent
DOCS = {'.pdf', '.png', '.jpg', '.jpeg', '.xls', '.xlsx', '.eml', '.dat'}
LIMIT = 64 * 1024 * 1024
TOTAL = 512 * 1024 * 1024


def safe_relative(name):
    name = name.replace('\\', '/')
    parts = PurePosixPath(name).parts
    if not parts or name.startswith('/') or any(p in {'.', '..'} or ':' in p or
            p.endswith((' ', '.')) or any(ord(c) < 32 for c in p) or
            any(c in p for c in '<>"|?*') or
            p.split('.')[0].upper() in {'CON','PRN','AUX','NUL', *('COM'+str(n) for n in range(1,10)), *('LPT'+str(n) for n in range(1,10))}
            for p in parts):
        raise ValueError('无效的相对路径')
    return Path(*parts)


class App:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.data.mkdir(parents=True, exist_ok=True)
        self.jobs = {}
        self.previews = {}
        self.preview_lock = threading.Lock()
        self.lock = threading.RLock()
        self.queue = ThreadPoolExecutor(max_workers=1)
        self.token = secrets.token_urlsafe(32)

    def create(self, options):
        for flag in ('retest', 'overwrite'):
            if not isinstance(options.get(flag, False), bool):
                raise ValueError('重测选项无效')
        if options.get('mode') not in {'auto','ocr','native'} or options.get('device') not in {'cpu','gpu:0'}:
            raise ValueError('识别模式或设备无效')
        if options.get('dpi') not in {150,200,300}:
            raise ValueError('DPI 无效')
        if not isinstance(options.get('model_root', ''), str):
            raise ValueError('模型路径无效')
        key = uuid.uuid4().hex
        base = self.data / 'jobs' / key
        (base / 'input').mkdir(parents=True)
        (base / 'results').mkdir()
        job = {'id':key,'status':'待上传','message':'','options':options,'files':[],
               'bytes':0,'results':[],'base':str(base),'completed':0,'total':0}
        with self.lock:
            self.jobs[key] = job
        return key

    def upload(self, key, name, stream, size):
        relative = safe_relative(name)
        with self.lock:
            job = self.jobs[key]
            if job['status'] != '待上传' or size < 0 or size > LIMIT or job['bytes']+size > TOTAL or len(job['files']) >= 5000:
                raise ValueError('上传状态或大小超出限制（单文件64 MiB，总计512 MiB）')
            if str(relative).casefold() in {f.casefold() for f in job['files']}:
                raise ValueError('同名文件重复，请分批提交')
            target = Path(job['base']) / 'input' / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with target.open('xb') as out:
                    remaining = size
                    while remaining:
                        chunk = stream.read(min(1024*1024, remaining))
                        if not chunk:
                            raise ValueError('文件上传中断')
                        out.write(chunk)
                        remaining -= len(chunk)
            except Exception:
                target.unlink(missing_ok=True)
                raise
            job['files'].append(str(relative))
            job['bytes'] += size

    def start(self, key):
        with self.lock:
            job = self.jobs[key]
            if job['status'] != '待上传' or not job['files']:
                raise ValueError('任务已启动或没有文件')
            job['status'] = '排队中'
        self.queue.submit(self.run, key)

    def snapshot(self, key):
        with self.lock:
            j = self.jobs[key]
            return {k:v for k,v in j.items() if k not in {'base','options','files'}}

    def export(self, key):
        with self.lock:
            return export_handoff(self.data, self.jobs[key])

    def add_result(self, job, label, status, path=None):
        with self.lock:
            job['results'].append({'label':label,'status':status,'path':str(path) if path else None})

    def preview(self, key, index, page=1, save=False):
        from review_preview import create_preview, digest
        with self.preview_lock:
            job = self.jobs[key]
            if job['status'] in {'待上传', '排队中', '处理中'}:
                raise ValueError('请等待任务完成')
            row = job['results'][int(index)]
            if not row.get('can_preview'):
                raise ValueError('此结果不支持图文对照')
            source = Path(row['preview_source']).resolve()
            result = Path(row['path']).resolve()
            if not source.is_relative_to(self.data) or not result.is_relative_to(self.data):
                raise ValueError('结果路径无效')
            if row.get('result_sha256') and digest(result) != row['result_sha256']:
                raise ValueError('结果已改变，请重新测试后预览')
            data = loads_result(result.read_text(encoding='utf-8'))
            numbers = [r['page'] for r in data['pages']]
            suffix = source.suffix.lower()
            labels = {}
            if suffix == '.eml':
                numbers = [1]
                labels = {1: '邮件全文'}
            elif suffix in {'.xls', '.xlsx'}:
                labels = {r['page']: r['sheet_name'] for r in data['pages']}
            if int(page) not in numbers:
                raise ValueError('页码无效')
            if labels:
                from native_preview import render
                pages = render(source, data, None if save else int(page))
            else:
                pages = create_preview(source, result, None, page_number=None if save else int(page))
            if save:
                folder = Path(job['base'])/'saved_previews'
                folder.mkdir(exist_ok=True)
                target = folder/(str(index)+'_'+source.stem+'.zip')
                temporary = target.with_suffix('.tmp')
                try:
                    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
                        for name, text in pages.items():
                            archive.writestr(name, text)
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
                return {'saved': True, 'path': str(target)}
            now = time.monotonic()
            self.previews = {k:v for k,v in self.previews.items() if v[0] > now}
            while len(self.previews) >= 4:
                self.previews.pop(next(iter(self.previews)))
            ticket = secrets.token_urlsafe(32)
            self.previews[ticket] = (now+600, next(iter(pages.values())).encode('utf-8'))
            return {'url': '/preview/'+ticket, 'pages': numbers, 'labels': labels}

    def command(self, job, args, timeout=1900):
        env = os.environ.copy()
        env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', HF_HUB_OFFLINE='1', PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK='True')
        if Path(args[0]).name == 'gerber_extract.py' and (ROOT/'_gerber_deps').is_dir():
            env['PYTHONPATH'] = str(ROOT/'_gerber_deps') + os.pathsep + env.get('PYTHONPATH','')
        with (Path(job['base'])/'run.log').open('a',encoding='utf-8') as log:
            try:
                process = subprocess.Popen([sys.executable, *map(str,args)], cwd=ROOT,
                    stdout=log, stderr=subprocess.STDOUT, env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                try:
                    return process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    if os.name == 'nt':
                        subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'], stdout=log, stderr=log)
                    else:
                        process.kill()
                    process.wait()
                    log.write('\nTask timeout\n')
                    return 1
            except OSError as exc:
                log.write(type(exc).__name__ + '\n')
                return 1

    def run(self, key):
        job = self.jobs[key]
        base = Path(job['base'])
        job['status'] = '处理中'
        try:
            from gerber_extract import read_sources, detect
            candidates = []
            expanded_total = 0
            expanded_count = 0
            for index, name in enumerate(job['files']):
                path = base/'input'/name
                if path.suffix.lower() == '.zip':
                    job['message'] = '正在展开 ZIP：' + name
                    staged = []
                    try:
                        seen = set()
                        for member, data in read_sources(path):
                            relative = safe_relative(member)
                            if str(relative).casefold() in seen:
                                raise ValueError('ZIP 同名条目')
                            seen.add(str(relative).casefold())
                            expanded_total += len(data)
                            expanded_count += 1
                            if expanded_total > TOTAL or expanded_count > 5000:
                                raise ValueError('ZIP 展开后超过任务限制')
                            target = base/'expanded'/str(index)/relative
                            target.parent.mkdir(parents=True,exist_ok=True)
                            target.write_bytes(data)
                            staged.append((name+' / '+member, target))
                        candidates.extend(staged)
                    except Exception as exc:
                        self.add_result(job,name,'压缩包失败：'+type(exc).__name__)
                else:
                    candidates.append((name,path))
            job['total'] = len(candidates)
            for index,(name,path) in enumerate(candidates):
                first_result = len(job['results'])
                job['message'] = name
                suffix = path.suffix.lower()
                dat_cam = False
                if suffix == '.dat':
                    with path.open('rb') as stream:
                        dat_cam = detect(stream.read(65536),path.name) in {'gerber','excellon'}
                if suffix in DOCS and not dat_cam:
                    folder = base/'document_inputs'/str(index)
                    folder.mkdir(parents=True)
                    shutil.copyfile(path,folder/path.name)
                    output = self.data/'ocr_results'
                    before = set(output.glob('batch_*')) if output.exists() else set()
                    opts = job['options']
                    args = [ROOT/'pdf_batch.py','--input-dir',folder,'--output-root',output,
                            '--mode',opts['mode'],'--dpi',str(opts['dpi']),'--device',opts['device'],
                            '--model-root',opts.get('model_root','')]
                    if opts.get('retest') or opts.get('overwrite'):
                        args.append('--retest-all')
                    code = self.command(job,args)
                    batches = set(output.glob('batch_*')) - before
                    found = False
                    for batch in sorted(batches):
                        summary = batch/'summary.csv'
                        if not summary.exists():
                            continue
                        with summary.open(encoding='utf-8-sig',newline='') as stream:
                            for row in csv.DictReader(stream):
                                result = output/row['result'] if row['result'] else None
                                self.add_result(job,name,{'Success':'完成','Skipped':'复用已有结果','Failed':'失败'}.get(row['status'],'失败'),result)
                                found = True
                    if not found:
                        self.add_result(job,name,'失败，请查看本地日志')
                else:
                    with path.open('rb') as stream:
                        kind = detect(stream.read(65536),path.name)
                    if kind in {'gerber','excellon'}:
                        dest = base/'results'/(str(index)+'_'+path.stem)
                        code = self.command(job,[ROOT/'gerber_extract.py','--input',path,'--output',dest])
                        result = dest/'gerber_extraction.json'
                        label = '完成' if code == 0 else '失败或需检查'
                        if result.exists():
                            payload = loads_result(result.read_text(encoding='utf-8'))
                            if any(f.get('status') == 'empty' for f in payload.get('files', [])):
                                label = '未解析到图形对象，请本地核对原文件'
                        self.add_result(job,name,label,result if result.exists() else None)
                    else:
                        self.add_result(job,name,'不支持的压缩包，请先本地解压' if kind == 'unsupported_archive' else '未处理：不支持的文件格式')
                rows = job['results'][first_result:]
                if suffix in {'.pdf', '.png', '.jpg', '.jpeg', '.eml', '.xls', '.xlsx'}:
                    for row in rows:
                        if row['status'] in READY and row.get('path'):
                            row['preview_source'] = str(path)
                            row['can_preview'] = True
                try:
                    with self.lock:
                        record_file(self.data, job, rows, path, name, ROOT)
                except Exception as exc:
                    for row in rows:
                        if row['status'] in READY:
                            row['status'] = '结果校验或覆盖失败，请检查本地日志'
                    with (base/'run.log').open('a',encoding='utf-8') as log:
                        log.write('Result publication: '+str(exc)+'\n')
                job['completed'] = index+1
            job['status'] = '完成' if job['results'] and all(r['status'] in READY for r in job['results']) else '完成（有失败或未处理项）'
            job['message'] = '请查看结果列表；提取完成不代表参数审核通过。'
        except Exception as exc:
            job['status'] = '失败'
            job['message'] = '后台异常：'+type(exc).__name__+'，请查看本地日志。'
            import traceback
            with (base/'run.log').open('a',encoding='utf-8') as stream:
                traceback.print_exc(file=stream)
        finally:
            (base/'task.json').write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self,status,value,kind='application/json; charset=utf-8'):
            data = value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def guard(self,auth=False):
            host = self.headers.get('Host','')
            expected = '127.0.0.1:'+str(self.server.server_port)
            if host != expected or self.headers.get('Origin', 'http://'+expected) != 'http://'+expected:
                raise ValueError('只允许本机页面访问')
            if auth and not secrets.compare_digest(self.headers.get('X-Local-Token',''),app.token):
                raise ValueError('请从启动入口重新打开页面')

        def do_GET(self):
            try:
                url = urlparse(self.path)
                self.guard(url.path.startswith('/api/'))
                if url.path in {'/','/app.js','/style.css'}:
                    file = {'/':'index.html','/app.js':'app.js','/style.css':'style.css'}[url.path]
                    mime = {'/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8'}[url.path]
                    return self.reply(200,(ROOT/'test_ui'/file).read_bytes(),mime)
                if url.path.startswith('/preview/'):
                    with app.preview_lock:
                        item = app.previews.pop(url.path.split('/')[-1], None)
                    if item is None or item[0] < time.monotonic():
                        raise ValueError('预览过期')
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(item[1])))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Referrer-Policy', 'no-referrer')
                    self.send_header('Content-Security-Policy', "sandbox allow-scripts allow-downloads; default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
                    self.end_headers()
                    self.wfile.write(item[1])
                    return
                query = parse_qs(url.query)
                if url.path == '/api/status':
                    return self.reply(200,app.snapshot(query['id'][0]))
                if url.path == '/api/download':
                    j = app.jobs[query['id'][0]]
                    path = Path(j['results'][int(query['index'][0])]['path'])
                    if path.suffix != '.json' or not path.resolve().is_relative_to(app.data):
                        raise ValueError('无效的结果文件')
                    return self.reply(200,dumps_result(loads_result(path.read_text(encoding='utf-8'))).encode('utf-8'))
                if url.path == '/api/handoff':
                    job = app.jobs[query['id'][0]]
                    path = Path(job['base'])/'handoff.zip'
                    if not path.is_file():
                        raise ValueError('请先生成交接包')
                    self.send_response(200)
                    self.send_header('Content-Type','application/zip')
                    self.send_header('Content-Length',str(path.stat().st_size))
                    self.send_header('Content-Disposition','attachment; filename="handoff_'+job['id'][:8]+'.zip"')
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    with path.open('rb') as stream:
                        shutil.copyfileobj(stream,self.wfile)
                    return
                self.reply(404,{'error':'未找到'})
            except Exception:
                self.reply(400,{'error':'请求无效或任务不存在，请重新启动页面'})

        def do_POST(self):
            try:
                self.guard(True)
                url = urlparse(self.path)
                length = int(self.headers.get('Content-Length','-1'))
                if url.path == '/api/upload':
                    query = parse_qs(url.query)
                    app.upload(query['id'][0],query['name'][0],self.rfile,length)
                    return self.reply(200,{'ok':True})
                if not 0 <= length <= 16384:
                    raise ValueError('请求过大')
                data = json.loads(self.rfile.read(length))
                if url.path == '/api/preview':
                    return self.reply(200,app.preview(data['id'],data['index'],data.get('page',1),data.get('save') is True))
                if url.path == '/api/create':
                    return self.reply(200,{'id':app.create(data)})
                if url.path == '/api/start':
                    app.start(data['id'])
                    return self.reply(200,{'ok':True})
                if url.path == '/api/export':
                    path = app.export(data['id'])
                    return self.reply(200,{'ok':True,'filename':'handoff_'+data['id'][:8]+'.zip',
                                          'url':'/api/handoff?id='+data['id']})
                if url.path == '/api/open':
                    job = app.jobs[data['id']]
                    if data.get('target') == 'folder':
                        path = Path(job['base'])
                    elif data.get('target') == 'log':
                        path = Path(job['base'])/'run.log'
                    else:
                        path = Path(job['results'][int(data['index'])]['path'])
                        if path.suffix not in {'.json','.html'}:
                            raise ValueError('不支持打开该类型')
                    if not path.resolve().is_relative_to(app.data) or not path.exists():
                        raise ValueError('结果尚未生成')
                    os.startfile(str(path))
                    return self.reply(200,{'ok':True})
                self.reply(404,{'error':'未找到'})
            except Exception as exc:
                self.reply(400,{'error':str(exc) if isinstance(exc,ValueError) else '操作失败，请检查任务状态'})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root',type=Path,default=ROOT.parent/'local_test_data'/'output')
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--no-browser',action='store_true')
    args = parser.parse_args()
    app = App(args.data_root)
    server = ThreadingHTTPServer(('127.0.0.1',args.port),handler_for(app))
    server.daemon_threads = True
    url = f'http://127.0.0.1:{server.server_port}/#{app.token}'
    print('Local test UI:',url,flush=True)
    print('Keep this window open. Ctrl+C stops the server. Data:',app.data,flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.queue.shutdown(wait=True)


if __name__ == '__main__':
    main()
