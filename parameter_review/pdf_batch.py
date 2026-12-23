"""Incremental local PDF/JPG/JPEG/PNG tests; fingerprints, no uploads."""
from result_json import dumps_result, loads_result
import argparse
import csv
from datetime import datetime
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import shutil
import sys
import uuid


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(script, model_root, mode, dpi, device, crop_refine=True):
    files = {'extractor': digest(script), 'result_json': digest(Path(__file__).with_name('result_json.py'))}
    helper = script.with_name('ocr_smoke_test.py')
    if helper.exists():
        files['model_loader'] = digest(helper)
    if mode != 'native':
        for name in ['crop_recognition.py','symbol_review.py']:
            helper = script.with_name(name)
            if helper.exists():
                files[name] = digest(helper)
        if model_root is None:
            raise ValueError('--model-root is required for auto/ocr mode')
        for name in ['PP-OCRv6_medium_det_infer', 'PP-OCRv6_medium_rec_infer']:
            for filename in ['inference.yml', 'inference.json', 'inference.pdiparams']:
                files[name + '/' + filename] = digest(model_root / name / filename)
    packages = {}
    for package in ['pypdfium2', 'paddleocr', 'paddlex', 'paddlepaddle-gpu', 'paddlepaddle', 'numpy', 'Pillow']:
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = None
    config = {'mode': mode, 'dpi': dpi, 'device': device,
              'python': sys.version, 'files': files, 'packages': packages}
    if mode != 'native':
        import cv2
        config['crop_refine'] = crop_refine
        config['opencv_version'] = cv2.__version__
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest(), config


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def valid_result(entry, root):
    try:
        path = (root / entry['result']).resolve()
        if not path.is_relative_to(root.resolve()):
            return False
        return digest(path) == entry['result_sha256']
    except (OSError, KeyError, TypeError):
        return False


