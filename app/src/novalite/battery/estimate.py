"""Estimate active runtime from observed voltage curves."""

from bisect import bisect_left, insort
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Literal

from .model import Reading, Segment, segments


@dataclass(frozen=True)
class Discharge:
    """Smoothed, noncharging segments belonging to one discharge."""

    segments: tuple[Segment, ...]

    @property
    def duration(self) -> float:
        return sum(segment.duration for segment in self.segments)


@dataclass(frozen=True)
class Remaining:
    seconds: float
    confidence: Literal["low", "medium", "high"]


def _smooth_segment(segment: Segment, window: int) -> Segment:
    samples = segment.readings
    left = right = 0
    ordered: list[int] = []
    result: list[Reading] = []
    # Even windows put the extra sample on the right. Edges are truncated.
    before, after = (window - 1) // 2, window // 2
    for index, reading in enumerate(samples):
        next_left = max(0, index - before)
        next_right = min(len(samples), index + after + 1)
        while left < next_left:
            ordered.pop(bisect_left(ordered, samples[left].percent))
            left += 1
        while right < next_right:
            insort(ordered, samples[right].percent)
            right += 1
        percent = round(median(ordered))
        result.append(Reading(reading.ts, percent, reading.charging))
    return Segment(tuple(result))


def smooth(readings: Iterable[Reading], window: int = 5) -> list[Reading]:
    """Centered rolling median per segment, rounded to integer percentage."""
    if not isinstance(window, int) or window < 1:
        raise ValueError("window must be a positive integer")
    return [reading for segment in segments(readings)
            for reading in _smooth_segment(segment, window).readings]


def cycles(readings: Iterable[Reading]) -> list[Discharge]:
    """Join idle gaps, stopping at observed or inferred recharges."""
    result: list[Discharge] = []
    pending: list[Segment] = []
    for raw in segments(readings):
        if raw.charging:
            if pending:
                result.append(Discharge(tuple(pending)))
                pending = []
            continue
        segment = _smooth_segment(raw, 5)
        if pending and segment.readings[0].percent - pending[-1].readings[-1].percent >= 8:
            result.append(Discharge(tuple(pending)))
            pending = []
        pending.append(segment)
    if pending:
        result.append(Discharge(tuple(pending)))
    return result


def _points(discharge: Discharge) -> list[tuple[float, int]] | None:
    """Map samples to cumulative active time; reject unobserved use."""
    points: list[tuple[float, int]] = []
    elapsed = 0.0
    previous: Segment | None = None
    for segment in discharge.segments:
        if previous is not None:
            if previous.readings[-1].percent - segment.readings[0].percent > 5:
                return None
        points.extend((elapsed + reading.ts - segment.start, reading.percent)
                      for reading in segment.readings)
        elapsed += segment.duration
        previous = segment
    return points


def _crossing(points: list[tuple[float, int]], threshold: float) -> float | None:
    if points[0][1] <= threshold:
        return points[0][0]
    previous_time, previous_percent = points[0]
    for time, percent in points[1:]:
        if percent <= threshold:
            fraction = (previous_percent - threshold) / (previous_percent - percent)
            return previous_time + fraction * (time - previous_time)
        previous_time, previous_percent = time, percent
    return None


def _time_between(
    points: list[tuple[float, int]], high: float, low: float
) -> float | None:
    if not points or points[0][1] < high - 1:
        return None
    start = _crossing(points, high)
    end = _crossing(points, low)
    if start is None or end is None:
        return None
    return end - start


def active_time_between(discharge: Discharge, high: float, low: float) -> float | None:
    """Interpolate first downward crossings, excluding time in gaps."""
    if not 0 <= low < high <= 100:
        raise ValueError("thresholds must satisfy 0 <= low < high <= 100")
    points = _points(discharge)
    return None if points is None else _time_between(points, high, low)


