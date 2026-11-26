"""Pure conversion from Tasks-shaped results; safe for synthetic checks."""

from detection.landmarks import (
    FaceLandmarks, HAND_NAMES, Handedness, HandLandmarks, Landmark,
    POSE_NAMES, TrackingResult, YuNetFace,
)


def _point(value: object) -> Landmark:
    return Landmark(
        x=float(value.x), y=float(value.y), z=float(value.z),
        visibility=getattr(value, "visibility", None),
        presence=getattr(value, "presence", None),
    )


def convert_results(
    timestamp_ms: int,
    image_size: tuple[int, int],
    pose_result: object | None = None,
    hand_result: object | None = None,
    face_result: object | None = None,
    enabled_tasks: tuple[str, ...] = ("pose", "hand", "face"),
    *, yunet_face: YuNetFace | None = None,
) -> TrackingResult:
    """Single-person use only; never reuse coordinates from earlier frames."""
    poses = getattr(pose_result, "pose_landmarks", ())
    pose = dict(zip(POSE_NAMES, map(_point, poses[0]))) if poses else {}
    hands = []
    labels = getattr(hand_result, "handedness", ())
    for index, points in enumerate(getattr(hand_result, "hand_landmarks", ())):
        categories = labels[index] if index < len(labels) else ()
        best = max(categories, key=lambda c: c.score) if categories else None
        name = (best.category_name or "").lower() if best else "unknown"
        side = Handedness(name) if name in ("left", "right") else Handedness.UNKNOWN
        hands.append(HandLandmarks(
            side, float(best.score) if best else None,
            dict(zip(HAND_NAMES, map(_point, points))),
        ))
    faces = getattr(face_result, "face_landmarks", ())
    face = FaceLandmarks(tuple(map(_point, faces[0]))) if faces else yunet_face
    return TrackingResult(timestamp_ms, image_size, pose, tuple(hands), face, enabled_tasks)
