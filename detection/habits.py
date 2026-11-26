"""Coordinate-only session monitor used by the stage 3 test mode."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from config.habits import HABIT_KEYS, HabitConfig, sensitivity_value
from detection.base import HabitType
from detection.geometry import Point
from detection.habit_events import Decision, Episode, HabitState, LiveHabitEvent
from detection.habit_face import (
    HandObservation, NailAnalysis, NailClassifier, RuleNailClassifier, TouchAnalysis,
    face_geometry, hand_observation,
)
from detection.habit_leg import LegAnalysis
from detection.landmarks import Handedness, HandLandmarks, TrackingResult, YuNetFace


LEG_KEYS = dict(zip(("left", "right"), HABIT_KEYS[:2]))
NAIL_KEY, TOUCH_KEY = HABIT_KEYS[2:]
HABIT_TYPES = {
    **dict.fromkeys(LEG_KEYS.values(), HabitType.LEG_SHAKING),
    NAIL_KEY: HabitType.NAIL_BITING,
    TOUCH_KEY: HabitType.FACE_TOUCHING,
}
HABIT_SIDES = {LEG_KEYS["left"]: ("left",), LEG_KEYS["right"]: ("right",),
               NAIL_KEY: ("left", "right"), TOUCH_KEY: ("left", "right")}
SIDES = ("left", "right")
RECENT_EVENT_LIMIT = 32
EventObserver = Callable[[LiveHabitEvent, datetime, bool], None]


@dataclass(frozen=True)
class HabitFrame:
    zones: tuple[tuple[Point, float], ...] = ()
    distances: tuple[tuple[Point, Point, float], ...] = ()


class HabitMonitor:
    """One session, serialized by the camera service. All inputs are current observations."""

    def __init__(self, config: HabitConfig, *, nail_classifier: NailClassifier | None = None,
                 event_observer: EventObserver | None = None,
                 sensitivities: dict[str, float] | None = None) -> None:
        self.config = config
        self.sensitivities = dict(sensitivities or {})
        self._set_analysis_configs()
        self.nail_classifier = nail_classifier if nail_classifier is not None else RuleNailClassifier()
        self.event_observer = event_observer
        self.new_session()

    def _set_analysis_configs(self) -> None:
        self._analysis_configs = {
            key: replace(self.config, sensitivity=self.sensitivities[key]) if key in self.sensitivities
            else self.config for key in HABIT_KEYS
        }

    def new_session(self) -> None:
        self.episodes = {key: {side: Episode(HABIT_TYPES[key], side) for side in sides}
                         for key, sides in HABIT_SIDES.items()}
        self._recent: deque[LiveHabitEvent] = deque(maxlen=RECENT_EVENT_LIMIT)
        self.legs = {side: LegAnalysis(side, self.config) for side in SIDES}
        self.nails = {side: NailAnalysis(self.config) for side in SIDES}
        self.touches = {side: TouchAnalysis() for side in SIDES}
        self.oral_entry: dict[str, float] = {}
        self.mouth_touch_events: dict[str, str] = {}
        self.debug = {key: {} for key in HABIT_KEYS}
        self.face_debug: dict = {}
        self.anchor_ms: int | None = None
        self.anchor_utc: datetime | None = None
        self.last_ms: int | None = None

    @property
    def completed_events(self) -> tuple[LiveHabitEvent, ...]:
        return tuple(self._recent)

    @property
    def active_events(self) -> tuple[LiveHabitEvent, ...]:
        return tuple(episode.event for group in self.episodes.values() for episode in group.values()
                     if episode.event is not None and episode.counted)

    def reset_statistics(self) -> None:
        self._recent.clear()
        for group in self.episodes.values():
            for episode in group.values():
                episode.reset_statistics()

    def _finish(self, episode: Episode, reason: str) -> None:
        counted = episode.counted
        event = episode.finish(reason)
        if event is not None:
            self._publish_end(event, counted)

    def _publish_end(self, event: LiveHabitEvent, counted: bool) -> None:
        if counted and event.status != "reclassified":
            self._recent.append(event)
        if self.event_observer is not None:
            self.event_observer(event, event.ended_at, False)

    def _clear_features(self, key: str) -> None:
        self.debug[key] = {}
        if key in LEG_KEYS.values():
            for side in HABIT_SIDES[key]:
                self.legs[side].clear()
        elif key == NAIL_KEY:
            self.oral_entry.clear()
            for analysis in self.nails.values():
                analysis.clear()
        else:
            self.mouth_touch_events.clear()
            for analysis in self.touches.values():
                analysis.clear()

    def finish(self, reason: str) -> None:
        for key, group in self.episodes.items():
            for episode in group.values():
                self._finish(episode, reason)
            self._clear_features(key)
        self.face_debug = {}

    def configure(self, changes: dict) -> None:
        if not isinstance(changes, dict) or not changes or set(changes) - {"sensitivity", "enabled"}:
            raise ValueError("sensitivity 또는 enabled 설정을 지정하세요.")
        sensitivity = sensitivity_value(changes.get("sensitivity", self.config.sensitivity))
        enabled = {key: key in self.config.enabled for key in HABIT_KEYS}
        updates = changes.get("enabled", {})
        if (not isinstance(updates, dict) or set(updates) - enabled.keys()
                or any(type(value) is not bool for value in updates.values())):
            raise ValueError("enabled는 행동 이름과 true/false의 매핑이어야 합니다.")
        enabled.update(updates)
        new = replace(self.config, sensitivity=sensitivity,
                      enabled=tuple(key for key in HABIT_KEYS if enabled[key]))
        for key in HABIT_KEYS:
            if (key in new.enabled) != (key in self.config.enabled):
                for episode in self.episodes[key].values():
                    self._finish(episode, "enabled" if key in new.enabled else "disabled")
                self._clear_features(key)
        if sensitivity != self.config.sensitivity or ("sensitivity" in changes and self.sensitivities):
            self.sensitivities.clear()
            for group in self.episodes.values():
                for episode in group.values():
                    episode.candidate_at = None
        self.config = new
        self._set_analysis_configs()
        if NAIL_KEY not in new.enabled and TOUCH_KEY not in new.enabled:
            self.face_debug = {}

    def _update(self, key: str, side: str, now: float, decision: Decision, debug: dict) -> None:
        self.debug[key][side] = debug
        episode = self.episodes[key][side]
        counted = episode.counted
        for event in episode.update(now, decision, self.config, self.anchor_utc):
            self._publish_end(event, counted)
        if self.event_observer is not None and decision.matched is True and episode.event is not None:
            self.event_observer(episode.event, episode.last_observed_at, True)

    def _advance_clock(self, timestamp_ms: int) -> float:
        if self.last_ms is not None and timestamp_ms <= self.last_ms:
            raise ValueError("습관 추적 타임스탬프는 프레임마다 증가해야 합니다.")
        if self.anchor_ms is None:
            self.anchor_ms, self.anchor_utc = timestamp_ms, datetime.now(UTC)
        now = (timestamp_ms - self.anchor_ms) / 1_000
        if self.last_ms is not None:
            gap = (timestamp_ms - self.last_ms) / 1_000
            if gap > self.config.max_gap_s + 1e-9:
                previous = (self.last_ms - self.anchor_ms) / 1_000
                for key in self.config.enabled:
                    for side in self.episodes[key]:
                        self._update(key, side, previous, Decision(None, "frame_gap"), {})
                self.oral_entry.clear()
                if gap + 1e-9 >= self.config.lost_s:
                    for key in self.config.enabled:
                        self._clear_features(key)
        self.last_ms = timestamp_ms
        return now

    def process(self, result: TrackingResult) -> HabitFrame:
        now = self._advance_clock(result.timestamp_ms)
        config = self.config
        for side, key in LEG_KEYS.items():
            if key in config.enabled:
                self._update(key, side, now, *self.legs[side].observe(now, result, self._analysis_configs[key]))

        nail, touch = NAIL_KEY in config.enabled, TOUCH_KEY in config.enabled
        yunet = isinstance(result.face, YuNetFace)
        if not (nail or touch or yunet):
            return HabitFrame()
        face, face_reason = face_geometry(result, config.face)
        if face is None:
            self.face_debug = {}
            for side in SIDES:
                self._analyze_hand(side, now, None, face_reason, nail, touch)
            return HabitFrame()

        touch_config = self._analysis_configs[TOUCH_KEY]
        zones = face.zone_circles(config.face.touch_radius_scale * touch_config.sensitivity)
        if not (nail or touch):
            return HabitFrame(zones)
        self.face_debug = {"eye_distance_px": face.eye_distance, "roll_degrees": face.roll_degrees,
                           "nose_offset": face.nose_offset}
        hands: dict[Handedness, list[HandLandmarks]] = {}
        for hand in result.hands:
            if hand.handedness != Handedness.UNKNOWN and (hand.handedness_score is None
                                                           or hand.handedness_score >= 0.5):
                hands.setdefault(hand.handedness, []).append(hand)
        distances = []
        nail_config = self._analysis_configs[NAIL_KEY]
        for side in SIDES:
            options = hands.get(Handedness(side), [])
            sample = (hand_observation(result, face, options[0], nail_config, nail=nail, touch=touch,
                                       touch_sensitivity=touch_config.sensitivity)
                      if len(options) == 1 else None)
            reason = "hand_landmarks" if sample is None else "lip_landmarks"
            self._analyze_hand(side, now, sample, reason, nail, touch)
            if sample is not None and sample.connection is not None:
                distances.append((*sample.connection, sample.mouth.distance))
        return HabitFrame(zones, tuple(distances))

    def _analyze_hand(self, side: str, now: float, sample: HandObservation | None,
                      reason: str, nail: bool, touch: bool) -> None:
        nail_active = nail_pending = False
        if nail:
            config = self._analysis_configs[NAIL_KEY]
            mouth = sample.mouth if sample is not None else None
            decision, debug = self.nails[side].observe(now, mouth, reason, config, self.nail_classifier)
            self._update(NAIL_KEY, side, now, decision, debug)
            if mouth is not None and mouth.distance <= config.face.mouth_distance * config.sensitivity:
                entered = self.oral_entry.setdefault(side, now)
                nail_pending = now - entered < self.config.face.window_s
            else:
                self.oral_entry.pop(side, None)
            nail_episode = self.episodes[NAIL_KEY][side]
            nail_active = nail_episode.event is not None
            nail_pending = nail_pending or nail_episode.state == HabitState.CANDIDATE
        if touch:
            decision, debug = self.touches[side].observe(now, sample, reason, self._analysis_configs[TOUCH_KEY])
            episode = self.episodes[TOUCH_KEY][side]
            previous = episode.event
            in_mouth_region = debug.get("region") == "mouth"
            mouth_touch = previous is not None and self.mouth_touch_events.get(side) == previous.event_id
            if in_mouth_region:
                if nail_active:
                    if mouth_touch:
                        # The same continuous mouth contact now has a more specific classification.
                        if episode.counted:
                            episode.count -= 1
                        self._finish(episode, "nail_priority")
                    decision = Decision(False, "nail_priority")
                elif nail_pending and mouth_touch and not decision.matched:
                    decision = Decision(None, "nail_priority")
                elif nail_pending and previous is None:
                    decision = Decision(False, "nail_priority")
            self._update(TOUCH_KEY, side, now, decision, debug)
            if episode.event is None or (not in_mouth_region and decision.matched):
                self.mouth_touch_events.pop(side, None)
            elif in_mouth_region and previous is None:
                self.mouth_touch_events[side] = episode.event.event_id

    def snapshot(self) -> dict:
        behaviors = {}
        state_order = {HabitState.DETECTED: 0, HabitState.CANDIDATE: 1,
                       HabitState.NORMAL: 3, HabitState.UNKNOWN: 4}
        def state_rank(episode: Episode) -> int:
            if episode.state == HabitState.UNKNOWN and episode.event is not None:
                return 2
            return state_order[episode.state]

        for key, group in self.episodes.items():
            enabled = key in self.config.enabled
            primary = min(group.values(), key=state_rank)
            details = {side: {"state": episode.state,
                              "reason": episode.reason if enabled else "disabled",
                              "event_id": episode.event.event_id if episode.event else None,
                              "duration_seconds": round(episode.event.duration_seconds, 3) if episode.event else 0,
                              "debug": self.debug[key].get(side, {})}
                       for side, episode in group.items()}
            behaviors[key] = {
                "enabled": enabled, "state": primary.state, "reason": primary.reason if enabled else "disabled",
                "duration_seconds": max(item["duration_seconds"] for item in details.values()),
                "count": sum(episode.count for episode in group.values()),
                "repetitions": sum(episode.repetitions for episode in group.values()),
                "sides": details,
            }
        recent = sorted((*self.completed_events, *self.active_events), key=lambda event: event.detected_at, reverse=True)
        return {
            "behaviors": behaviors, "face_debug": self.face_debug,
            "settings": {"sensitivity": self.config.sensitivity,
                         "enabled": {key: key in self.config.enabled for key in HABIT_KEYS}},
            "recent_events": [event.as_json() for event in recent[:RECENT_EVENT_LIMIT]],
        }
