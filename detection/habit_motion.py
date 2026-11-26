"""Bounded time windows and noise-tolerant turning points for habit features."""

from collections import deque
from itertools import pairwise
from statistics import median
from typing import Generic, TypeVar


T = TypeVar("T")
MAX_WINDOW_SAMPLES = 512


class TimeWindow(Generic[T]):
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.samples: deque[tuple[float, T | None]] = deque(maxlen=MAX_WINDOW_SAMPLES)

    def append(self, now: float, value: T | None) -> None:
        self.samples.append((now, value))
        cutoff = now - self.seconds
        # Retain one point before the boundary for interval weighting.
        while len(self.samples) > 1 and self.samples[1][0] <= cutoff:
            self.samples.popleft()

    def clear(self) -> None:
        self.samples.clear()

    def intervals(self, now: float, max_gap: float):
        cutoff = now - self.seconds
        for (before, previous), (after, current) in pairwise(self.samples):
            elapsed = after - before
            if previous is not None and current is not None and elapsed <= max_gap + 1e-9:
                yield after - max(before, cutoff), elapsed, previous, current

    def segments(self, now: float, max_gap: float) -> list[list[tuple[float, T]]]:
        segments = []
        current = []
        for timestamp, sample in self.samples:
            if timestamp < now - self.seconds:
                continue
            if sample is None or (current and timestamp - current[-1][0] > max_gap + 1e-9):
                if current:
                    segments.append(current)
                current = []
            if sample is not None:
                current.append((timestamp, sample))
        if current:
            segments.append(current)
        return segments


def turning_points(samples: list[tuple[float, float]], swing: float) -> list[tuple[float, int]]:
    """Return peak times after movement reverses by at least the given swing."""
    if not samples:
        return []
    extreme_time, extreme = samples[0]
    direction = 0
    turns = []
    for timestamp, value in samples[1:]:
        delta = value - extreme
        if not direction:
            if abs(delta) >= swing:
                direction = 1 if delta > 0 else -1
                extreme_time, extreme = timestamp, value
        elif delta * direction > 0:
            extreme_time, extreme = timestamp, value
        elif delta * direction <= -swing:
            turns.append((extreme_time, direction))
            direction = -direction
            extreme_time, extreme = timestamp, value
    return turns


def cycle_periods(turns: list[tuple[float, int]]) -> list[tuple[float, float, int]]:
    return [(end, end - start, direction) for (start, _), (end, direction) in zip(turns, turns[2:])]


def period_statistics(periods: list[float]) -> tuple[float, float]:
    middle = median(periods)
    deviation = max(abs(p - middle) for p in periods) / middle
    return 1 / middle, deviation
