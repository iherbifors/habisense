"""OpenCV YuNet adapter for the same image plane as MediaPipe's VIDEO tasks."""

from math import isfinite
from pathlib import Path

from detection.landmarks import Landmark, YuNetFace


def decode_faces(rows, size: tuple[int, int], min_score: float) -> YuNetFace | None:
    """Decode the highest-scoring valid row in FaceDetectorYN's 15-value layout."""
    if rows is None:
        return None
    width, height = size
    face = None
    for row in rows:
        if len(row) != 15 or not all(isfinite(value) for value in row):
            continue
        x, y, box_width, box_height, *points, score = map(float, row)
        if not min_score <= score <= 1 or (face is not None and score <= face.score):
            continue
        x1, y1 = max(0.0, x), max(0.0, y)
        x2, y2 = min(width, x + box_width), min(height, y + box_height)
        if x1 >= x2 or y1 >= y2:
            continue
        landmarks = [Landmark(px / width, py / height, 0.0)
                     for px, py in zip(points[::2], points[1::2])]
        face = YuNetFace(*landmarks, (x1 / width, y1 / height, x2 / width, y2 / height), score)
    return face


class YuNetDetector:
    def __init__(self, path: Path, min_score: float) -> None:
        import cv2
        from numpy import float32

        # FaceDetectorYN stores the threshold and emits scores as float32.
        self.min_score = float(float32(min_score))
        self._detector = cv2.FaceDetectorYN.create(str(path), "", (320, 320), self.min_score)

    def detect(self, bgr) -> YuNetFace | None:
        height, width = bgr.shape[:2]
        size = width, height
        if size != self._detector.getInputSize():
            self._detector.setInputSize(size)
        _, rows = self._detector.detect(bgr)
        return decode_faces(rows, size, self.min_score)
