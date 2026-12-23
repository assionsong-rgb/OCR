"""Local XLSX cell extraction. Never evaluates formulas or follows external links."""
import hashlib
import io
from datetime import date, datetime, time, timedelta
from pathlib import Path
from result_json import dumps_result


def extract_xlsx(source, output):
    import openpyxl
    data = Path(source).read_bytes()
    formulas = openpyxl.load_workbook(io.BytesIO(data), data_only=False, keep_links=False)
    try:
        cached = openpyxl.load_workbook(io.BytesIO(data), data_only=True, keep_links=False)
        try:
            pages = []
            for index, sheet in enumerate(formulas.worksheets):
                segments = []
                # Sparse traversal avoids expanding worksheets padded by formatting.
                for cell in sorted(sheet._cells.values(), key=lambda c: (c.row, c.column)):
                    if cell.value is None:
                        continue
                    formula = cell.data_type == 'f'
                    value = cached[sheet.title][cell.coordinate].value if formula else cell.value
                    if isinstance(value, (datetime, date, time)):
                        value = value.isoformat()
                    elif isinstance(value, timedelta):
                        value = str(value)
                    if value is not None and not isinstance(value, (str, int, float, bool)):
                        value = str(value)
                    text = '' if value is None else ('TRUE' if value else 'FALSE') if isinstance(value, bool) else str(value)
                    segment = {'id': len(segments), 'text': text, 'confidence': None,
                               'bbox': [cell.column-1, cell.row-1, cell.column, cell.row],
                               'cell': cell.coordinate, 'row': cell.row, 'column': cell.column,
                               'cell_type': cell.data_type, 'raw_value': value,
                               'number_format': cell.number_format}
                    if formula:
                        segment['formula'] = cell.value if isinstance(cell.value, str) else getattr(cell.value, 'text', '')
                        segment['warnings'] = ['公式未重新计算；采用文件内缓存值。' if value is not None else '公式没有缓存值，需在本地表格软件中计算并保存后重测。']
                    segments.append(segment)
                pages.append({'page': index+1, 'sheet_name': sheet.title,
                              'width': sheet.max_column, 'height': sheet.max_row,
                              'method': 'native', 'coordinate_system': 'worksheet_cells_top_left',
                              'sheet_visibility': {'visible': 0, 'hidden': 1, 'veryHidden': 2}[sheet.sheet_state],
                              'merged_ranges': [[r.min_row-1, r.max_row, r.min_col-1, r.max_col] for r in sheet.merged_cells.ranges],
                              'merged_range_order': 'row_start,row_end_exclusive,column_start,column_end_exclusive;zero_based',
                              'warnings': ['manual_verification_required', 'cached_formula_values_not_recalculated',
                                           'embedded_images_not_processed', 'display_number_format_not_applied'],
                              'segments': segments})
        finally:
            cached.close()
    finally:
        formulas.close()
    result = {'schema_version': 'xlsx-extraction-0.1', 'document_id': hashlib.sha256(data).hexdigest(),
              'status': 'needs_review', 'pages': pages, 'parameter_candidates': [],
              'limitations': ['按工作表和单元格提取，包含隐藏工作表；不按打印页分页。',
                              '不执行公式，不访问外部链接；缺失的公式缓存值不会当作计算结果。',
                              '保留数字格式但不还原显示效果；嵌入图片、图表和控件不识别。']}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    (output / 'extraction.json').write_text(dumps_result(result), encoding='utf-8')
    return result
