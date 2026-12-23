"""Managed result replacement and explicit result-only handoff exports."""
from result_json import dumps_result, loads_result
import csv
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import uuid
import zipfile

READY = {'完成', '复用已有结果', '完成（已覆盖上次结果）'}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def inside(path, root):
    path, root = Path(path), Path(root).resolve()
    resolved = path.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError('结果路径超出工作目录')
    for item in (path, *path.parents):
        if item == root:
            break
        if item.is_symlink() or getattr(item, 'is_junction', lambda: False)():
            raise ValueError('结果路径包含链接')
    return resolved


def managed_bundle(path, root):
    path = inside(path, root)
    parts = path.relative_to(Path(root).resolve()).parts
    if not ((len(parts) == 2 and parts[0] == 'ocr_results' and parts[1].startswith('batch_')) or
            (len(parts) == 4 and parts[0] == 'jobs' and parts[2] == 'results')):
        raise ValueError('不是受管理的结果目录')
    return path


def bundle_digest(bundle, root):
    entries=[]
    for path in sorted(Path(bundle).rglob('*')):
        inside(path,root)
        if path.is_file():
            entries.append((path.relative_to(bundle).as_posix(),digest(path)))
    return hashlib.sha256(json.dumps(entries,ensure_ascii=False).encode()).hexdigest()


def json_result(row, root):
    path = inside(row['path'], root)
    if path.suffix != '.json':
        raise ValueError('结果必须为 JSON')
    return path, loads_result(path.read_text(encoding='utf-8'))


