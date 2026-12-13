"""How far the reach of a stick is from a perfect circle, as in the "Test Circularity" of hardwaretester.com/gamepad.

The turn is split into 32 sectors of 11.25°, centered on the axes. Each one keeps the farthest point that the stick
reached in it. The error is the root mean square of how far each of those points is from radius 1:

    error = sqrt(mean((1 - farthest) ** 2))

Only the farthest point counts, so the way from the center to the edge, and back, changes nothing once the stick has
been at the edge in that direction. Points nearer the center than 0.2 are left out altogether, as on the site. Unlike
the site, which shows the error of whatever sectors were reached, the error here waits for all 32: a sector reached
only on the way to the edge would count as a large error.
"""
import math

SECTORS = 32
STEP = 2 * math.pi / SECTORS
CENTER = 0.2            # nearer the center than this, a point is on its way to the edge


def sector(x, y):
    """The sector of a point: 0 is centered on +x, and they go around counterclockwise."""
    return math.floor(math.atan2(y, x) / STEP + 0.5) % SECTORS        # rounds halves up, as the site's Math.round


def reach(points):
    """The farthest distance from the center in each sector, or None where the stick never went past CENTER."""
    trace = Trace()
    for x, y in points:
        trace.add(x, y)
    return trace.farthest


def error(farthest):
    """The average error as a fraction of the radius, 0 for a perfect circle. None until every sector is reached."""
    if any(r is None for r in farthest):
        return None
    return math.sqrt(sum((1 - r) ** 2 for r in farthest) / len(farthest))


class Trace:
    """Follows one stick while the test is on."""

    def __init__(self):
        self.farthest = [None] * SECTORS

    def add(self, x, y):
        r = math.hypot(x, y)
        if r > CENTER:
            k = sector(x, y)
            self.farthest[k] = max(r, self.farthest[k] or 0.0)

    @property
    def reached(self):
        return sum(r is not None for r in self.farthest)

    def error(self):
        return error(self.farthest)
