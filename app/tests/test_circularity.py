import math

import pytest

from novalite.ui_painel.circularity import CENTER, SECTORS, STEP, Trace, error, reach, sector


def turn(radius, count=2000, start=0.0):
    """A slow turn around the center, with the distance a function of the angle."""
    angles = (start + 2 * math.pi * i / count for i in range(count))
    return [(radius(a) * math.cos(a), radius(a) * math.sin(a)) for a in angles]


def square(a):
    return 1 / max(abs(math.cos(a)), abs(math.sin(a)))


def test_a_perfect_circle_has_no_error():
    assert error(reach(turn(lambda a: 1.0))) == pytest.approx(0, abs=1e-9)


def test_a_circle_off_by_a_little_has_that_error():
    assert error(reach(turn(lambda a: 0.97))) == pytest.approx(0.03)
    assert error(reach(turn(lambda a: 1.05))) == pytest.approx(0.05)


def test_a_square_has_its_known_error():
    """Each sector keeps its point nearest a corner: from 1/cos(5.625°) on the axes to √2 at 45°."""
    expected = []
    for k in range(SECTORS):
        ends = ((k - 0.5) * STEP, (k + 0.5) * STEP)
        corners = [math.pi / 4 + d * math.pi / 2 for d in range(-4, 5) if ends[0] <= math.pi / 4 + d * math.pi / 2 <= ends[1]]
        expected.append(max(square(a) for a in (*ends, *corners)))
    value = math.sqrt(sum((1 - r) ** 2 for r in expected) / SECTORS)
    assert value == pytest.approx(0.2191, abs=1e-4)
    assert error(reach(turn(square, 20000))) == pytest.approx(value, abs=1e-3)


def test_the_way_to_the_edge_changes_nothing():
    """Out to the edge, around, and back to the center through another direction."""
    out = [(r / 20, 0.0) for r in range(21)]
    back = [(-r / 20 * 0.7, r / 20 * 0.7) for r in range(20, -1, -1)]
    assert error(reach(out + turn(lambda a: 1.0) + back)) == pytest.approx(0, abs=1e-9)


def test_points_near_the_center_are_left_out():
    still = [(0.0, 0.0), (CENTER, 0.0), (0.1, -0.1), (-0.14, 0.14)]
    assert reach(still) == [None] * SECTORS
    assert error(reach(still)) is None


def test_no_error_until_the_turn_is_complete():
    half = turn(lambda a: 1.0, 1000)[:500]
    trace = Trace()
    for x, y in half:
        trace.add(x, y)
    assert 0 < trace.reached < SECTORS and trace.error() is None
    for x, y in turn(lambda a: 1.0):
        trace.add(x, y)
    assert trace.reached == SECTORS and trace.error() == pytest.approx(0, abs=1e-9)


def test_a_few_points_on_every_sector_are_enough():
    points = [(math.cos(k * STEP), math.sin(k * STEP)) for k in range(SECTORS)]
    assert error(reach(points)) == pytest.approx(0, abs=1e-9)
    assert error(reach(points[1:])) is None


def test_sectors_are_centered_on_the_axes():
    assert sector(1, 0) == 0 and sector(0, 1) == 8 and sector(-1, 0) == 16 and sector(0, -1) == 24
    edge = STEP / 2
    assert sector(math.cos(edge - 1e-6), math.sin(edge - 1e-6)) == 0
    assert sector(math.cos(edge + 1e-6), math.sin(edge + 1e-6)) == 1
    assert sector(math.cos(-edge + 1e-6), math.sin(-edge + 1e-6)) == 0
    assert sector(-1, -1e-9) == 16      # both sides of -x are one sector
