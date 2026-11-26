"""Face-relative geometry, nail features/classifier and fingertip dwell evidence."""

from dataclasses import asdict, dataclass
from math import atan2, degrees, dist
from typing import Protocol

from config.habits import FaceConfig, HabitConfig
from detection.geometry import FINGERTIPS, Point, nearest_on_segment, pixel
from detection.habit_events import Decision
from detection.habit_motion import TimeWindow, turning_points
from detection.landmarks import HandLandmarks, TrackingResult, YuNetFace


def _midpoint(a: Point, b: Point) -> Point:
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


@dataclass(frozen=True)
class FaceGeometry:
    origin: Point
    axis: Point
    eye_distance: float
    roll_degrees: float
    nose_offset: float
    zones: tuple[tuple[str, Point, float], ...]
    lips: tuple[Point, ...] = ()
    aperture: float | None = None
    mouth_segment: tuple[Point, Point] | None = None

    def local(self, point: Point) -> Point:
        dx, dy = point[0] - self.origin[0], point[1] - self.origin[1]
        ax, ay = self.axis
        return (dx * ax + dy * ay) / self.eye_distance, (dy * ax - dx * ay) / self.eye_distance

    def zone_circles(self, scale: float) -> tuple[tuple[Point, float], ...]:
        return tuple((center, radius * self.eye_distance * scale) for _, center, radius in self.zones)


def face_geometry(result: TrackingResult, config: FaceConfig) -> tuple[FaceGeometry | None, str]:
    if result.face is None:
        return None, "face_landmarks"
    face = result.face
    points = face.points

    def at(index: int) -> Point | None:
        return pixel(points[index], result.image_size) if index < len(points) else None

    if isinstance(face, YuNetFace):
        eye_a, eye_b, nose, mouth_a, mouth_b = (pixel(point, result.image_size) for point in face.points)
        if eye_a is None or eye_b is None:
            return None, "face_eyes"
        if mouth_a is None or mouth_b is None or mouth_a == mouth_b:
            return None, "mouth_landmarks"
    else:
        eye_corners = tuple(at(i) for i in (33, 133, 362, 263))
        if any(point is None for point in eye_corners):
            return None, "face_eyes"
        eye_a, eye_b = _midpoint(*eye_corners[:2]), _midpoint(*eye_corners[2:])
        nose = at(1)
    eye_distance = dist(eye_a, eye_b)
    if eye_distance < config.min_eye_distance_px:
        return None, "face_too_small"
    ux, uy = (eye_b[0] - eye_a[0]) / eye_distance, (eye_b[1] - eye_a[1]) / eye_distance
    origin = _midpoint(eye_a, eye_b)
    if nose is None:
        return None, "face_landmarks"
    dx, dy = nose[0] - origin[0], nose[1] - origin[1]
    nose_offset = (dx * ux + dy * uy) / eye_distance
    roll = degrees(atan2(uy, ux))
    if abs(nose_offset) > 0.62 or abs(roll) > 65 or dy * ux - dx * uy < 0:
        return None, "face_direction"

    if isinstance(face, YuNetFace):
        mouth = _midpoint(mouth_a, mouth_b)
        right_cheek = _midpoint(eye_a, mouth_a)
        left_cheek = _midpoint(eye_b, mouth_b)
        # Place the estimated cheek and chin centers in the eye-aligned image plane.
        offset_x, offset_y = ux * eye_distance, uy * eye_distance
        cheek_a = (right_cheek[0] - .25 * offset_x, right_cheek[1] - .25 * offset_y)
        cheek_b = (left_cheek[0] + .25 * offset_x, left_cheek[1] + .25 * offset_y)
        chin = (mouth[0] - .43 * offset_y, mouth[1] + .43 * offset_x)
        zones = (("mouth", mouth, .42), ("eye", eye_a, .28), ("eye", eye_b, .28),
                 ("nose", nose, .27), ("cheek", cheek_a, .35), ("cheek", cheek_b, .35),
                 ("chin", chin, .28))
        return FaceGeometry(origin, (ux, uy), eye_distance, roll, nose_offset, zones,
                            mouth_segment=(mouth_a, mouth_b)), ""

    upper, lower = at(13), at(14)
    mouth = _midpoint(upper, lower) if upper is not None and lower is not None else None
    lips = tuple(p for point in face.mouth if (p := pixel(point, result.image_size)) is not None)
    zones = (("mouth", mouth, 0.42), ("eye", eye_a, 0.28), ("eye", eye_b, 0.28),
             ("nose", nose, 0.27), ("cheek", at(50), 0.35), ("cheek", at(280), 0.35),
             ("chin", at(152), 0.28))
    return FaceGeometry(
        origin, (ux, uy), eye_distance, roll, nose_offset,
        tuple((name, point, radius) for name, point, radius in zones if point is not None),
        lips, dist(upper, lower) / eye_distance if mouth is not None else None,
    ), ""


