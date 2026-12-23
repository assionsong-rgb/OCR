"""Offline Gerber/Excellon inventory and geometry extraction (not engineering approval)."""
from result_json import dumps_result, loads_result
import argparse
from collections import Counter
from dataclasses import fields, is_dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import warnings
import zipfile

MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024
MAX_FILES = 5000


def block_network():
    def audit(event, args):
        if event in {'socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'socket.sendmsg'}:
            raise RuntimeError('Network disabled during extraction')
    sys.addaudithook(audit)


def encode(value):
    """Preserve structured parser values, including per-object/aperture original units."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [encode(v) for v in value]
    if type(value).__name__ == 'Region':
        return {'type': 'Region', 'outline': encode(value.outline),
                'arc_centers': encode(value.arc_centers), 'unit': str(value.unit),
                'polarity_dark': value.polarity_dark}
    if is_dataclass(value):
        return {'type': type(value).__name__, **{f.name: encode(getattr(value, f.name))
                for f in fields(value) if not f.name.startswith('_')}}
    return str(value)


def read_sources(source):
    """Never extract archive paths to disk. Reject unsafe, nested or oversized archives."""
    total = 0
    if source.suffix.lower() == '.zip':
        with zipfile.ZipFile(source) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES:
                raise ValueError('too_many_archive_members')
            for item in entries:
                name = item.filename.replace('\\', '/')
                path = PurePosixPath(name)
                if path.is_absolute() or '..' in path.parts or ':' in name:
                    raise ValueError('unsafe_archive_path')
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('archive_symlink_rejected')
                total += item.file_size
                if item.file_size > MAX_FILE or total > MAX_TOTAL:
                    raise ValueError('archive_size_limit')
                if item.flag_bits & 1:
                    raise ValueError('encrypted_archive_unsupported')
            for item in entries:
                if not item.is_dir():
                    yield item.filename, archive.read(item)
    else:
        paths = sorted(source.rglob('*')) if source.is_dir() else [source]
        count = 0
        for path in paths:
            if path.is_symlink():
                raise ValueError('symlink_rejected')
            if not path.is_file():
                continue
            count += 1
            total += path.stat().st_size
            if count > MAX_FILES or total > MAX_TOTAL or path.stat().st_size > MAX_FILE:
                raise ValueError('input_size_limit')
            yield str(path.relative_to(source)) if source.is_dir() else path.name, path.read_bytes()


def detect(data, name):
    head = data[:65536].decode('ascii', errors='ignore')
    if re.search(r'%\s*(?:FS|MO|AD|TF)', head):
        return 'gerber'
    if re.search(r'(?m)^\s*M48\b', head):
        return 'excellon'
    if name.lower().endswith(('.zip', '.rar', '.7z', '.tgz', '.gz', '.tar')):
        return 'unsupported_archive'
    if name.lower().endswith(('.gbr', '.ger', '.gtl', '.gbl', '.gts', '.gbs', '.gto', '.gbo', '.gko', '.drl', '.xln')):
        return 'unrecognized_cam'
    return 'other'


def parse_file(name, data, kind):
    from gerbonara import GerberFile, ExcellonFile
    from gerbonara.utils import MM
    from gerbonara.apertures import CircleAperture
    digest = hashlib.sha256(data).hexdigest()
    # Do not silently replace undecodable input. Includes and external settings are disabled.
    text = data.decode('utf-8-sig')
    if kind == 'gerber' and re.search(r'%\s*IF', text):
        raise ValueError('gerber_include_rejected')
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter('always')
        layer = (GerberFile if kind == 'gerber' else ExcellonFile).from_string(text)
        settings = layer.import_settings
        if not settings or settings.unit is None:
            raise ValueError('missing_explicit_units')
        bbox = layer.bounding_box(unit=MM)
        counts = Counter(type(obj).__name__ for obj in layer.objects)
        diameters, widths = Counter(), Counter()
        for obj in layer.objects:
            aperture = getattr(obj, 'aperture', None)
            if aperture is None:
                continue
            if kind == 'excellon':
                diameter = aperture.unit.convert_to(MM, aperture.diameter)
                diameters[(round(diameter, 9), type(obj).__name__)] += 1
            elif isinstance(aperture, CircleAperture) and type(obj).__name__ in {'Line', 'Arc'}:
                width = aperture.unit.convert_to(MM, aperture.diameter)
                widths[round(width, 9)] += 1
        objects = [{'object_id': i, 'data': encode(obj)} for i, obj in enumerate(layer.objects)]
    source = {'document_id': digest, 'file': name}
    candidates = []
    if bbox:
        (x0, y0), (x1, y1) = bbox
        for field, value in [('graphic_extent_width', x1-x0), ('graphic_extent_height', y1-y0)]:
            candidates.append({'field': field, 'raw_value': value, 'unit': 'mm',
                'status': 'needs_review', 'confidence': None, 'source': source,
                'issues': ['not_board_dimensions', 'bounds_include_clear_objects_and_aperture_extent']})
    return {'document_id': digest, 'source_file': name, 'format': kind,
        'status': 'needs_review' if layer.objects else 'empty',
        'object_count': len(objects),
        'diagnostic': None if objects else {
            'code': 'no_parsed_graphic_objects',
            'message': '解析器未产出图形对象。这不等于原文件已确认没有内容。',
            'possible_causes': ['原文件是空图层或仅包含头部、属性及工具定义',
                                '文件格式、指令或配套信息未被当前解析器完整支持'],
            'next_action': '在本地 Gerber 查看器中打开 source_file，并检查本记录的 parser_warnings；若可见图形，则此结果不可用于参数审核。'},
        'source_unit': str(settings.unit), 'file_attributes': encode(getattr(layer, 'file_attrs', {})),
        'graphic_bounds_mm': bbox, 'object_counts': dict(counts),
        'circular_stroke_widths_mm': [{'width': w, 'operations': n} for w, n in sorted(widths.items())],
        'drill_tools_mm': [{'diameter': d, 'operation_type': t, 'operations': n}
                          for (d, t), n in sorted(diameters.items())],
        'parser_warnings': [str(w.message) for w in captured],
        'parameter_candidates': candidates, 'objects': objects}


def extract(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.exists():
        raise ValueError('input_not_found')
    if source.is_dir() and (output == source or source in output.parents):
        raise ValueError('output_must_be_outside_input')
    if output.exists():
        raise ValueError('output_already_exists_choose_new_directory')
    import gerbonara  # fail before writing if dependency is absent
    from importlib.metadata import version
    records, skipped = [], []
    for name, data in read_sources(source):
        kind = detect(data, name)
        if kind == 'other':
            skipped.append({'file': name, 'status': 'not_cam_use_document_pipeline'})
            continue
        if kind in {'unsupported_archive', 'unrecognized_cam'}:
            records.append({'source_file': name, 'status': 'unsupported', 'format': kind})
            continue
        try:
            records.append(parse_file(name, data, kind))
        except Exception as exc:
            records.append({'source_file': name, 'document_id': hashlib.sha256(data).hexdigest(),
                            'status': 'failed', 'error_type': type(exc).__name__,
                            'error': str(exc)})
    successful = [r for r in records if r['status'] == 'needs_review']
    problems = [r for r in records if r['status'] != 'needs_review']
    result = {'schema_version': 'gerber-extraction-0.1', 'parser': 'gerbonara',
        'parser_version': version('gerbonara'),
        'status': 'partial' if successful and problems else 'needs_review' if successful else 'failed',
        'files': records, 'skipped_files': skipped,
        'parameter_candidates': [c for r in successful for c in r['parameter_candidates']],
        'limitations': ['No layer roles inferred from filenames',
            'Graphic extent is not verified board size; clear/dark geometry not boolean-composited',
            'Stroke widths are drawing operations, not minimum finished copper trace widths',
            'Drill operations are not deduplicated physical hole counts; routes are separate operations',
            'Object coordinates and aperture dimensions retain their individual source units',
            'No board thickness, material, copper thickness, clearance or stackup inference',
            'No engineering approval; B must support this schema separately from OCR pages',
            'Nested archives/RAR/7z/tar and external drill settings are not processed']}
    output.mkdir(parents=True, exist_ok=False)
    # Write detailed geometry separately so B need not load all coordinates for checklist generation.
    details = output / 'geometry'
    details.mkdir()
    for index, record in enumerate(records):
        objects = record.pop('objects', None)
        if objects is not None:
            relative = f'geometry/{index:04d}.json'
            geometry = {key: record[key] for key in ('document_id', 'source_file', 'format',
                        'status', 'source_unit', 'object_count', 'diagnostic', 'parser_warnings')}
            geometry['objects'] = objects
            (output / relative).write_text(dumps_result(geometry), encoding='utf-8')
            record['geometry_file'] = relative
    (output / 'gerber_extraction.json').write_text(dumps_result(result), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Gerber/drill file, directory or ZIP')
    parser.add_argument('--output', type=Path, required=True, help='New output directory outside input')
    args = parser.parse_args()
    block_network()
    try:
        result = extract(args.input, args.output)
    except Exception as exc:
        print('Extraction failed:', type(exc).__name__, '(check paths/dependency/archive locally)', file=sys.stderr)
        return 1
    print('CAM files:', len(result['files']), 'Status:', result['status'])
    return 0 if result['status'] == 'needs_review' else 2


if __name__ == '__main__':
    raise SystemExit(main())