def record_file(root, job, rows, source, source_name, program_root):
    """Register every candidate; only replace known successful bundles with identical content/config."""
    root = Path(root).resolve()
    source_hash = digest(source)
    for row in rows:
        row.update(source_name=source_name, source_filename=Path(source).name, source_sha256=source_hash)
        if row.get('path') and Path(row['path']).suffix == '.json':
            row['result_sha256'] = digest(inside(row['path'], root))
    main = next((r for r in rows if r.get('path') and Path(r['path']).suffix == '.json'), None)
    if not main or any(r['status'] not in READY for r in rows):
        return
    path, data = json_result(main, root)
    cam = path.name == 'gerber_extraction.json'
    if cam:
        if data.get('status') != 'needs_review' or not data.get('files') or any(
                r.get('status') != 'needs_review' for r in data['files']):
            raise ValueError('Gerber 结果未通过发布检查')
        if any(r.get('document_id') != source_hash for r in data['files']):
            raise ValueError('Gerber 结果与输入不对应')
        for entry in data['files']:
            geometry = inside(path.parent/entry['geometry_file'], root)
            if not geometry.is_relative_to(path.parent) or not geometry.is_file():
                raise ValueError('缺少 Gerber 几何文件')
        bundle = managed_bundle(path.parent, root)
        config = {'kind':'gerber', 'script':digest(Path(program_root)/'gerber_extract.py'),
                  'parser_version':data.get('parser_version'), 'schema':data.get('schema_version'),
                  'result_json':digest(Path(program_root)/'result_json.py') if (Path(program_root)/'result_json.py').exists() else 'legacy'}
    else:
        if data.get('document_id') != source_hash or not isinstance(data.get('pages'), list):
            raise ValueError('OCR 结果与输入不对应')
        bundle = managed_bundle(path.parent.parent, root)
        config_file = json.loads((bundle/'configuration.json').read_text(encoding='utf-8'))
        suffix = Path(source).suffix.lower()
        field = 'dat_fingerprint' if suffix == '.dat' else 'eml_fingerprint' if suffix == '.eml' else 'xls_fingerprint' if suffix in {'.xls', '.xlsx'} else 'fingerprint' if suffix == '.pdf' else 'image_fingerprint'
        fingerprint = config_file.get(field)
        if not fingerprint:
            raise ValueError('缺少识别配置指纹')
        config = {'kind':'document', 'fingerprint':fingerprint, 'suffix':suffix}
    identity = hashlib.sha256(json.dumps([source_hash,config],sort_keys=True).encode()).hexdigest()
    index_path = root/'result_index.json'
    index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else {'version':1,'entries':{}}
    if index.get('version') != 1:
        raise ValueError('结果索引版本无效')
    prior = index['entries'].get(identity)
    target = bundle
    replaced = False
    if job['options'].get('overwrite') and prior:
        target = managed_bundle(root/prior['bundle'], root)
        previous_result = inside(root/prior['result'], root)
        if not previous_result.is_relative_to(target):
            raise ValueError('旧结果索引路径无效')
        # Missing/edited prior results are not silently overwritten.
        if not previous_result.is_file() or digest(previous_result) != prior['result_sha256']:
            raise ValueError('旧结果缺失或已人工修改，已保留新旧文件，请核对后再处理')
        if prior.get('bundle_sha256') != bundle_digest(target,root):
            raise ValueError('旧结果目录或对照文件已变动，停止覆盖并保留新旧文件')
        if target != bundle:
            for row in rows:
                if row.get('path') and not inside(row['path'], root).is_relative_to(bundle):
                    raise ValueError('结果目录不一致')
            stage = target.with_name('.replace_'+uuid.uuid4().hex)
            backup = target.with_name('.backup_'+uuid.uuid4().hex)
            inside(stage,root);inside(backup,root)
            # Check links before any recursive copy or removal.
            for parent in (target, bundle):
                for item in parent.rglob('*'):
                    inside(item, root)
            state_path = root/'ocr_results/pdf_batch_state.json'
            old_state = state_path.read_bytes() if not cam and state_path.exists() else None
            old_index = index_path.read_bytes() if index_path.exists() else None
            shutil.copytree(bundle,stage)
            try:
                if not cam:
                    summary = stage/'summary.csv'
                    if summary.exists():
                        with summary.open(encoding='utf-8-sig',newline='') as stream:
                            reader=csv.DictReader(stream); columns=reader.fieldnames; records=list(reader)
                        for row in records:
                            if row.get('result'):
                                located=inside(root/'ocr_results'/row['result'],root)
                                if located.is_relative_to(bundle):
                                    row['result']=str((target/located.relative_to(bundle)).relative_to(root/'ocr_results'))
                        with summary.open('w',encoding='utf-8-sig',newline='') as stream:
                            writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader();writer.writerows(records)
                target.rename(backup)
                stage.rename(target)
                if old_state is not None:
                    state=json.loads(old_state)
                    for entry in state.get('success',{}).values():
                        located=inside(root/'ocr_results'/entry['result'],root)
                        if located.is_relative_to(bundle):
                            entry['result']=str((target/located.relative_to(bundle)).relative_to(root/'ocr_results'))
                    write_json(state_path,state)
                new_path=target/path.relative_to(bundle)
                index['entries'][identity]={'bundle':str(target.relative_to(root)),
                    'result':str(new_path.relative_to(root)), 'result_sha256':digest(new_path),
                    'bundle_sha256':bundle_digest(target,root), 'job_id':job['id']}
                write_json(index_path,index)
            except Exception:
                if backup.exists():
                    if target.exists(): shutil.rmtree(inside(target,root))
                    backup.rename(target)
                if old_state is not None: state_path.write_bytes(old_state)
                if old_index is not None: index_path.write_bytes(old_index)
                if stage.exists(): shutil.rmtree(inside(stage,root))
                raise
            # Commit succeeded. Removing only known generated bundle paths.
            shutil.rmtree(inside(backup,root))
            shutil.rmtree(managed_bundle(bundle,root))
            for row in rows:
                if row.get('path'):
                    row['path']=str(target/Path(row['path']).relative_to(bundle))
                row['status']='完成（已覆盖上次结果）'
            path=target/path.relative_to(bundle)
            replaced=True
    if not replaced:
        index['entries'][identity]={'bundle':str(bundle.relative_to(root)), 'result':str(path.relative_to(root)),
                                   'result_sha256':digest(path), 'bundle_sha256':bundle_digest(bundle,root), 'job_id':job['id']}
        write_json(index_path,index)
    for row in rows:
        row['replacement_key']=identity


def compact_document(data, filename):
    # Build a separate export view. Preserve format-specific fields and warnings.
    result = {k:v for k,v in data.items() if k not in {'parameter_candidates', 'limitations', 'pages'}}
    suffix = Path(filename).suffix.lower()
    result['source_filename'] = filename
    result['pages'] = []
    for page in data['pages']:
        out = {k:v for k,v in page.items() if k not in {'correction', 'segments'}}
        warnings = [w for w in page.get('warnings', []) if w != 'manual_verification_required']
        if warnings:
            out['warnings'] = warnings
        else:
            out.pop('warnings', None)
        out['segments'] = []
        for segment in page.get('segments', []):
            block = {k:v for k,v in segment.items() if k != 'crop_refinement'}
            if suffix in {'.eml', '.xls', '.xlsx', '.dat'}:
                block.pop('confidence', None)
                block.pop('bbox', None)
            elif suffix == '.pdf' and page.get('method') == 'native':
                block.pop('confidence', None)
            refinement = segment.get('crop_refinement')
            if refinement and not refinement.get('human_verified'):
                block['warnings'] = [*block.get('warnings', []), '局部复识别未经人工确认，请核对原文']
                if refinement.get('original_text') not in (None, segment.get('text')):
                    block['original_text'] = refinement['original_text']
            out['segments'].append(block)
        result['pages'].append(out)
    return result