@dataclass(frozen=True)
class MouthSample:
    fingertip: str
    position: Point
    distance: float
    aperture: float | None
    covered: bool


@dataclass(frozen=True)
class TouchSample:
    region: str
    zone: int
    fingertip: str
    position: Point
    distance: float


@dataclass(frozen=True)
class HandObservation:
    mouth: MouthSample | None
    connection: tuple[Point, Point] | None
    touch: TouchSample | None


def hand_observation(result: TrackingResult, face: FaceGeometry, hand: HandLandmarks,
                     config: HabitConfig, *, nail: bool, touch: bool,
                     touch_sensitivity: float | None = None) -> HandObservation | None:
    tips = {name: point for name in FINGERTIPS
            if (point := pixel(hand.points.get(name), result.image_size)) is not None}
    if len(tips) < 2:
        return None
    mouth, connection = None, None
    if nail and (face.mouth_segment is not None or (face.aperture is not None and len(face.lips) >= 8)):
        nearest = [(dist(point, target) / face.eye_distance, name, target)
                   for name, point in tips.items()
                   for target in (face.lips if face.mouth_segment is None
                                  else (nearest_on_segment(point, *face.mouth_segment),))]
        distance, name, target = min(nearest)
        zone_center = next(center for region, center, _ in face.zones if region == "mouth")
        palm = [pixel(hand.points.get(key), result.image_size)
                for key in ("wrist", "index_mcp", "middle_mcp", "pinky_mcp")]
        palm = [p for p in palm if p is not None]
        palm_center = ((sum(p[0] for p in palm) / len(palm), sum(p[1] for p in palm) / len(palm))
                       if len(palm) >= 2 else None)
        cover = palm_center is not None and dist(palm_center, zone_center) / face.eye_distance < 0.30
        near_tips = {key for d, key, _ in nearest if d <= config.face.mouth_distance * config.sensitivity}
        mouth = MouthSample(name, face.local(tips[name]), distance, face.aperture, cover or len(near_tips) >= 4)
        connection = tips[name], target
    contact = None
    if touch:
        sensitivity = config.sensitivity if touch_sensitivity is None else touch_sensitivity
        scale = config.face.touch_radius_scale * sensitivity
        # Use the closest relative center when zones or multiple fingertips overlap.
        contacts = [(d / (radius * scale), name, key, index, d)
                    for index, (name, center, radius) in enumerate(face.zones)
                    for key, point in tips.items()
                    if (d := dist(center, point) / face.eye_distance) <= radius * scale]
        if contacts:
            _, region, tip, zone, distance = min(contacts)
            contact = TouchSample(region, zone, tip, face.local(tips[tip]), distance)
    return HandObservation(mouth, connection, contact)


@dataclass(frozen=True)
class NailFeatures:
    mean_distance: float
    min_distance: float
    near_seconds: float
    near_ratio: float
    mean_tip_speed: float
    tip_reversals: int
    mean_lip_opening: float | None
    lip_opening_range: float | None
    valid_ratio: float
    cover_ratio: float


