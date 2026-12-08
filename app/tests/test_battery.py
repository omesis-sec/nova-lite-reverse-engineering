"""Deterministic battery histories, persistence, and runtime checks."""

from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from novalite.battery import (
    BASELINE_CYCLES, HIGH, LOW, Discharge, Health, Reading, Remaining, Segment,
    Store, active_time_between, cycles, health, remaining, segments, smooth,
)


BATTERY_ROOT = Path(__file__).resolve().parents[1] / "src" / "novalite" / "battery"
# Seconds per point, indexed from the lowest voltage band to the highest.
BAND_RATES = (20, 35, 55, 90, 150, 180, 140, 100, 60, 30)


def voltage_percent(active: float, capacity: float = 1.0) -> float:
    """A nonlinear voltage curve, independent of wall-clock gaps."""
    for band in reversed(range(10)):
        duration = BAND_RATES[band] * 10 * capacity
        if active <= duration:
            return (band + 1) * 10 - active / (BAND_RATES[band] * capacity)
        active -= duration
    return 0.0


def simulated(
    start: float = 0, capacity: float = 1.0, seed: int = 0,
    noise: bool = True, gap_at: int | None = None,
) -> list[Reading]:
    rng = random.Random(seed)
    duration = sum(BAND_RATES) * 10 * capacity
    result = []
    for index, active in enumerate(range(0, int(duration) + 31, 30)):
        percent = round(voltage_percent(active, capacity))
        if noise:
            percent += rng.choice((-2, -1, 0, 0, 0, 1, 2))
        percent = min(100, max(0, percent))
        gap = 7200 if gap_at is not None and index >= gap_at else 0
        result.append(Reading(start + active + gap, percent, False))
    # A short stable tail makes reaching zero unambiguous under median filtering.
    for _ in range(5):
        result.append(Reading(result[-1].ts + 30, 0, False))
    return result


def history(capacities: list[float], noise: bool = True) -> list[Reading]:
    result = []
    start = 0.0
    for index, capacity in enumerate(capacities):
        result.extend(simulated(start, capacity, index, noise))
        start = result[-1].ts + 30
        result.append(Reading(start, 5, True))
        start += 3600
    return result


def test_reading_and_segment_properties():
    reading = Reading(10.5, 75, False)
    with pytest.raises(FrozenInstanceError):
        reading.percent = 60
    segment = Segment((reading, Reading(40.5, 74, False)))
    assert (segment.start, segment.end, segment.duration, segment.charging) == (
        10.5, 40.5, 30, False,
    )
    assert Segment((reading,)).duration == 0
    with pytest.raises(ValueError):
        Segment(())


def test_segments_preserve_order_and_split_every_boundary():
    readings = [
        Reading(0, 80, False), Reading(120, 79, False),
        Reading(241, 78, False), Reading(240, 78, False),
        Reading(240, 77, False), Reading(270, 80, True),
        Reading(300, 100, False),
    ]
    result = segments(iter(readings))
    assert [len(segment.readings) for segment in result] == [2, 1, 2, 1, 1]
    assert [r for segment in result for r in segment.readings] == readings
    assert len(segments(readings[:2], max_gap=119)) == 2
    assert segments([]) == []
    with pytest.raises(ValueError):
        segments([], max_gap=-1)


def test_store_order_bounds_replacement_and_reopen():
    with tempfile.TemporaryDirectory(dir=BATTERY_ROOT) as directory:
        path = Path(directory) / "nested" / "battery.sqlite"
        with Store(path) as store:
            assert store.readings() == []
            store.add(Reading(30, 70, False))
            store.add(Reading(10, 90, False))
            store.add(Reading(20, 80, False))
            store.add(Reading(20, 81, True))
            assert store.readings() == [
                Reading(10, 90, False), Reading(20, 81, True), Reading(30, 70, False),
            ]
            assert store.readings(since=20, until=20) == [Reading(20, 81, True)]
            assert len(store.readings(until=20)) == 2
            assert len(store.readings(since=20)) == 2
            assert store.readings(since=30, until=10) == []
            for percent in (-1, 101):
                with pytest.raises(ValueError):
                    store.add(Reading(40, percent, False))
            store.add(Reading(40, 0, False))
            store.add(Reading(50, 100, True))
        with Store(path) as store:
            assert len(store.readings()) == 5
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_store_committed_reading_survives_abrupt_process_exit():
    with tempfile.TemporaryDirectory(dir=BATTERY_ROOT) as directory:
        path = Path(directory) / "battery.sqlite"
        script = "\n".join([
            "import os, sys",
            "sys.path.insert(0, sys.argv[1])",
            "from novalite.battery import Reading, Store",
            "store = Store(sys.argv[2])",
            "store.add(Reading(10, 42, False))",
            "store._db.execute('BEGIN IMMEDIATE')",
            "store._db.execute('INSERT INTO readings VALUES (20, 20, 0)')",
            "os._exit(0)",
        ])
        subprocess.run(
            [sys.executable, "-B", "-c", script, str(BATTERY_ROOT.parents[1]), str(path)],
            check=True, timeout=10,
        )
        with Store(path) as store:
            assert store.readings() == [Reading(10, 42, False)]