def run_batch(input_dir, output_root, script, model_root=None, mode='auto', dpi=200,
              device='gpu:0', retest_all=False, recursive=False, timeout=1800,
              runner=subprocess.run, auto_correct=True, crop_refine=True):
    if not input_dir.is_dir() or not 72 <= dpi <= 300 or timeout <= 0:
        raise ValueError('Invalid input directory, DPI or timeout')
    paths = input_dir.rglob('*') if recursive else input_dir.iterdir()
    files = sorted((p for p in paths if p.is_file() and p.suffix.lower() in {'.pdf', '.jpg', '.jpeg', '.png', '.xls', '.xlsx', '.eml', '.dat'}), key=lambda p: str(p).casefold())
    config_id, config = (None, None)
    if any(p.suffix.lower() == '.pdf' for p in files):
        config_id, config = fingerprint(script, model_root, mode, dpi, device, crop_refine)
    image_script = script.with_name('image_extract.py')
    image_config_id, image_config = None, None
    if any(p.suffix.lower() in {'.jpg', '.jpeg', '.png'} for p in files):
        _, image_config = fingerprint(image_script, model_root, 'ocr', 200, device, crop_refine)
        image_config['files']['shared_pdf_ocr'] = digest(script)
        correction_script = script.with_name('image_correction.py')
        if correction_script.exists():
            image_config['files']['image_correction'] = digest(correction_script)
        image_config['auto_correct'] = auto_correct
        import cv2
        image_config['opencv_version'] = cv2.__version__
        image_config_id = hashlib.sha256(json.dumps(image_config, sort_keys=True).encode()).hexdigest()
    xls_script = script.with_name('xls_extract.py')
    xls_config_id, xls_config = None, None
    if any(p.suffix.lower() in {'.xls', '.xlsx'} for p in files):
        xls_config = {'extractor': digest(xls_script), 'result_json': digest(Path(__file__).with_name('result_json.py')), 'xlrd': importlib.metadata.version('xlrd'), 'openpyxl': importlib.metadata.version('openpyxl'), 'xlsx_extractor': digest(script.with_name('xlsx_extract.py')),
                      'python': sys.version}
        xls_config_id = hashlib.sha256(json.dumps(xls_config, sort_keys=True).encode()).hexdigest()
    eml_script = script.with_name('eml_extract.py')
    eml_config_id, eml_config = None, None
    if any(p.suffix.lower() == '.eml' for p in files):
        eml_config = {'extractor': digest(eml_script), 'result_json': digest(Path(__file__).with_name('result_json.py')), 'python': sys.version}
        eml_config_id = hashlib.sha256(json.dumps(eml_config, sort_keys=True).encode()).hexdigest()
    dat_script = script.with_name('dat_extract.py')
    dat_config_id, dat_config = None, None
    if any(p.suffix.lower() == '.dat' for p in files):
        dat_config = {'extractor': digest(dat_script), 'result_json': digest(Path(__file__).with_name('result_json.py')), 'detector': digest(script.with_name('gerber_extract.py')), 'python': sys.version}
        dat_config_id = hashlib.sha256(json.dumps(dat_config, sort_keys=True).encode()).hexdigest()
    folder_names = {}
    used_names = set()
    for source in files:
        name = source.stem
        if name.casefold() in used_names:
            name = source.stem + '__' + source.suffix[1:].lower()
        base = name
        number = 2
        while name.casefold() in used_names:
            name = base + '__' + str(number)
            number += 1
        used_names.add(name.casefold())
        folder_names[source] = name
    if output_root.resolve().is_relative_to(input_dir.resolve()):
        raise ValueError('Output directory must not be inside input directory')
    output_root.mkdir(parents=True, exist_ok=True)
    lock = output_root / '.pdf_batch.lock'
    # One writer per output root. Abruptly killed runs may leave a lock; never auto-delete it.
    with lock.open('x', encoding='utf-8') as handle:
        handle.write(str(__import__('os').getpid()))
    try:
        state_path = output_root / 'pdf_batch_state.json'
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {'version': 1, 'success': {}}
        if state.get('version') != 1 or not isinstance(state.get('success'), dict):
            raise ValueError('Unsupported or invalid state file')
        batch = output_root / ('batch_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8])
        batch.mkdir()
        write_json(batch / 'configuration.json', {'fingerprint': config_id, 'settings': config,
                   'image_fingerprint': image_config_id, 'image_settings': image_config,
                   'xls_fingerprint': xls_config_id, 'xls_settings': xls_config, 'eml_fingerprint': eml_config_id, 'eml_settings': eml_config, 'dat_fingerprint': dat_config_id, 'dat_settings': dat_config})
        rows = []
        with (batch / 'summary.csv').open('w', newline='', encoding='utf-8-sig') as stream:
            columns = ['id', 'source', 'sha256', 'status', 'result', 'error_type']
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            for index, source in enumerate(files, 1):
                is_pdf = source.suffix.lower() == '.pdf'
                is_xls = source.suffix.lower() in {'.xls', '.xlsx'}
                is_eml = source.suffix.lower() == '.eml'
                is_dat = source.suffix.lower() == '.dat'
                row = {'id': folder_names[source], 'source': str(source.relative_to(input_dir)),
                       'sha256': '', 'status': 'Failed', 'result': '', 'error_type': ''}
                key = None
                try:
                    source_hash = digest(source)
                    row['sha256'] = source_hash
                    key = source_hash + ':' + (dat_config_id if is_dat else eml_config_id if is_eml else xls_config_id if is_xls else config_id if is_pdf else image_config_id)
                    cached = state['success'].get(key)
                    destination = batch / row['id']
                    if not retest_all and cached and valid_result(cached, output_root):
                        destination.mkdir()
                        result_path = destination / 'extraction.json'
                        result_path.write_text(dumps_result(loads_result((output_root / cached['result']).read_text(encoding='utf-8'))), encoding='utf-8')
                        relative = str(result_path.relative_to(output_root))
                        row.update(status='Skipped', result=relative)
                    else:
                        extractor = dat_script if is_dat else eml_script if is_eml else xls_script if is_xls else script if is_pdf else image_script
                        command = [sys.executable, str(extractor), '--input', str(source), '--output', str(destination),
                                   '--mode', mode, '--dpi', str(dpi), '--device', device]
                        if model_root is not None:
                            command += ['--model-root', str(model_root)]
                        if not is_pdf and not is_xls and not is_eml and not is_dat and not auto_correct:
                            command += ['--no-auto-correct']
                        if not is_xls and not is_eml and not is_dat and not crop_refine:
                            command += ['--no-crop-refine']
                        completed = runner(command, timeout=timeout, check=False)
                        if completed.returncode:
                            raise RuntimeError('Child process failed')
                        if digest(source) != source_hash:
                            raise RuntimeError('Source changed during extraction')
                        result_path = destination / 'extraction.json'
                        result = loads_result(result_path.read_text(encoding='utf-8'))
                        if result.get('document_id') != source_hash or not isinstance(result.get('pages'), list):
                            raise ValueError('Invalid extraction output')
                        relative = str(result_path.relative_to(output_root))
                        state['success'][key] = {'result': relative, 'result_sha256': digest(result_path)}
                        row.update(status='Success', result=relative)
                except Exception as exc:
                    row['error_type'] = type(exc).__name__
                    if key is not None:
                        state['success'].pop(key, None)
                write_json(state_path, state)
                writer.writerow(row)
                stream.flush()
                rows.append(row)
                print(f'{index}/{len(files)} {row["id"]}: {row["status"]}', flush=True)
        return batch, rows
    finally:
        lock.unlink()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input-dir', type=Path, required=True)
    p.add_argument('--output-root', type=Path, required=True)
    p.add_argument('--model-root', type=Path)
    p.add_argument('--mode', choices=['auto', 'native', 'ocr'], default='auto')
    p.add_argument('--dpi', type=int, default=200)
    p.add_argument('--device', choices=['gpu:0', 'cpu'], default='gpu:0')
    p.add_argument('--retest-all', action='store_true')
    p.add_argument('--recursive', action='store_true')
    p.add_argument('--no-auto-correct', action='store_true', help='Disable image deskew/orientation correction')
    p.add_argument('--no-crop-refine', action='store_true', help='Disable local symbol crop re-recognition')
    p.add_argument('--timeout', type=int, default=1800, help='Maximum seconds per file')
    a = p.parse_args()
    from pdf_extract import block_python_network
    block_python_network()
    try:
        _, rows = run_batch(a.input_dir.resolve(), a.output_root.resolve(),
                            Path(__file__).with_name('pdf_extract.py'), a.model_root,
                            a.mode, a.dpi, a.device, a.retest_all, a.recursive, a.timeout,
                            auto_correct=not a.no_auto_correct, crop_refine=not a.no_crop_refine)
    except Exception as exc:
        print('Batch failed:', type(exc).__name__, '(check paths, models and lock locally)', file=sys.stderr)
        return 1
    counts = {status: sum(r['status'] == status for r in rows) for status in ['Success', 'Skipped', 'Failed']}
    print(counts)
    return 1 if counts['Failed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