class NailClassifier(Protocol):
    def classify(self, features: NailFeatures, config: HabitConfig) -> Decision: ...


class RuleNailClassifier:
    def classify(self, features: NailFeatures, config: HabitConfig) -> Decision:
        face = config.face
        close = face.mouth_distance * config.sensitivity
        motion = features.tip_reversals >= 2 or (
            features.tip_reversals >= 1 and features.lip_opening_range is not None
            and features.lip_opening_range >= face.min_lip_opening_range)
        if features.cover_ratio > face.max_cover_ratio:
            return Decision(False, "mouth_covered")
        if (features.near_ratio < face.min_near_ratio or features.mean_distance > close * 1.25
                or features.min_distance > close * 0.70):
            return Decision(False, "mouth_proximity")
        if not motion or not face.min_tip_speed <= features.mean_tip_speed <= face.max_tip_speed:
            return Decision(False, "mouth_motion")
        score = (features.near_ratio + features.valid_ratio
                 + min(1.0, features.tip_reversals / 4)) / 3
        return Decision(True, "mouth_pattern", score)


class NailAnalysis:
    def __init__(self, config: HabitConfig) -> None:
        self.window = TimeWindow[MouthSample](config.face.window_s)
        self.last_valid: float | None = None

    def clear(self) -> None:
        self.window.clear()
        self.last_valid = None

    def _continuous_approach(self, now: float, sample: MouthSample, near_limit: float, max_gap: float):
        cutoff = now - self.window.seconds
        latest = [(now, sample.position)]
        motion = []
        later, current = now, sample
        # The last item is the current sample. Keep one earlier point at the window boundary.
        previous = reversed(self.window.samples)
        next(previous)
        for t, value in previous:
            gap = later - t
            if (value is None or value.fingertip != sample.fingertip or value.distance > near_limit
                    or gap > max_gap + 1e-9):
                break
            dt = later - max(t, cutoff)
            motion.append((dt, gap, value, current))
            if t <= cutoff:
                fraction = dt / gap
                position = tuple(b + (a - b) * fraction for a, b in zip(value.position, current.position))
                latest.append((cutoff, position))
                break
            latest.append((t, value.position))
            later, current = t, value
        latest.reverse()
        return latest, motion

    def observe(self, now: float, sample: MouthSample | None, missing_reason: str,
                config: HabitConfig, classifier: NailClassifier) -> tuple[Decision, dict]:
        if self.last_valid is not None and now - self.last_valid + 1e-9 >= config.lost_s:
            self.clear()
        if sample is not None:
            self.last_valid = now
        self.window.append(now, sample)

        intervals = list(self.window.intervals(now, config.max_gap_s))
        valid = sum(dt for dt, *_ in intervals)
        ratio = min(1.0, valid / config.face.window_s)
        near_limit = config.face.mouth_distance * config.sensitivity
        near = sum(dt for dt, _, a, b in intervals if max(a.distance, b.distance) <= near_limit)
        debug = {"distance": sample.distance if sample is not None else None,
                 "valid_ratio": ratio, "near_seconds": near, "near_ratio": near / valid if valid else 0.0}
        if sample is None:
            return Decision(None, missing_reason), debug
        if sample.distance > near_limit:
            return Decision(False, "mouth_away"), debug
        yunet = sample.aperture is None
        if yunet:
            # Use the uninterrupted approach of the current fingertip for motion and dwell.
            latest, near_motion = self._continuous_approach(now, sample, near_limit, config.max_gap_s)
            dwell = now - latest[0][0]
            debug["continuous_near_seconds"] = dwell
        if ratio + 1e-9 < config.min_valid_ratio:
            return Decision(None, "mouth_window"), debug
        if yunet:
            if dwell + 1e-9 < config.face.window_s * config.face.min_near_ratio:
                return Decision(None, "mouth_dwell"), debug
            positions = [latest]
            opening_range = mean_opening = None
        else:
            near_motion = [(dt, gap, a, b) for dt, gap, a, b in intervals
                           if a.fingertip == b.fingertip and max(a.distance, b.distance) <= near_limit]
            close_segments = []
            for segment in self.window.segments(now, config.max_gap_s):
                close_segment = []
                for t, value in segment:
                    if value.distance > near_limit or (close_segment and
                            close_segment[-1][1].fingertip != value.fingertip):
                        if close_segment:
                            close_segments.append(close_segment)
                        close_segment = []
                    if value.distance <= near_limit:
                        close_segment.append((t, value))
                if close_segment:
                    close_segments.append(close_segment)
            positions = [[(t, p.position) for t, p in segment] for segment in close_segments]
            near_apertures = [p.aperture for segment in close_segments for _, p in segment if p.aperture is not None]
            opening_range = max(near_apertures) - min(near_apertures) if near_apertures else 0.0
            opening_intervals = [(dt, a.aperture, b.aperture) for dt, _, a, b in intervals
                                 if a.aperture is not None and b.aperture is not None]
            opening_time = sum(dt for dt, *_ in opening_intervals)
            mean_opening = (sum(dt * (a + b) / 2 for dt, a, b in opening_intervals) / opening_time
                            if opening_time else None)

        motion_time = sum(dt for dt, *_ in near_motion)
        speed = (sum(dist(a.position, b.position) * (dt / gap) for dt, gap, a, b in near_motion)
                 / motion_time if motion_time else 0.0)
        reversals = max((sum(len(turning_points([(t, p[axis]) for t, p in segment],
                                                   config.face.tip_reversal_distance))
                             for segment in positions) for axis in (0, 1)), default=0)
        cover_seconds = sum(dt for dt, _, a, b in intervals
                            if max(a.distance, b.distance) <= near_limit and (a.covered or b.covered))
        features = NailFeatures(
            mean_distance=sum(dt * (a.distance + b.distance) / 2 for dt, _, a, b in intervals) / valid,
            min_distance=min(min(a.distance, b.distance) for _, _, a, b in intervals),
            near_seconds=near, near_ratio=near / valid, mean_tip_speed=speed, tip_reversals=reversals,
            mean_lip_opening=mean_opening,
            lip_opening_range=opening_range, valid_ratio=ratio,
            cover_ratio=cover_seconds / near if near else 0.0,
        )
        debug.update({key: value for key, value in asdict(features).items() if value is not None})
        return classifier.classify(features, config), debug