def test_smoothing_medians_and_segment_isolation():
    readings = [Reading(index * 30, percent, False)
                for index, percent in enumerate((90, 89, 20, 88, 87))]
    assert [r.percent for r in smooth(readings, 3)] == [90, 89, 88, 87, 88]
    assert smooth(readings, 1) == readings
    assert [r.percent for r in smooth(readings, 2)] == [90, 54, 54, 88, 87]
    separate = [Reading(0, 20, False), Reading(300, 80, False),
                Reading(330, 10, True), Reading(320, 100, False)]
    assert smooth(separate, 99) == separate
    assert smooth([]) == []
    for window in (0, -1, 1.5):
        with pytest.raises(ValueError):
            smooth(readings, window)


def test_cycles_join_idle_gaps_and_detect_hidden_recharge():
    readings = [Reading(0, 80, False), Reading(30, 79, False),
                Reading(600, 78, False), Reading(630, 77, False),
                Reading(1200, 90, False), Reading(1230, 89, False)]
    result = cycles(readings)
    assert len(result) == 2
    assert [len(d.segments) for d in result] == [2, 1]
    assert result[0].duration == 60
    assert len(cycles([Reading(0, 80, False), Reading(300, 87, False)])) == 1
    assert len(cycles([Reading(0, 80, False), Reading(300, 88, False)])) == 2


def test_charge_and_completed_charge_both_end_previous_discharge():
    observed = [Reading(0, 50, False), Reading(30, 49, False),
                Reading(60, 55, True), Reading(90, 90, True),
                Reading(120, 100, False), Reading(150, 100, False)]
    assert len(cycles(observed)) == 2
    assert cycles(observed)[-1].segments[0].readings[0].percent == 100
    assert len(cycles([Reading(0, 40, False), Reading(3600, 100, False)])) == 2
    assert cycles([Reading(0, 50, True)]) == []


def test_active_time_interpolates_and_ignores_idle_time():
    discharge = Discharge((
        Segment((Reading(0, 90, False), Reading(100, 70, False))),
        Segment((Reading(1000, 70, False), Reading(1100, 20, False))),
    ))
    assert active_time_between(discharge, 80, 30) == pytest.approx(130)
    # A threshold crossed inside a gap has zero gap duration.
    across_gap = Discharge((Segment((Reading(0, 82, False),)),
                            Segment((Reading(500, 78, False), Reading(600, 28, False)))))
    assert active_time_between(across_gap, 80, 30) == pytest.approx(96)
    with pytest.raises(ValueError):
        active_time_between(discharge, 30, 80)


def test_active_time_requires_coverage_and_rejects_unobserved_use():
    def measure(start, end):
        discharge = Discharge((Segment((Reading(0, start, False), Reading(100, end, False))),))
        return active_time_between(discharge, 80, 30)

    assert measure(79, 30) == 100
    assert measure(78, 30) is None
    assert measure(90, 31) is None
    assert measure(90, 30) is not None
    for drop, expected in ((5, True), (6, False)):
        discharge = Discharge((
            Segment((Reading(0, 90, False), Reading(100, 70, False))),
            Segment((Reading(1000, 70 - drop, False), Reading(1100, 20, False))),
        ))
        assert (active_time_between(discharge, 80, 30) is not None) == expected


def test_health_empty_and_reference_collection():
    assert (HIGH, LOW, BASELINE_CYCLES) == (80, 30, 3)
    assert health([]) == Health("collecting", 0, None, None, None)
    for count in (1, 2, 3):
        result = health(history([1.0] * count))
        assert result.status == "collecting"
        assert result.cycles == count
        assert (result.baseline_seconds is not None) == (count == 3)
        assert result.recent_seconds is None
        assert result.ratio is None


@pytest.mark.parametrize("capacity", [0.8, 1.0, 1.2])
def test_health_nonlinear_noisy_curve_recovers_capacity_ratio(capacity):
    result = health(history([1.0] * 3 + [capacity] * 3))
    assert result.status == "ok"
    assert result.cycles == 6
    assert result.ratio == pytest.approx(capacity, abs=0.05)
    assert result.baseline_seconds > 0
    assert result.recent_seconds > 0


