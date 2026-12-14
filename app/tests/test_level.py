"""The level shown from the dongle's readings (battery/display.py)."""
import random

from novalite.battery.display import FORGET, STEADY, Level
from novalite.device.a5 import Battery


def shown(readings, start=0.0, every=2.0, level=None):
    """The percents shown for (percent, charging) readings, one every `every` seconds; None is a reading without battery."""
    level = level or Level()
    result = []
    for index, reading in enumerate(readings):
        battery = None if reading is None else Battery(*reading)
        out = level.update(battery, start + index * every)
        result.append(None if out is None else (out.percent, out.charging))
    return result


def test_wavering_shows_one_number():
    assert shown([(p, False) for p in (46, 47, 46, 47, 46)]) == [(46, False)] * 5
    assert shown([(p, False) for p in (47, 46, 47, 46, 47)]) == [(47, False)] * 5
    assert shown([(p, True) for p in (46, 45, 46, 45, 46)]) == [(46, True)] * 5
    # two readings below in a row are not enough
    assert {p for p, _ in shown([(p, False) for p in (47, 46, 46, 47, 46, 46, 47)])} == {47}


def test_discharging_never_climbs():
    assert shown([(46, False)] + [(48, False)] * 50) == [(46, False)] * 51


def test_charging_never_drops():
    assert shown([(46, True)] + [(44, True)] * 50) == [(46, True)] * 51


def test_moves_after_steady_readings_to_the_closest():
    readings = [(50, False)] + [(48, False), (49, False), (48, False), (47, False), (49, False)]
    assert [p for p, _ in shown(readings)] == [50] * STEADY + [49]
    readings = [(50, True)] + [(52, True), (51, True), (53, True), (52, True), (51, True)]
    assert [p for p, _ in shown(readings)] == [50] * STEADY + [51]


def test_a_real_discharge_goes_down_without_coming_back():
    rng = random.Random(7)
    raw = [round(50.4 - index * 0.01 + rng.choice((-0.6, 0, 0.6))) for index in range(1000)]     # 50 to 40, every 2 s
    assert len(set(raw[:20])) > 1 and min(raw) <= 40
    out = [p for p, _ in shown([(p, False) for p in raw])]
    assert out[0] == raw[0] and out == sorted(out, reverse=True)
    assert out[-1] in (40, 41)
    assert all(a - b <= 1 for a, b in zip(out, out[1:]))
    assert all(p >= min(raw[max(0, i - 50):i + 1]) for i, p in enumerate(out))      # it does not lag far behind


def test_a_real_charge_goes_up_without_coming_back():
    rng = random.Random(8)
    raw = [round(40.6 + index * 0.01 + rng.choice((-0.6, 0, 0.6))) for index in range(1000)]
    out = [p for p, _ in shown([(p, True) for p in raw])]
    assert out == sorted(out) and out[-1] in (50, 51)


def test_charging_starting_or_stopping_shows_at_once():
    readings = [(47, False), (46, False), (48, True), (47, True), (46, False), (47, False)]
    assert shown(readings) == [(47, False), (47, False), (48, True), (48, True), (46, False), (46, False)]


def test_full_and_empty_show_at_once():
    assert shown([(97, True), (98, True), (100, True), (99, True)]) == [(97, True), (97, True), (100, True), (100, True)]
    assert shown([(2, False), (1, False), (0, False), (1, False)]) == [(2, False), (2, False), (0, False), (0, False)]
    # when charging ends at 100, it shows at once
    assert shown([(99, True), (100, False)]) == [(99, True), (100, False)]


def test_starts_again_after_an_absence():
    level = Level()
    assert shown([(46, False)], level=level) == [(46, False)]
    assert level.update(None, 2) is None
    assert shown([(47, False)], start=4, level=level) == [(46, False)]        # a reading that failed: the same level
    assert shown([(47, False)], start=4 + FORGET + 1, level=level) == [(47, False)]
    assert shown([(46, False), None, None, (50, False)], start=0, every=FORGET / 2 + 1) == [
        (46, False), None, None, (50, False)]


def test_bluetooth_passes_through():
    level = Level()
    bands = [Battery(60, False, exact=False), Battery(50, False, exact=False), Battery(60, False, exact=False)]
    assert [level.update(b, i * 3) for i, b in enumerate(bands)] == bands
    # and the dongle after it starts again
    assert level.update(Battery(55, False), 10) == Battery(55, False)
    assert level.update(Battery(56, False), 12) == Battery(55, False)
    assert level.update(Battery(58, False, exact=False), 14) == Battery(58, False, exact=False)
    assert level.update(Battery(57, False), 16) == Battery(57, False)
