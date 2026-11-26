"""Draw current-frame landmarks using the installed Tasks connection tables."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from detection.landmarks import HAND_NAMES, LEG_JOINTS, POSE_NAMES, TrackingResult, YuNetFace

if TYPE_CHECKING:
    from detection.habits import HabitFrame


@dataclass(frozen=True)
class OverlayLayers:
    pose: bool = True
    hands: bool = True
    face: bool = True


class LandmarkOverlay:
    def __init__(self) -> None:
        from mediapipe.tasks.python.vision.pose_landmarker import PoseLandmarksConnections
        from mediapipe.tasks.python.vision.hand_landmarker import HandLandmarksConnections
        from mediapipe.tasks.python.vision.face_landmarker import FaceLandmarksConnections

        self.pose_connections = PoseLandmarksConnections.POSE_LANDMARKS
        self.hand_connections = HandLandmarksConnections.HAND_CONNECTIONS
        self.face_connections = (
            FaceLandmarksConnections.FACE_LANDMARKS_CONTOURS
            + FaceLandmarksConnections.FACE_LANDMARKS_LEFT_IRIS
            + FaceLandmarksConnections.FACE_LANDMARKS_RIGHT_IRIS
        )

    def draw(self, pixels, result: TrackingResult, fps: float, *,
             layers: OverlayLayers = OverlayLayers(), target_fps: int = 15):
        import cv2

        height, width = pixels.shape[:2]

        def image_point(x, y):
            return min(width - 1, round(x * width)), min(height - 1, round(y * height))

        def group(points, connections, color, radius):
            positions = {
                i: (round(p.x * (width - 1)), round(p.y * (height - 1)))
                for i, p in enumerate(points) if p is not None and p.is_usable()
            }
            for edge in connections:
                if edge.start in positions and edge.end in positions:
                    cv2.line(pixels, positions[edge.start], positions[edge.end],
                             color, 1, cv2.LINE_AA)
            for position in positions.values():
                cv2.circle(pixels, position, radius, color, -1, cv2.LINE_AA)

        if layers.pose:
            group([result.pose.get(name) for name in POSE_NAMES],
                  self.pose_connections, (80, 230, 80), 3)
        if layers.hands:
            for hand in result.hands:
                group([hand.points.get(name) for name in HAND_NAMES],
                      self.hand_connections, (0, 190, 255), 3)
        if layers.face and result.face is not None:
            color = (255, 210, 80)
            if isinstance(result.face, YuNetFace):
                x1, y1, x2, y2 = result.face.bounds
                cv2.rectangle(pixels, image_point(x1, y1), image_point(x2, y2), color, 1, cv2.LINE_AA)
                for point in result.face.points:
                    if point.is_usable():
                        cv2.circle(pixels, image_point(point.x, point.y), 3, color, -1, cv2.LINE_AA)
            else:
                group(result.face.points, self.face_connections, color, 1)

        counts = tracking_counts(result)
        lines = (
            f"FPS: {fps:.1f} / target {target_fps}",
            f"Pose: {counts['pose_points']}/33  Hands: {counts['hands']}/2  "
            f"Face: {counts['face_points']} points",
        )
        for i, line in enumerate(lines):
            origin = (8, 22 + i * 23)
            cv2.putText(pixels, line, origin, cv2.FONT_HERSHEY_SIMPLEX,
                        0.48, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(pixels, line, origin, cv2.FONT_HERSHEY_SIMPLEX,
                        0.48, (255, 255, 255), 1, cv2.LINE_AA)
        return pixels


def tracking_counts(result: TrackingResult) -> dict[str, int]:
    """Count only usable current-frame points, matching the overlay."""
    return {
        "pose_points": sum(p.is_usable() for p in result.pose.values()),
        "hands": sum(any(p.is_usable() for p in h.points.values()) for h in result.hands),
        "hand_points": sum(p.is_usable() for h in result.hands for p in h.points.values()),
        "face_points": sum(p.is_usable() for p in result.face.points) if result.face else 0,
    }


def leg_tracking(result: TrackingResult) -> dict:
    """Report why each current-frame leg landmark is drawn or skipped."""
    legs = {}
    for side in ("left", "right"):
        joints = {}
        for name in LEG_JOINTS:
            point = result.pose.get(f"{side}_{name}")
            if point is None:
                state = "missing"
            elif not point.is_in_frame():
                state = "out_of_frame"
            elif point.is_usable():
                state = "visible"
            else:
                state = "low_confidence"
            joints[name] = {
                "state": state,
                "visibility": point.visibility if point is not None else None,
                "presence": point.presence if point is not None else None,
            }
        legs[side] = {
            "usable_points": sum(joint["state"] == "visible" for joint in joints.values()),
            "joints": joints,
        }
    return legs


def draw_habit_overlay(pixels, frame: "HabitFrame", *, layers: OverlayLayers = OverlayLayers()) -> None:
    """Annotate the same image plane used by the current-frame face features."""
    import cv2

    def pixel(point):
        return round(point[0]), round(point[1])

    for center, radius in frame.zones if layers.face else ():
        cv2.circle(pixels, pixel(center), max(1, round(radius)), (235, 180, 120), 1, cv2.LINE_AA)
    for tip, target, distance in frame.distances if layers.face and layers.hands else ():
        color = (70, 240, 255)
        cv2.line(pixels, pixel(tip), pixel(target), color, 1, cv2.LINE_AA)
        cv2.circle(pixels, pixel(tip), 4, color, 1, cv2.LINE_AA)
        height, width = pixels.shape[:2]
        origin = (min(max(0, width - 44), round((tip[0] + target[0]) / 2)),
                  min(height - 1, max(12, round((tip[1] + target[1]) / 2))))
        for thickness, ink in ((3, (0, 0, 0)), (1, color)):
            cv2.putText(pixels, f"{distance:.2f}", origin, cv2.FONT_HERSHEY_SIMPLEX,
                        0.42, ink, thickness, cv2.LINE_AA)