def test_health_recent_excludes_reference_and_uses_last_three():
    result = health(history([1, 1, 1, 0.5], noise=False))
    assert result.ratio == pytest.approx(0.5, abs=0.02)
    result = health(history([1, 1, 1, 0.5, 0.7, 0.8, 0.9], noise=False))
    assert result.ratio == pytest.approx(0.8, abs=0.02)


def test_idle_gap_preserves_health_and_unknown_usage_invalidates_it():
    plain = health(simulated(noise=False))
    idle = health(simulated(noise=False, gap_at=150))
    assert plain.cycles == idle.cycles == 1
    plain_seconds = active_time_between(cycles(simulated(noise=False))[0], 80, 30)
    idle_seconds = active_time_between(cycles(simulated(noise=False, gap_at=150))[0], 80, 30)
    # The sampling interval straddling the gap is also unobserved.
    assert plain_seconds - idle_seconds == pytest.approx(30)
    missing = simulated(noise=False)
    missing = missing[:130] + missing[230:]
    assert health(missing).cycles == 0


def test_remaining_empty_charging_stale_and_insufficient():
    assert remaining([], now=0) is None
    assert remaining([Reading(0, 90, True)], now=0) is None
    assert remaining([Reading(0, 90, False)], now=0) is None
    readings = [Reading(index * 30, 90 - index // 10, False) for index in range(21)]
    assert remaining(readings, now=readings[-1].ts + 301) is None
    assert remaining(readings, now=readings[-1].ts + 300) is not None
    assert remaining(readings[:10], now=270) is None
    fast = [Reading(index * 30, 90 - index, False) for index in range(8)]
    assert remaining(fast, now=210) is not None
    flat = [Reading(index * 30, 90, False) for index in range(30)]
    assert remaining(flat, now=870) is None


def test_remaining_current_rate_and_gap_exclusion():
    samples = [Reading(index * 30, 90 - index // 2, False) for index in range(41)]
    result = remaining(samples, now=1200)
    assert isinstance(result, Remaining)
    assert result.confidence == "low"
    assert result.seconds == pytest.approx(70 * 60, rel=0.08)
    gap = [Reading(r.ts + (7200 if index >= 20 else 0), r.percent, r.charging)
           for index, r in enumerate(samples)]
    with_gap = remaining(gap, now=gap[-1].ts)
    assert with_gap.seconds == pytest.approx(result.seconds, rel=0.1)
    unknown = samples[:10] + [Reading(r.ts + 7200, r.percent, False) for r in samples[30:]]
    assert remaining(unknown, now=unknown[-1].ts) is None


def test_remaining_integrates_historical_curve_and_confidence():
    for count, confidence in ((1, "medium"), (3, "high")):
        past = history([1.0] * count, noise=False)
        start = past[-1].ts + 3600
        # A fresh low-voltage segment has no current rate to extrapolate.
        current = [Reading(start, 25, False)]
        result = remaining(past + current, now=start)
        expected = 10 * BAND_RATES[0] + 10 * BAND_RATES[1] + 5 * BAND_RATES[2]
        assert result.confidence == confidence
        assert result.seconds == pytest.approx(expected, rel=0.08)
        assert remaining(past + [Reading(start, 0, False)], now=start).seconds == 0
        full = remaining(past + [Reading(start, 100, False)], now=start)
        assert full.seconds == pytest.approx(sum(BAND_RATES) * 10, rel=0.04)


def test_remaining_missing_bands_use_current_rate():
    previous = [Reading(index * 30, max(30, 100 - index), False) for index in range(71)]
    previous.append(Reading(2130, 40, True))
    current = [Reading(6000 + index * 30, 20 - index // 2, False) for index in range(21)]
    result = remaining(previous + current, now=current[-1].ts)
    smoothed = smooth(current)
    expected = smoothed[-1].percent * 600 / (smoothed[0].percent - smoothed[-1].percent)
    assert result.seconds == pytest.approx(expected)
    assert result.confidence == "low"


def test_repeated_timestamp_has_no_active_duration():
    readings = [Reading(0, 80, False), Reading(0, 79, False),
                Reading(30, 78, False), Reading(60, 77, False)]
    assert len(segments(readings)) == 1
    assert cycles(readings)[0].duration == 60


def test_two_hundred_thousand_readings_in_a_few_seconds():
    samples = [Reading(index * 30, 100 - (index % 1000) // 10, index % 1000 == 999)
               for index in range(200_000)]
    start = time.perf_counter()
    assert len(smooth(samples)) == 200_000
    assert health(samples).status == "ok"
    assert remaining(samples[:-1], now=samples[-2].ts) is not None
    assert time.perf_counter() - start < 6.0
