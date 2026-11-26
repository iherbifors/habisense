"""Image-plane geometry only. These helpers do not classify habits."""

from math import dist, hypot

from detection.landmarks import HAND_NAMES, HandLandmarks, Landmark, TrackingResult, YuNetFace


Point = tuple[float, float]
FINGERTIPS = tuple(HAND_NAMES[i] for i in (4, 8, 12, 16, 20))


def pixel(point: Landmark | None, size: tuple[int, int], min_score: float = 0.5) -> Point | None:
    if point is not None and point.is_usable(min_score):
        return point.x * size[0], point.y * size[1]
    return None


def nearest_on_segment(point: Point, start: Point, end: Point) -> Point:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if not length_squared:
        return start
    fraction = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared
    fraction = min(max(fraction, 0.0), 1.0)
    return start[0] + dx * fraction, start[1] + dy * fraction


def distance_2d(
    first: Landmark | None,
    second: Landmark | None,
    image_size: tuple[int, int],
    min_score: float = 0.5,
) -> float | None:
    """Pixel distance corrected for image aspect ratio; None if unusable."""
    width, height = image_size
    if width <= 0 or height <= 0:
        raise ValueError("영상 크기는 양수여야 합니다.")
    if first is None or second is None:
        return None
    if not first.is_usable(min_score) or not second.is_usable(min_score):
        return None
    return hypot((first.x - second.x) * width, (first.y - second.y) * height)


def hand_to_mouth_distance(
    result: TrackingResult, hand: HandLandmarks, min_score: float = 0.5,
) -> float | None:
    """Minimum current-frame distance to the mouth in pixels.

    This is projected proximity, not a physical 3D distance or contact test.
    Handedness confidence is kept separate from per-joint visibility.
    """
    if result.face is None:
        return None
    if isinstance(result.face, YuNetFace):
        right = pixel(result.face.right_mouth, result.image_size, min_score)
        left = pixel(result.face.left_mouth, result.image_size, min_score)
        if right is None or left is None or right == left:
            return None
        return min((dist(tip, nearest_on_segment(tip, right, left)) for name in FINGERTIPS
                    if (tip := pixel(hand.points.get(name), result.image_size, min_score)) is not None),
                   default=None)
    distances = (
        distance_2d(hand.points.get(name), lip, result.image_size, min_score)
        for name in ("wrist", *FINGERTIPS)
        for lip in result.face.mouth
    )
    return min((d for d in distances if d is not None), default=None)