def remaining(readings: Iterable[Reading], now: float) -> Remaining | None:
    """Integrate ten-point historical rates down to zero percent."""
    samples = list(readings)
    if not samples or samples[-1].charging or now - samples[-1].ts > 300:
        return None
    discharges = cycles(samples)
    current = _points(discharges[-1])
    rates: list[list[float]] = [[] for _ in range(10)]
    for discharge in discharges[:-1]:
        points = _points(discharge)
        if points is None:
            continue
        for band in range(10):
            duration = _time_between(points, (band + 1) * 10, band * 10)
            if duration is not None and duration > 0:
                rates[band].append(duration / 10)
    has_history = any(rates)
    elapsed = current[-1][0] if current else 0.0
    drop = current[0][1] - current[-1][1] if current else 0
    if not has_history and elapsed < 600 and drop < 3:
        return None
    fallback = elapsed / drop if elapsed > 0 and drop > 0 else None
    percent = discharges[-1].segments[-1].readings[-1].percent
    seconds = 0.0
    counts: list[int] = []
    for band in range(10):
        width = min(10, max(0, percent - band * 10))
        if not width:
            continue
        rate = median(rates[band]) if rates[band] else fallback
        if rate is None:
            return None
        seconds += width * rate
        counts.append(len(rates[band]))
    confidence: Literal["low", "medium", "high"] = "low"
    if counts and min(counts) >= 3:
        confidence = "high"
    elif any(counts):
        confidence = "medium"
    return Remaining(seconds, confidence)


@dataclass(frozen=True)
class Charge:
    """One smoothed charging segment, and when it completed, if it was seen to."""

    points: tuple[tuple[float, int], ...]
    end: float | None


def charges(readings: Iterable[Reading], max_gap: float = 120.0) -> list[Charge]:
    """Charging segments. One completes when the next reading, within max_gap, is not charging and at 100%: the controller
    forces 100% when its charger reports the end, and a battery unplugged early reads less."""
    parts = segments(readings, max_gap)
    result: list[Charge] = []
    for index, raw in enumerate(parts):
        if not raw.charging:
            continue
        after = parts[index + 1].readings[0] if index + 1 < len(parts) else None
        done = (after is not None and not after.charging and after.percent == 100
                and after.ts - raw.end <= max_gap)
        points = tuple((r.ts, r.percent) for r in _smooth_segment(raw, 5).readings)
        result.append(Charge(points, after.ts if done else None))
    return result


def _reached(points: tuple[tuple[float, int], ...], level: float) -> float | None:
    """First upward crossing, interpolated; the start when it began at or above the level."""
    if points[0][1] >= level:
        return points[0][0]
    previous_time, previous_percent = points[0]
    for time, percent in points[1:]:
        if percent >= level:
            fraction = (level - previous_percent) / (percent - previous_percent)
            return previous_time + fraction * (time - previous_time)
        previous_time, previous_percent = time, percent
    return None


def _charge_time(charge: Charge, low: int, high: int | None) -> float | None:
    """Seconds from low to high, or to completion when high is None. Only charges seen from low (one point of slack)."""
    if charge.points[0][1] > low + 1:
        return None
    start = _reached(charge.points, low)
    if high is None:
        if charge.end is None:
            return None
        stop: float | None = charge.end
        start = charge.end if start is None else start
    else:
        stop = _reached(charge.points, high)
    if start is None or stop is None or stop < start:
        return None
    return stop - start


def to_full(readings: Iterable[Reading], now: float) -> Remaining | None:
    """Time until the charge completes, from past charges.

    The way up is split at multiples of 10 below 90, and the last piece runs from 90% to the end of the charge, so that the
    slow end and any time spent at 100% before the charger stops come from what was measured. Each piece takes the median of
    the past charges that went through it. A piece below 90% with no history uses the rate of the current charge; the last
    one needs at least one completed charge."""
    samples = list(readings)
    if not samples or not samples[-1].charging or now - samples[-1].ts > 300:
        return None
    *past, current = charges(samples)
    level = current.points[-1][1]
    pieces: list[tuple[int, int | None]] = []
    low = level
    while low < 90:
        high = (low // 10 + 1) * 10
        pieces.append((low, high))
        low = high
    pieces.append((low, None))
    elapsed = current.points[-1][0] - current.points[0][0]
    rise = level - current.points[0][1]
    fallback = elapsed / rise if rise > 0 else None
    seconds = 0.0
    counts: list[int] = []
    guessed = False
    for index, (low, high) in enumerate(pieces):
        times = [t for t in (_charge_time(charge, low, high) for charge in past) if t is not None]
        if times:
            piece = median(times)
        elif high is not None and fallback is not None and (past or elapsed >= 600 or rise >= 3):
            piece, guessed = (high - low) * fallback, True
        else:
            return None
        if index == 0:
            # The current charge may have been at this level for a while, as at 100% before the charger stops.
            since = _reached(current.points, level)
            piece = max(0.0, piece - (now - since if since is not None else 0.0))
        seconds += piece
        counts.append(len(times))
    confidence: Literal["low", "medium", "high"] = "medium"
    if guessed:
        confidence = "low"
    elif min(counts) >= 3:
        confidence = "high"
    return Remaining(seconds, confidence)
