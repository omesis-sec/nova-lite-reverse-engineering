"""The level to show from the dongle's readings, which waver a point up and down from one reading to the next."""
from dataclasses import replace

STEADY = 5          # readings in a row past the level shown before it moves: about 10 s through the dongle
FORGET = 30         # seconds without an exact reading before the level starts again from the next one


class Level:
    """Steadies the exact level shown. It moves one way only, down while discharging and up while charging, and only after
    STEADY readings in a row past it, to the one of them closest to it. Charging starting or stopping shows at once, and so
    do 0% while discharging and 100% while charging. Bands of ten points (Bluetooth) pass through unchanged."""

    def __init__(self):
        self.shown = None           # the battery shown, or None
        self._past = []             # the percents of the readings in a row past it
        self._at = None             # when the last exact reading came

    def update(self, battery, now):
        """The battery to show for `battery`, read at `now` (seconds). None stays None."""
        if battery is None:
            return None
        if not battery.exact:
            self.shown, self._past, self._at = None, [], None
            return battery
        stale = self._at is None or abs(now - self._at) > FORGET
        self._at = now
        if stale or self.shown is None or battery.charging != self.shown.charging:
            self.shown, self._past = battery, []
            return battery
        up = battery.charging
        if (battery.percent > self.shown.percent) != up or battery.percent == self.shown.percent:
            self._past = []
            return self.shown
        self._past.append(battery.percent)
        if battery.percent == (100 if up else 0):
            self.shown, self._past = battery, []
        elif len(self._past) >= STEADY:
            self.shown, self._past = replace(battery, percent=min(self._past) if up else max(self._past)), []
        return self.shown
