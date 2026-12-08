"""Timestamped battery samples and contiguous observation segments."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Reading:
    ts: float
    percent: int
    charging: bool


@dataclass(frozen=True)
class Segment:
    readings: tuple[Reading, ...]

    def __post_init__(self) -> None:
        if not self.readings:
            raise ValueError("A segment needs at least one reading")

    @property
    def start(self) -> float:
        return self.readings[0].ts

    @property
    def end(self) -> float:
        return self.readings[-1].ts

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def charging(self) -> bool:
        return self.readings[0].charging


def segments(readings: Iterable[Reading], max_gap: float = 120.0) -> list[Segment]:
    """Split in input order; equal timestamps do not split a segment."""
    if not isfinite(max_gap) or max_gap < 0:
        raise ValueError("max_gap must be finite and nonnegative")
    result: list[Segment] = []
    pending: list[Reading] = []
    for reading in readings:
        if pending:
            previous = pending[-1]
            gap = reading.ts - previous.ts
            if gap < 0 or gap > max_gap or reading.charging != previous.charging:
                result.append(Segment(tuple(pending)))
                pending = []
        pending.append(reading)
    if pending:
        result.append(Segment(tuple(pending)))
    return result
