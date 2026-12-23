"""Re-recognize ambiguous symbols using expanded crops, preserving provenance."""
from collections import defaultdict
import math
import unicodedata
import re


def refine_segments(image, segments, recognize):
    from symbol_review import build_symbol_reviews
    record = {'method': 'ocr', 'width': image.width, 'height': image.height, 'segments': segments}
    reviews = build_symbol_reviews(image, record)
    updated = [dict(segment) for segment in segments]
    for index, segment in enumerate(updated):
        review = reviews.get(str(index))
        if review is None:
            continue
        detail = review['detail_pixels']
        cell = review['cell_pixels']
        context = review['region_pixels']
        # A recognizer expects a text line. Keep vertical scope around the symbol,
        # while expanding horizontally to include the cell and its label.
        regions = [('expanded_symbol', detail),
                   ('cell_line', [cell[0], detail[1], cell[2], detail[3]]),
                   ('context_line', [context[0], detail[1], context[2], detail[3]])]
        candidates = []
        seen = set()
        for name, bounds in regions:
            bounds = tuple(bounds)
            if bounds in seen:
                continue
            seen.add(bounds)
            candidate = {'region': name, 'bbox': list(bounds)}
            try:
                text, confidence = recognize(image.crop(bounds))
                if not isinstance(text, str) or not math.isfinite(float(confidence)) or not 0 <= float(confidence) <= 1:
                    raise ValueError('Invalid recognition output')
                candidate.update(text=text, confidence=float(confidence))
            except Exception as exc:
                candidate.update(text=None, confidence=None, error_type=type(exc).__name__)
            candidates.append(candidate)
        votes = defaultdict(list)
        context_ids = set(review.get('context_segment_ids', []))
        labels = sorted((item for item in segments if item['id'] in context_ids),
                        key=lambda item:item['bbox'][0])
        known_prefix = ''.join(
            ''.join(unicodedata.normalize('NFKC', item['text']).split()) for item in labels)
        for candidate in candidates:
            if candidate['text'] is None:
                continue
            value = unicodedata.normalize('NFKC', candidate['text']).strip()
            if candidate['region'] == 'context_line':
                compact = ''.join(value.split())
                if not known_prefix or not compact.startswith(known_prefix):
                    continue
                value = compact[len(known_prefix):]
                if len(value) == 1:
                    candidate['aligned_symbol'] = value
            if len(value) == 1 and candidate['confidence'] >= .9:
                votes[value].append(candidate)
        original = unicodedata.normalize('NFKC', segment['text']).strip()
        replacement = None
        supporters = votes.get('/', [])
        if (original != '/' and len(supporters) >= 2
                and review['evidence']['decision'] == 'possible_slash'
                and min(item['confidence'] for item in supporters) >= float(segment['confidence'] or 0) + .15):
            replacement = '/'
        circle_supporters = votes.get('。', [])
        narrative_context = any(
            candidate['region'] == 'context_line' and candidate['text']
            and re.search(r'[\u4e00-\u9fff].*。\s*$', candidate['text'])
            and not re.search(r'\d', candidate['text'])
            and candidate['confidence'] >= .9 for candidate in candidates)
        if (original in {'o', 'O', '0'} and len(circle_supporters) >= 2
                and review['evidence']['decision'] == 'round_symbol_or_letter'
                and narrative_context
                and min(item['confidence'] for item in circle_supporters) >= float(segment['confidence'] or 0) + .15):
            replacement = '。'
            supporters = circle_supporters
        refinement = {
            'original_text': segment['text'], 'original_confidence': segment['confidence'],
            'coordinate_system': 'ocr_input_pixels_top_left',
            'candidates': candidates, 'shape_evidence': review['evidence'],
            'selection': 'applied_crop_candidate' if replacement else 'needs_review',
            'reference_text_height_pixels': review['reference_text_height_pixels'],
            'human_verified': False,
        }
        if replacement:
            segment['text'] = replacement
            segment['confidence'] = min(item['confidence'] for item in supporters)
        segment['crop_refinement'] = refinement
    return updated


def map_refinement_coordinates(segment, mapper, coordinate_system):
    refinement = segment.get('crop_refinement')
    if refinement:
        for candidate in refinement['candidates']:
            candidate['bbox'] = mapper(candidate['bbox'])
        refinement['coordinate_system'] = coordinate_system
