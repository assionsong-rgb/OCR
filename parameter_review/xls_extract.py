"""Read local legacy XLS cells into the extraction page/segment contract."""
from result_json import dumps_result, loads_result
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys


def extract_xls(source, output):
    if source.suffix.lower() == '.xlsx':
        from xlsx_extract import extract_xlsx
        return extract_xlsx(source, output)
    import xlrd
    source_bytes = source.read_bytes()
    workbook = xlrd.open_workbook(file_contents=source_bytes, formatting_info=True,
                                 on_demand=True, logfile=io.StringIO())
    pages = []
    try:
        for index in range(workbook.nsheets):
            sheet = workbook.sheet_by_index(index)
            segments = []
            for row in range(sheet.nrows):
                for column in range(sheet.row_len(row)):
                    cell = sheet.cell(row, column)
                    if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK}:
                        continue
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            text = xlrd.xldate_as_datetime(value, workbook.datemode).isoformat()
                        except (ValueError, OverflowError):
                            text = str(value)
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        text = 'TRUE' if value else 'FALSE'
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        text = xlrd.error_text_from_code.get(value, '#UNKNOWN_ERROR')
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        text = str(int(value)) if value == int(value) else str(value)
                    else:
                        text = str(value)
                    if not text.strip():
                        continue
                    number_format = workbook.format_map[workbook.xf_list[cell.xf_index].format_key].format_str
                    segments.append({
                        'id': len(segments), 'text': text, 'confidence': None,
                        'bbox': [column, row, column + 1, row + 1],
                        'cell': xlrd.cellname(row, column), 'row': row + 1, 'column': column + 1,
                        'cell_type': cell.ctype, 'raw_value': value, 'number_format': number_format,
                    })
            pages.append({
                'page': index + 1, 'sheet_name': sheet.name,
                'width': sheet.ncols, 'height': sheet.nrows,
                'method': 'native', 'coordinate_system': 'worksheet_cells_top_left',
                'sheet_visibility': sheet.visibility,
                'merged_ranges': [list(bounds) for bounds in sheet.merged_cells],
                'merged_range_order': 'row_start,row_end_exclusive,column_start,column_end_exclusive;zero_based',
                'warnings': ['manual_verification_required', 'cached_formula_values_not_recalculated',
                             'embedded_images_not_processed', 'display_number_format_not_applied'],
                'segments': segments,
            })
    finally:
        workbook.release_resources()
    result = {'schema_version': 'xls-extraction-0.1',
              'document_id': hashlib.sha256(source_bytes).hexdigest(),
              'status': 'needs_review', 'pages': pages, 'parameter_candidates': [],
              'limitations': ['Worksheets represented as pages, not printed pages',
                              'Cached formula values only; exact formatted display may differ',
                              'Embedded pictures, macros and controls are not extracted']}
    output.mkdir(parents=True, exist_ok=False)
    (output / 'extraction.json').write_text(dumps_result(result), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    # Shared batch arguments. Cell extraction does not need models.
    parser.add_argument('--model-root')
    parser.add_argument('--mode')
    parser.add_argument('--dpi')
    parser.add_argument('--device')
    args = parser.parse_args()
    from pdf_extract import block_python_network
    block_python_network()
    try:
        result = extract_xls(args.input, args.output)
    except Exception as exc:
        print('XLS extraction failed:', type(exc).__name__, '(inspect locally)', file=sys.stderr)
        return 1
    print('Completed:', len(result['pages']), 'worksheets')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