def export_handoff(root, job):
    """Explicit whitelist: result JSON and referenced geometry, never scans an input directory."""
    root=Path(root).resolve()
    if job['status'] in {'待上传','排队中','处理中'}:
        raise ValueError('请等待任务结束后再导出')
    destination=inside(Path(job['base'])/'handoff.zip',root)
    temporary=destination.with_name('handoff_'+uuid.uuid4().hex+'.tmp')
    used=set();entries=[]
    try:
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,allowZip64=True) as archive:
            for row in job['results']:
                if row.get('path') and Path(row['path']).suffix == '.html':
                    continue
                entry={'source_name':row.get('source_name',row['label']), 'source_sha256':row.get('source_sha256'),
                       'processing_status':row['status'], 'export_status':'not_exported','result':None}
                entries.append(entry)
                if row['status'] not in READY or not row.get('path'):
                    entry['reason']='失败、未处理或待检查；未打包为正常结果'
                    continue
                path,data=json_result(row,root)
                if not row.get('result_sha256') or digest(path)!=row['result_sha256']:
                    entry['reason']='结果已被覆盖或修改，请从最新任务导出'
                    continue
                cam=path.name=='gerber_extraction.json'
                original=row.get('source_filename',Path(row['label']).name)
                # Names are basenames; prevent reserved/control/path characters in exported filenames.
                original=''.join('_' if c in '<>:"/\\|?*' or ord(c)<32 else c for c in original).rstrip(' .') or 'result'
                original=original[:120]
                base=('gerber/' if cam else 'documents/')+original
                candidate=base; counter=1
                while candidate.casefold() in used:
                    candidate=base+'__'+(row.get('source_sha256') or 'duplicate')[:8]+('_'+str(counter) if counter>1 else '')
                    counter+=1
                used.add(candidate.casefold())
                arcname=candidate+'/'+original+'.json' if cam else candidate+'.json'
                geometry=[]
                if cam:
                    for item in data.get('files',[]):
                        relative=item.get('geometry_file')
                        if not relative:continue
                        rel=PurePosixPath(relative.replace('\\','/'))
                        if rel.is_absolute() or '..' in rel.parts or ':' in relative or rel.suffix!='.json' or not rel.parts or rel.parts[0]!='geometry':
                            raise ValueError('Gerber 几何引用不安全')
                        actual=inside(path.parent/Path(*rel.parts),root)
                        if not actual.is_relative_to(path.parent):raise ValueError('Gerber 几何引用超出结果目录')
                        geometry.append((actual,candidate+'/'+rel.as_posix()))
                    # Check all referenced data before adding an entry.
                    for actual,_ in geometry:
                        if not actual.is_file():raise ValueError('Gerber 几何文件缺失，交接包未生成')
                serialized=dumps_result(data if cam else compact_document(
                    data, row.get('source_filename') or original))
                archive.writestr(arcname,serialized)
                for actual,name in geometry:
                    archive.writestr(name,dumps_result(loads_result(actual.read_text(encoding='utf-8'))))
                entry.update(export_status='exported', result=arcname, schema_version=data.get('schema_version'),
                             result_sha256=hashlib.sha256(serialized.encode('utf-8')).hexdigest())
            manifest={'schema_version':'handoff-1.0','job_id':job['id'], 'entries':entries,
                      'note':'文档为精简版，图形保留必要几何数据。仅含识别/解析结果，未经工程审核。原始资料、对照图片、HTML及运行日志未打包。'}
            archive.writestr('manifest.json',dumps_result(manifest))
            archive.writestr('README.txt','先读取 manifest.json 中的交接条目，仅使用打包状态为已打包的结果路径。所有结果采用中文字段规范1.0；documents 是文档结果，gerber 是图形结果及相对引用的 geometry。\n文档不含候选参数、校正过程及详细复识别数据。请结合原文核对表格对应关系、勾选项及公差。邮件页码表示正文分段，DAT 页码表示逻辑分组，表格按工作表分页。\n失败和未处理文件仅列在清单，不能视为审核通过。\n结果仍含客户敏感信息，仅通过获准渠道交接。')
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination
