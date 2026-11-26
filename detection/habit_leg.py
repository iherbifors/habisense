"""Independent hip-relative, time-based motion analysis for each leg."""

from dataclasses import dataclass
from math import exp, hypot
from statistics import median

from config.habits import HabitConfig
from detection.habit_events import Decision
from detection.habit_motion import TimeWindow, cycle_periods, period_statistics, turning_points
from detection.landmarks import LEG_JOINTS, TrackingResult


AXES = ("knee_y", "ankle_x", "ankle_y", "heel_x", "heel_y", "foot_x", "foot_y")
SAMPLES_PER_CYCLE = 3.5


@dataclass(frozen=True)
class LegSample:
    offsets: tuple[float, ...]
    hip: tuple[float, float]
    shoulder: tuple[float, float]
    scale: float


@dataclass(frozen=True)
class AxisMotion:
    amplitude: float
    travel: float
    reversals: int
    frequency: float | None
    period_variation: float | None
    cycle_times: tuple[float, ...]


def _motion(segments: list[list[tuple[float, LegSample]]], axis: int, swing: float) -> AxisMotion:
    low, high, travel, reversals = float("inf"), float("-inf"), 0.0, 0
    periods = []
    for segment in segments:
        samples = [(t, value.offsets[axis]) for t, value in segment]
        values = [value for _, value in samples]
        low, high = min(low, min(values)), max(high, max(values))
        travel += sum(abs(after - before) for before, after in zip(values, values[1:]))
        turns = turning_points(samples, swing)
        reversals += len(turns)
        periods.extend(cycle_periods(turns))
    frequency, variation = (period_statistics([p for _, p, _ in periods])
                            if len(periods) >= 2 else (None, None))
    return AxisMotion(high - low if segments else 0.0, travel, reversals, frequency, variation,
                      tuple(t for t, _, direction in periods if direction == 1))


def _body_travel(samples: list[LegSample]) -> float:
    scale = median(value.scale for value in samples)

    def extent(points: list[tuple[float, float]]) -> float:
        x, y = zip(*points)
        return hypot(max(x) - min(x), max(y) - min(y)) / scale

    return max(extent([p.hip for p in samples]), extent([p.shoulder for p in samples]),
               (max(p.scale for p in samples) - min(p.scale for p in samples)) / scale)


