"""Offline image deskew and OCR-assisted quarter-turn selection."""
import math


def rotate_image(image, angle):
    import cv2
    import numpy as np
    from PIL import Image
    width, height = image.size
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
    cosine, sine = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_width = math.ceil(width * cosine + height * sine)
    new_height = math.ceil(height * cosine + width * sine)
    if new_width * new_height > 60_000_000:
        raise ValueError('Corrected image exceeds pixel limit')
    matrix[0, 2] += (new_width - width) / 2
    matrix[1, 2] += (new_height - height) / 2
    array = cv2.warpAffine(np.asarray(image), matrix, (new_width, new_height),
                           flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    transform = np.eye(3)
    transform[:2] = matrix
    return Image.fromarray(array), transform


def estimate_skew(image):
    import cv2
    import numpy as np
    sample = image.copy()
    sample.thumbnail((1600, 1600))
    gray = cv2.cvtColor(np.asarray(sample), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 60, 180)
    minimum = max(40, int(min(sample.size) * .08))
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=40,
                            minLineLength=minimum, maxLineGap=12)
    if lines is None:
        return 0.0, 'insufficient_line_evidence'
    angles = []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
        angle = (angle + 45) % 90 - 45
        if abs(angle) <= 15:
            angles.append(angle)
    if len(angles) < 4:
        return 0.0, 'insufficient_line_evidence'
    median = float(np.median(angles))
    agreement = sum(abs(value - median) < 1.5 for value in angles) / len(angles)
    if agreement < .65:
        return 0.0, 'inconsistent_line_angles'
    if abs(median) < .4:
        return 0.0, 'already_level'
    return median, 'line_angle_estimate'


def recognize_corrected(image, ocr):
    import numpy as np
    skew, reason = estimate_skew(image)
    if skew:
        upright, skew_transform = rotate_image(image, skew)
    else:
        upright, skew_transform = image, np.eye(3)
    options = []
    detect = getattr(ocr, 'detect', ocr)
    for angle in (0, 90, 180, 270):
        if angle:
            candidate, rotation = rotate_image(upright, angle)
        else:
            candidate, rotation = upright, np.eye(3)
        segments = detect(candidate)
        score = sum(min(len(s['text'].strip()), 80) * float(s['confidence'] or 0) ** 2
                    for s in segments)
        options.append((score, angle, segments, rotation @ skew_transform))
    best = max(options, key=lambda option: option[0])
    ambiguous = best[0] <= 0 or best[0] < options[0][0] * 1.15
    if ambiguous:
        best = options[0]
    _, angle, segments, transform = best
    if hasattr(ocr, 'refine'):
        selected_image = upright if angle == 0 else rotate_image(upright, angle)[0]
        segments = ocr.refine(selected_image, segments)
    inverse = np.linalg.inv(transform)
    width, height = image.size
    mapped = []
    for segment in segments:
        left, top, right, bottom = segment['bbox']
        corners = np.array([[left, top, 1], [right, top, 1],
                            [right, bottom, 1], [left, bottom, 1]]) @ inverse.T
        item = dict(segment)
        item['bbox'] = [max(0, float(corners[:, 0].min())),
                        max(0, float(corners[:, 1].min())),
                        min(width, float(corners[:, 0].max())),
                        min(height, float(corners[:, 1].max()))]
        def map_box(bounds):
            x0, y0, x1, y1 = bounds
            points = np.array([[x0,y0,1],[x1,y0,1],[x1,y1,1],[x0,y1,1]]) @ inverse.T
            return [max(0,float(points[:,0].min())), max(0,float(points[:,1].min())),
                    min(width,float(points[:,0].max())), min(height,float(points[:,1].max()))]
        from crop_recognition import map_refinement_coordinates
        # The nested metadata is owned by the chosen candidate, not other orientations.
        map_refinement_coordinates(item, map_box, 'exif_upright_image_pixels_top_left')
        mapped.append(item)
    metadata = {'deskew_degrees_ccw': skew, 'deskew_evidence': reason,
                'orientation_degrees_ccw': angle,
                'orientation_requires_review': ambiguous,
                'orientation_scores': [{'angle': item[1], 'score': item[0]} for item in options],
                'original_to_corrected_matrix': transform.tolist(),
                'bbox_mapped_to_original': True}
    return mapped, metadata
