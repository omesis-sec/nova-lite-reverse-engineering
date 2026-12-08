"""Compare equivalent voltage ranges across discharge cycles."""

from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Literal

from .estimate import active_time_between, cycles
from .model import Reading

HIGH, LOW, BASELINE_CYCLES = 80, 30, 3


@dataclass(frozen=True)
class Health:
    status: Literal["collecting", "ok"]
    cycles: int
    baseline_seconds: float | None
    recent_seconds: float | None
    ratio: float | None


def health(readings: Iterable[Reading]) -> Health:
    durations = []
    for discharge in cycles(readings):
        duration = active_time_between(discharge, HIGH, LOW)
        if duration is not None and duration > 0:
            durations.append(duration)
    baseline = median(durations[:BASELINE_CYCLES]) if len(durations) >= BASELINE_CYCLES else None
    recent = median(durations[max(BASELINE_CYCLES, len(durations) - 3):]) if len(durations) > BASELINE_CYCLES else None
    return Health(
        "ok" if recent is not None else "collecting",
        len(durations), baseline, recent,
        recent / baseline if recent is not None and baseline is not None else None,
    )
