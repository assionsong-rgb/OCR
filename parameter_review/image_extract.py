"""Local single-image OCR; compatible page/segment structure with PDF extraction."""
from result_json import dumps_result, loads_result
import argparse
import hashlib
import json
from pathlib import Path
import sys

from pdf_extract import LocalOCR, block_python_network


def extract_image(source, output, model_root=None, device='gpu:0', ocr=None, auto_correct=True, crop_refine=True):
    from PIL import Image, ImageOps
    # Read original bytes for the same document fingerprint used by the batch index.
    h = hashlib.sha256()
    with source.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    with Image.open(source) as original:
        if original.format not in {'JPEG', 'PNG'}:
            raise ValueError('Only JPEG and PNG image contents are supported')
        if original.width * original.height > 40_000_000:
            raise ValueError('Image exceeds 40 million pixels')
        if getattr(original, 'n_frames', 1) != 1:
            raise ValueError('Animated/multiple-frame image is not supported')
        # Coordinates refer to the EXIF-upright image, not original encoded orientation.
        image = ImageOps.exif_transpose(original)
        if image.mode in {'RGBA', 'LA'} or 'transparency' in image.info:
            rgba = image.convert('RGBA')
            rgb = Image.new('RGB', rgba.size, 'white')
            rgb.paste(rgba, mask=rgba.getchannel('A'))
            image = rgb
        else:
            image = image.convert('RGB')
        if ocr is None:
            if model_root is None:
                raise ValueError('--model-root is required')
            ocr = LocalOCR(model_root, device, crop_refine=crop_refine)
        output.mkdir(parents=True, exist_ok=False)
        if auto_correct:
            from image_correction import recognize_corrected
            segments, correction = recognize_corrected(image, ocr)
        else:
            segments = ocr(image)
            correction = {'enabled': False}
        result = {
            'schema_version': 'image-extraction-0.1', 'document_id': h.hexdigest(),
            'status': 'needs_review', 'pages': [{
                'page': 1, 'width': image.width, 'height': image.height,
                'method': 'ocr', 'coordinate_system': 'exif_upright_image_pixels_top_left',
                'warnings': ['manual_verification_required', 'checkboxes_not_interpreted'],
                'segments': segments,
                'correction': correction,
            }],
            'parameter_candidates': [],
            'limitations': ['No semantic parameter extraction or table cell association',
                            'Image coordinates are pixels; PDF coordinates are page points'],
        }
    (output / 'extraction.json').write_text(dumps_result(result), encoding='utf-8')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--model-root', type=Path, required=True)
    p.add_argument('--device', choices=['gpu:0', 'cpu'], default='gpu:0')
    # Accepted for batch command compatibility. DPI and native mode only affect PDFs.
    p.add_argument('--mode', choices=['auto', 'native', 'ocr'], default='auto')
    p.add_argument('--dpi', type=int, default=200)
    p.add_argument('--no-auto-correct', action='store_true')
    p.add_argument('--no-crop-refine', action='store_true')
    a = p.parse_args()
    block_python_network()
    try:
        r = extract_image(a.input, a.output, a.model_root, a.device, auto_correct=not a.no_auto_correct,
                          crop_refine=not a.no_crop_refine)
    except Exception as exc:
        print('Image extraction failed:', type(exc).__name__, '(inspect locally)', file=sys.stderr)
        return 1
    print('Completed: 1 image,', len(r['pages'][0]['segments']), 'segments')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
