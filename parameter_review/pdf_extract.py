"""Local PDF ingestion. Outputs unconfirmed candidates, never engineering approval."""
from result_json import dumps_result, loads_result
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unicodedata


def block_python_network():
    def audit(event, args):
        if event in {'socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'socket.sendmsg'}:
            raise RuntimeError('Python network access blocked')
    sys.addaudithook(audit)


RULES = [
    ('board_thickness', r'(?:板厚|board\s+thickness)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(mm|mil|毫米)\b'),
    ('layer_count', r'(?:层数|層數|layer\s+count|copper\s+layers)\s*[:：=]?\s*(\d+)(?![\d.])\s*(layers?|层|層)?'),
    ('copper_thickness', r'(?:铜厚|銅厚|copper\s+thickness)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(μm|um|mm|oz/ft2)\b'),
    ('impedance', r'(?:阻抗|impedance)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(Ω|ohms?|欧姆|欧)\b'),
]


def candidates_for(segments, document_id, page):
    candidates = []
    for segment in segments:
        text = unicodedata.normalize('NFKC', segment['text'])
        for field, pattern in RULES:
            for match in re.finditer(pattern, text, re.I):
                candidates.append({
                    'field': field, 'raw_value': match[1],
                    'unit': (match[2] or 'count') if field == 'layer_count' else match[2],
                    'raw_text': segment['text'], 'scope': None,
                    'confidence': segment['confidence'], 'status': 'needs_review',
                    'issues': ['scope_not_assigned', 'context_and_tolerance_not_parsed'],
                    'source': {'document_id': document_id, 'page': page,
                               'segment_id': segment['id'], 'bbox': segment['bbox'],
                               'locator': f'page:{page}/segment:{segment["id"]}'},
                })
    return candidates


class LocalOCR:
    def __init__(self, root, device, crop_refine=True):
        from ocr_smoke_test import native_model_path
        names = ['PP-OCRv6_medium_det', 'PP-OCRv6_medium_rec']
        paths = []
        for name in names:
            source = root / (name + '_infer')
            for filename in ['inference.yml', 'inference.json', 'inference.pdiparams']:
                if not (source / filename).is_file():
                    raise ValueError('Local model is incomplete')
            paths.append(native_model_path(source))
        os.environ['PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK'] = 'True'
        os.environ['HF_HUB_OFFLINE'] = '1'
        from paddleocr import PaddleOCR
        self.crop_refine = crop_refine
        self.recognition_path = paths[1]
        self.device = device
        self.recognizer = None
        self.engine = PaddleOCR(
            text_detection_model_name=names[0], text_detection_model_dir=str(paths[0]),
            text_recognition_model_name=names[1], text_recognition_model_dir=str(paths[1]),
            use_doc_orientation_classify=False, use_doc_unwarping=False,
            use_textline_orientation=False, device=device,
            text_recognition_batch_size=2, text_det_limit_side_len=2400,
            text_det_limit_type='max')

    def detect(self, image):
        import numpy as np
        # Paddle expects BGR; PDFium/Pillow supplies RGB.
        result = next(iter(self.engine.predict(np.asarray(image.convert('RGB'))[:, :, ::-1].copy())))
        payload = result.json
        if isinstance(payload, str):
            payload = json.loads(payload)
        data = payload.get('res', payload)
        polygons = data.get('rec_polys', data.get('dt_polys', []))
        segments = []
        for i, (text, score, poly) in enumerate(zip(data['rec_texts'], data['rec_scores'], polygons)):
            xs, ys = zip(*poly)
            segments.append({'id': i, 'text': text, 'confidence': float(score),
                             'bbox': [min(xs), min(ys), max(xs), max(ys)]})
        return segments

    def recognize_line(self, image):
        import numpy as np
        if self.recognizer is None:
            from paddleocr import TextRecognition
            self.recognizer = TextRecognition(model_name='PP-OCRv6_medium_rec',
                model_dir=str(self.recognition_path), device=self.device)
        array = np.asarray(image.convert('RGB'))[:, :, ::-1].copy()
        result = next(iter(self.recognizer.predict(input=array, batch_size=1)))
        payload = result.json
        if isinstance(payload, str):
            payload = json.loads(payload)
        data = payload.get('res', payload)
        return data['rec_text'], data['rec_score']

    def refine(self, image, segments):
        if not self.crop_refine:
            return segments
        from crop_recognition import refine_segments
        return refine_segments(image, segments, self.recognize_line)

    def __call__(self, image):
        return self.refine(image, self.detect(image))


def extract_pdf(source, output, mode='auto', dpi=200, model_root=None, device='gpu:0', ocr=None, crop_refine=True):
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    if not 72 <= dpi <= 300:
        raise ValueError('DPI must be 72..300')
    # Refuse overwrites; all files here can contain confidential customer content.
    output.mkdir(parents=True, exist_ok=False)
    doc_id = hashlib.sha256(source.read_bytes()).hexdigest()
    pages, candidates = [], []
    with pdfium.PdfDocument(str(source)) as doc:
        for index in range(len(doc)):
            with closing(doc[index]) as page:
                width, height = page.get_size()
                with closing(page.get_textpage()) as tp:
                    text = tp.get_text_bounded()
                    has_images = any(obj.type == raw.FPDF_PAGEOBJ_IMAGE for obj in page.get_objects())
                    use_ocr = mode == 'ocr' or (mode == 'auto' and (has_images or not text.strip() or '\ufffd' in text))
                    segments = []
                    if not use_ocr:
                        for i in range(tp.count_rects()):
                            left, bottom, right, top = tp.get_rect(i)
                            value = tp.get_text_bounded(left, bottom, right, top).strip()
                            if value:
                                segments.append({'id': i, 'text': value, 'confidence': None,
                                                 'bbox': [left, height-top, right, height-bottom]})
                if use_ocr:
                    scale = dpi / 72
                    if width * height * scale * scale > 40_000_000:
                        raise ValueError('Page exceeds 40 million rendered pixels; lower DPI')
                    if ocr is None:
                        if model_root is None:
                            raise ValueError('OCR page requires --model-root')
                        ocr = LocalOCR(model_root, device, crop_refine=crop_refine)
                    bitmap = page.render(scale=scale)
                    try:
                        image = bitmap.to_pil().convert('RGB')
                        segments = ocr(image)
                        for segment in segments:
                            segment['bbox'] = [v/scale for v in segment['bbox']]
                            from crop_recognition import map_refinement_coordinates
                            map_refinement_coordinates(segment, lambda box:[v/scale for v in box],
                                                       'page_points_top_left')
                    finally:
                        bitmap.close()
                record = {'page': index+1, 'width': width, 'height': height,
                          'method': 'ocr' if use_ocr else 'native',
                          'coordinate_system': 'page_points_top_left',
                          'warnings': ['manual_verification_required', 'checkboxes_not_interpreted'],
                          'segments': segments}
                if page.get_rotation():
                    record['warnings'].append('rotated_page_verify_coordinates')
                pages.append(record)
                candidates.extend(candidates_for(segments, doc_id, index+1))
    result = {'schema_version': 'pdf-extraction-0.1', 'document_id': doc_id,
              'status': 'needs_review', 'pages': pages, 'parameter_candidates': candidates,
              'limitations': ['No table cell association or cross-page matching',
                              'No inferred scope, tolerances, checkbox state or missing-field conclusions',
                              'Candidate JSON is not review_engine input; scope must be assigned first']}
    (output / 'extraction.json').write_text(dumps_result(result), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New, non-existing directory')
    parser.add_argument('--model-root', type=Path)
    parser.add_argument('--mode', choices=['auto', 'native', 'ocr'], default='auto')
    parser.add_argument('--dpi', type=int, default=200)
    parser.add_argument('--device', choices=['gpu:0', 'cpu'], default='gpu:0')
    parser.add_argument('--no-crop-refine', action='store_true')
    args = parser.parse_args()
    block_python_network()
    try:
        result = extract_pdf(args.input, args.output, args.mode, args.dpi, args.model_root, args.device,
                             crop_refine=not args.no_crop_refine)
    except Exception as exc:
        # No exception message / OCR text / customer filename printed by this entry point.
        print('Extraction failed:', type(exc).__name__, '(inspect environment locally)', file=sys.stderr)
        return 1
    print(f'Completed: {len(result["pages"])} pages, {len(result["parameter_candidates"])} unconfirmed candidates')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