class TouchAnalysis:
    def __init__(self) -> None:
        self.previous: tuple[float, TouchSample, float] | None = None

    def clear(self) -> None:
        self.previous = None

    def observe(self, now: float, sample: HandObservation | None, missing_reason: str,
                config: HabitConfig) -> tuple[Decision, dict]:
        old, self.previous = self.previous, None
        if sample is None:
            return Decision(None, missing_reason), {}
        contact = sample.touch
        if contact is None:
            return Decision(False, "face_away"), {}
        self.previous = (now, contact, now)
        debug = {"region": contact.region, "tip_speed": None, "dwell_seconds": 0.0,
                 "zone_distance": contact.distance}
        if old is None:
            return Decision(False, "face_settling"), debug
        observed_at, previous_contact, started_at = old
        elapsed = now - observed_at
        if (previous_contact.zone != contact.zone or previous_contact.fingertip != contact.fingertip
                or elapsed > config.max_gap_s + 1e-9):
            return Decision(False, "face_settling"), debug
        speed = dist(previous_contact.position, contact.position) / elapsed
        debug["tip_speed"] = speed
        if speed > config.face.touch_max_speed:
            return Decision(False, "face_motion"), debug
        self.previous = (now, contact, started_at)
        debug["dwell_seconds"] = now - started_at
        return Decision(True, "face_dwell", 0.65 + 0.35 * (1 - speed / config.face.touch_max_speed)), debug