class LegAnalysis:
    def __init__(self, side: str, config: HabitConfig) -> None:
        self.side = side
        self.window = TimeWindow[LegSample](config.leg.window_s)
        self.last_valid: float | None = None
        self.previous_offsets: tuple[float, ...] | None = None
        self.preferred_axis: str | None = None

    def clear(self) -> None:
        self.window.clear()
        self.last_valid = None
        self.previous_offsets = None
        self.preferred_axis = None

    def _sample(self, result: TrackingResult, min_torso_px: float) -> tuple[LegSample | None, str]:
        points = {name: result.pose.get(f"{self.side}_{name}") for name in (*LEG_JOINTS, "shoulder")}
        if not all(points[name] is not None and points[name].is_usable() for name in LEG_JOINTS):
            return None, "leg_landmarks"
        shoulder = points["shoulder"]
        if shoulder is None or not shoulder.is_usable():
            return None, "torso_landmarks"
        width, height = result.image_size
        hip = px, py = (points["hip"].x * width, points["hip"].y * height)
        shoulder_xy = (shoulder.x * width, shoulder.y * height)
        scale = hypot(px - shoulder_xy[0], py - shoulder_xy[1])
        if scale < min_torso_px:
            return None, "torso_too_small"

        offsets = tuple(offset for name in LEG_JOINTS[1:] for offset in (
            (points[name].x * width - px) / scale, (points[name].y * height - py) / scale))
        # The knee contributes vertical motion. Distal joints contribute both axes.
        return LegSample(offsets[1:], hip, shoulder_xy, scale), ""

    def observe(self, now: float, result: TrackingResult, config: HabitConfig) -> tuple[Decision, dict]:
        leg = config.leg
        if self.last_valid is not None and now - self.last_valid + 1e-9 >= config.lost_s:
            self.clear()
        sample, reason = self._sample(result, leg.min_torso_px)
        if sample is None:
            self.previous_offsets = None
        else:
            offsets = sample.offsets
            if (self.previous_offsets is not None and self.last_valid is not None
                    and now - self.last_valid <= config.max_gap_s + 1e-9):
                alpha = 1 - exp(-(now - self.last_valid) / leg.ema_s)
                offsets = tuple(old + alpha * (new - old)
                                for old, new in zip(self.previous_offsets, offsets))
                sample = LegSample(offsets, sample.hip, sample.shoulder, sample.scale)
            self.previous_offsets, self.last_valid = offsets, now
        self.window.append(now, sample)

        intervals = list(self.window.intervals(now, config.max_gap_s))
        valid_ratio = min(1.0, sum(dt for dt, *_ in intervals) / leg.window_s)
        sample_rate = len(intervals) / sum(gap for _, gap, *_ in intervals) if intervals else 0.0
        max_gap = max((gap for _, gap, *_ in intervals), default=0.0)
        safe_hz = min(sample_rate / SAMPLES_PER_CYCLE, 1 / (2.5 * max_gap)) if max_gap else 0.0
        debug = {"valid_ratio": valid_ratio, "sample_fps": sample_rate, "reliable_hz": safe_hz}
        if sample is None:
            return Decision(None, reason), debug
        # Inspect incoming frame times even when large gaps left no valid intervals.
        frames = self.window.samples
        if len(frames) >= 3:
            mean_gap = (frames[-1][0] - frames[0][0]) / (len(frames) - 1)
            if mean_gap > min(config.max_gap_s, 1 / (leg.min_hz * SAMPLES_PER_CYCLE)) + 1e-9:
                return Decision(None, "low_fps"), debug
        if valid_ratio + 1e-9 < config.min_valid_ratio:
            return Decision(None, "leg_window"), debug
        if safe_hz < leg.min_hz:
            return Decision(None, "low_fps"), debug

        segments = self.window.segments(now, config.max_gap_s)
        min_amplitude = leg.min_amplitude / config.sensitivity
        axes = {name: _motion(segments, i, min_amplitude * 0.55) for i, name in enumerate(AXES)}
        body_motion = _body_travel([value for segment in segments for _, value in segment])
        ranked = sorted(axes, key=lambda name: axes[name].amplitude, reverse=True)
        if self.preferred_axis in ranked:
            ranked.remove(self.preferred_axis)
            ranked.insert(0, self.preferred_axis)
        chosen = ranked[0]
        match = False
        unreliable = False
        reason = "leg_not_repetitive"
        for name in ranked:
            motion = axes[name]
            hz = motion.frequency
            if not min_amplitude <= motion.amplitude <= leg.max_amplitude or hz is None or hz < leg.min_hz:
                continue
            if motion.amplitude < body_motion * leg.min_relative_motion:
                reason = "body_motion"
                continue
            if hz > safe_hz:
                unreliable = True
                continue
            if hz > leg.max_hz or motion.period_variation > leg.max_period_variation:
                continue
            chosen, match = name, True
            self.preferred_axis = chosen
            break
        selected = axes[chosen]
        debug.update(
            axis=chosen, knee_amplitude=axes["knee_y"].amplitude,
            ankle_amplitude=max(axes["ankle_x"].amplitude, axes["ankle_y"].amplitude),
            foot_amplitude=max(axes["foot_x"].amplitude, axes["foot_y"].amplitude),
            amplitude=selected.amplitude, travel=selected.travel, reversals=selected.reversals,
            frequency_hz=selected.frequency, period_variation=selected.period_variation,
            torso_motion=body_motion,
        )
        if match:
            score = (valid_ratio + (1 - selected.period_variation)
                     + min(1.0, selected.amplitude / (2 * min_amplitude))) / 3
            return Decision(True, "leg_rhythm", score, cycle_times=selected.cycle_times,
                            cycle_axis=chosen), debug
        if unreliable:
            return Decision(None, "low_fps"), debug
        return Decision(False, reason), debug
