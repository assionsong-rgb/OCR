"""Generate visual evidence for ambiguous isolated symbols, for human review."""
import base64
import io
import math
from statistics import median


AMBIGUOUS = {'/', '／', '1', '7', 'o', 'O', '0', '—', '-', '。', '.'}


def encode_crop(image):
    sample = image.copy()
    sample.thumbnail((1200, 700))
    buffer = io.BytesIO()
    sample.save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def nearest_boundaries(mask, box, vertical):
    import numpy as np
    left, top, right, bottom = box
    if vertical:
        strip = mask[max(0, top - 3):min(mask.shape[0], bottom + 3), :]
        strengths = np.mean(strip > 0, axis=0)
        before, after = left, right
    else:
        strip = mask[:, max(0, left - 3):min(mask.shape[1], right + 3)]
        strengths = np.mean(strip > 0, axis=1)
        before, after = top, bottom
    positions = np.flatnonzero(strengths > .5)
    lower = positions[positions < before - 1]
    upper = positions[positions > after + 1]
    return (int(lower[-1]) if lower.size else None,
            int(upper[0]) if upper.size else None)


def analyze_symbol(binary, horizontal, vertical, box):
    import cv2
    import numpy as np
    left, top, right, bottom = box
    padding = max(3, round((bottom - top) * .25))
    x0, y0 = max(0, left - padding), max(0, top - padding)
    x1, y1 = min(binary.shape[1], right + padding), min(binary.shape[0], bottom + padding)
    original = binary[y0:y1, x0:x1]
    lines = cv2.bitwise_or(horizontal[y0:y1, x0:x1], vertical[y0:y1, x0:x1])
    cleaned = cv2.bitwise_and(original, cv2.bitwise_not(lines))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cleaned, connectivity=8)
    best_label, best_overlap = None, 0
    for label in range(1, count):
        if stats[label, cv2.CC_STAT_AREA] < 3:
            continue
        overlap = np.count_nonzero(labels[top-y0:bottom-y0, left-x0:right-x0] == label)
        if overlap > best_overlap:
            best_label, best_overlap = label, overlap
    evidence = {'line_nearby': bool(np.any(lines)), 'decision': 'uncertain'}
    if best_label is None:
        return evidence
    ys, xs = np.where(labels == best_label)
    points = np.column_stack((xs, ys)).astype(float)
    values, vectors = np.linalg.eigh(np.cov(points.T))
    principal = vectors[:, -1]
    angle = math.degrees(math.atan2(principal[1], principal[0]))
    angle = (angle + 90) % 180 - 90
    aspect = (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1)
    elongation = float(values[-1] / max(values[0], .01))
    component = ((labels == best_label) * 255).astype('uint8')
    _, hierarchy = cv2.findContours(component, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    has_hole = hierarchy is not None and bool(np.any(hierarchy.reshape(-1, 4)[:, 3] >= 0))
    evidence.update(stroke_angle_degrees=round(angle, 1), elongation=round(elongation, 2),
                    aspect_ratio=round(aspect, 2), enclosed_hole=has_hole)
    if -80 <= angle <= -20 and elongation >= 8 and not has_hole:
        evidence['decision'] = 'possible_slash'
    elif .55 <= aspect <= 1.8 and has_hole:
        evidence['decision'] = 'round_symbol_or_letter'
    return evidence


def clip_box(box, width, height):
    return (max(0, math.floor(box[0])), max(0, math.floor(box[1])),
            min(width, math.ceil(box[2])), min(height, math.ceil(box[3])))


def same_row(first, second, reference_height):
    center_distance = abs((first[1] + first[3] - second[1] - second[3]) / 2)
    return center_distance <= max(reference_height, second[3] - second[1]) * .8


def boundary_count(vertical, left, right, top, bottom):
    import numpy as np
    if right <= left or bottom <= top:
        return 0
    columns = np.mean(vertical[top:bottom, left:right] > 0, axis=0) > .5
    return int(np.count_nonzero(np.diff(np.concatenate(([False], columns)).astype(int)) == 1))


def crop_regions(box, entries, horizontal, vertical, width, height):
    """Select three regions using text scale, table edges and spatial adjacency."""
    left, top, right, bottom = box
    symbol_height = bottom - top
    normal = [entry for entry in entries if len(entry['text'].strip()) > 1]
    local = []
    for entry in normal:
        bounds = entry['box']
        row_height = max(symbol_height, bounds[3] - bounds[1])
        gap = max(left - bounds[2], bounds[0] - right, 0)
        if same_row(box, bounds, row_height) and gap <= width * .4:
            local.append((gap, bounds[3] - bounds[1]))
    if local:
        reference_height = median(value for _, value in sorted(local)[:5])
        height_source = 'same_row_text'
    elif normal:
        reference_height = median(entry['box'][3] - entry['box'][1] for entry in normal)
        height_source = 'page_text_fallback'
    else:
        reference_height = max(8, symbol_height)
        height_source = 'symbol_fallback'
    reference_height = max(2, reference_height)
    margin = max(2, round(reference_height * .1))
    x0, x1 = nearest_boundaries(vertical, box, True)
    y0, y1 = nearest_boundaries(horizontal, box, False)
    complete = all(value is not None for value in (x0, x1, y0, y1))
    cell = clip_box((x0-margin if x0 is not None else left-reference_height*4,
                     y0-margin if y0 is not None else top-reference_height,
                     x1+margin+1 if x1 is not None else right+reference_height*4,
                     y1+margin+1 if y1 is not None else bottom+reference_height), width, height)
    detail = clip_box((left-reference_height, top-reference_height*.5,
                       right+reference_height, bottom+reference_height*.5), width, height)
    detail = (max(detail[0],cell[0]),max(detail[1],cell[1]),
              min(detail[2],cell[2]),min(detail[3],cell[3]))
    neighbors = []
    for entry in entries:
        bounds = entry['box']
        if bounds == box or not same_row(box, bounds, reference_height):
            continue
        # Context is on the label side, inside this cell or across one divider.
        gap = left - bounds[2]
        if gap < -reference_height or gap > min(width*.65, reference_height*25):
            continue
        if y0 is not None and bounds[3] <= y0:
            continue
        if y1 is not None and bounds[1] >= y1:
            continue
        if boundary_count(vertical, max(0,bounds[2]), left, top, bottom) > 1:
            continue
        neighbors.append((max(0,gap),entry))
    neighbors.sort(key=lambda item:item[0])
    options = [(gap, entry) for gap,entry in neighbors if any(word in entry['text'] for word in ('无','有','無'))]
    if options:
        anchor_gap = options[0][0]
        selected = [entry for gap,entry in neighbors if gap <= anchor_gap + reference_height*3]
        kind = 'option_context'
    elif neighbors:
        anchor = neighbors[0][1]
        selected = [anchor]
        kind = 'label_context'
    else:
        selected = []
        kind = 'detected_cell' if complete else 'local_context'
    context = cell
    for entry in selected:
        bounds = entry['box']
        label_box = bounds
        # Include the adjacent label cell when its enclosing boundaries exist.
        label_left, label_right = nearest_boundaries(vertical, bounds, True)
        if label_left is not None and label_right is not None:
            label_box = (label_left, bounds[1], label_right, bounds[3])
        context = clip_box((min(context[0],label_box[0]-margin),
                            min(context[1],label_box[1]-margin),
                            max(context[2],label_box[2]+margin+1),
                            max(context[3],label_box[3]+margin+1)), width, height)
    return {'detail':detail,'cell':cell,'context':context,'kind':kind,
            'complete':complete,'reference_height':reference_height,'height_source':height_source,
            'context_ids':[entry['id'] for entry in selected]}


def build_symbol_reviews(image, record, include_high_confidence=False):
    import cv2
    import numpy as np
    if record.get('method') != 'ocr':
        return {}
    gray = cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    height, width = binary.shape
    scale_x, scale_y = width / record['width'], height / record['height']
    entries = []
    for segment in record['segments']:
        bbox = segment.get('bbox')
        if bbox and len(bbox) == 4:
            box = clip_box((bbox[0]*scale_x,bbox[1]*scale_y,bbox[2]*scale_x,bbox[3]*scale_y),width,height)
            if box[0]<box[2] and box[1]<box[3]:
                entries.append({'id':segment['id'],'text':segment['text'],'box':box})
    text_heights = [entry['box'][3]-entry['box'][1] for entry in entries if len(entry['text'].strip())>1]
    gap_size = max(3,min(15,round(median(text_heights)*.3) if text_heights else 5))
    # Repair small gaps only on line-detection copies. Crops use the untouched image.
    horizontal_source = cv2.morphologyEx(binary, cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT,(gap_size,1)))
    vertical_source = cv2.morphologyEx(binary, cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT,(1,gap_size)))
    horizontal = cv2.morphologyEx(horizontal_source, cv2.MORPH_OPEN,
                                 cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, width // 40), 1)))
    vertical = cv2.morphologyEx(vertical_source, cv2.MORPH_OPEN,
                               cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, height // 40))))
    reviews = {}
    for index, segment in enumerate(record['segments']):
        text = segment['text'].strip()
        confidence = segment.get('confidence')
        if text not in AMBIGUOUS or (not include_high_confidence and isinstance(confidence, (int, float)) and confidence >= .85 and text not in {'/', '／', '。', '.'}):
            continue
        bbox = segment.get('bbox')
        if not bbox or len(bbox) != 4:
            continue
        left = max(0, math.floor(bbox[0] * scale_x))
        top = max(0, math.floor(bbox[1] * scale_y))
        right = min(width, math.ceil(bbox[2] * scale_x))
        bottom = min(height, math.ceil(bbox[3] * scale_y))
        if left >= right or top >= bottom:
            continue
        box = (left, top, right, bottom)
        regions = crop_regions(box, entries, horizontal, vertical, width, height)
        crop_box = regions['context']
        evidence = analyze_symbol(binary, horizontal, vertical, box)
        if evidence['decision'] == 'possible_slash':
            explanation = '检测到细长斜笔画，疑似 /。请核对是否为真实数字或表格标记。'
        elif evidence['decision'] == 'round_symbol_or_letter':
            explanation = '检测到闭合圆形，可能为句号、字母或数字，需结合原图及上下文确认。'
        else:
            explanation = '形状依据不足，保留原识别值，请人工核对。'
        if evidence['line_nearby']:
            explanation += ' 邻近横线或竖线，存在粘连可能。'
        if regions['kind'] == 'option_context':
            explanation += ' 周围检测到无／有选项，请核对它是标点、填写标记还是噪点。'
        detail_box = regions['detail']
        reviews[str(index)] = {
            'segment_id': segment['id'], 'original_text': segment['text'],
            'original_confidence': confidence, 'status': 'needs_review',
            'region_kind': regions['kind'],
            'region_pixels': list(crop_box), 'evidence': evidence, 'explanation': explanation,
            'detail_pixels':list(detail_box),'cell_pixels':list(regions['cell']),
            'boundary_status':'four_sides_detected' if regions['complete'] else 'partial_or_missing',
            'reference_text_height_pixels':regions['reference_height'],
            'text_height_source':regions['height_source'],'context_segment_ids':regions['context_ids'],
            'cell_image':encode_crop(image.crop(regions['cell'])),
            'context_image': encode_crop(image.crop(crop_box)),
            'detail_image': encode_crop(image.crop(detail_box)),
        }
    return reviews
