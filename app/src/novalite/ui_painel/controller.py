"""Alerts, and a background thread that owns the history database and the estimates."""
import time
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from novalite.battery.display import Level
from novalite.battery.estimate import remaining, to_full
from novalite.battery.health import health
from novalite.battery.model import Reading
from novalite.battery.store import Store
from novalite.device import dongle
from novalite.i18n import tr

from .pages.battery import duration

DAY = 86400
CHART_DAYS, ESTIMATE_DAYS = 30, 60
ESTIMATE_EVERY, HEALTH_EVERY = 60, 1800
RECORD_EVERY = 25       # seconds, while the battery does not change
RECORD_GAP = 10         # seconds at least between two readings kept, unless charging starts or stops: the level wavers
                        # a point up and down, and the dongle is read every 2 s
CHARGE_END = 120.0      # seconds: estimate.charges takes a reading at 100%, not charging, this soon after a charge as its end


CRITICAL = 5            # percent
STALE = 3 * ESTIMATE_EVERY  # seconds after which an estimate is too old for a notice; a new one comes once a minute
                            # while the dongle reads the controller

# What a reading says about the controller.
ON_DONGLE, ON_BLUETOOTH = "dongle", "bluetooth"
OFF = "off"             # a dongle that can tell says that the controller is not there
NOTHING = "nothing"     # no dongle and nothing by Bluetooth
UNKNOWN = "unknown"     # a dongle that cannot tell: the original firmware, no answer, or just plugged in
CONNECTED, DISCONNECTED = "connected", "disconnected"
# The other kinds of notice.
LOW, ALMOST_EMPTY, FULL, PANEL = "low", "almost empty", "full", "panel"

CONFIRM = 1.0           # seconds between two readings that must both miss the controller before it counts as gone
SETTLED = 5.0           # seconds plugged in before a dongle's silence counts: it starts without the controller
REJOIN = 5.0            # seconds a dongle may vanish and still be the same one: it leaves the bus and comes back with another
                        # identity when it finds or loses the controller


class Presence:
    """Whether the controller has just connected or disconnected, from one reading after another.

    Only what the controller does counts: not the panel opening, the dongle being plugged in or out, a change between the
    dongle and Bluetooth, nor one reading that fails."""

    def __init__(self):
        self.state = None           # ON_DONGLE, ON_BLUETOOTH, OFF, NOTHING or None (not known)
        self._pending = None        # what the readings say, when they disagree with the state
        self._since = None          # since when they say it
        self._plugged = None        # since when the dongle has been plugged in; -inf: since before the panel opened
        self._gone = None           # since when it has been missing
        self._first = True

    def _seen(self, status, now):
        if status.connected:
            if self._plugged is None:
                self._plugged = float("-inf") if self._first else now
            elif self._gone is not None and now - self._gone > REJOIN:
                self._plugged = now
            self._gone = None
        elif self._gone is None:
            self._gone = now
        self._first = False
        if status.battery is not None:
            return ON_BLUETOOTH if status.bluetooth else ON_DONGLE
        if not status.connected:
            return NOTHING
        waiting = (status.vid, status.pid) == dongle.WAITING
        if now - self._plugged >= SETTLED and (status.patch == dongle.PATCHED or waiting):
            return OFF
        return UNKNOWN

    def _settle(self, state):
        self.state, self._pending, self._since = state, None, None

    def update(self, status, now):
        """CONNECTED, DISCONNECTED or None."""
        seen, state = self._seen(status, now), self.state
        if seen in (ON_DONGLE, ON_BLUETOOTH):
            self._settle(seen)
            if seen == ON_BLUETOOTH:
                return CONNECTED if state in (OFF, NOTHING) else None
            just_plugged = now - self._plugged < SETTLED
            return CONNECTED if state == OFF and not just_plugged else None
        if seen == UNKNOWN and state != ON_BLUETOOTH:
            self._settle(None)
            return None
        if seen == state:
            self._settle(state)
            return None
        if seen != self._pending:
            self._pending, self._since = seen, now
            return None
        # A dongle that vanishes may come back at once, with or without the controller.
        wait = REJOIN if seen == NOTHING and state in (ON_DONGLE, OFF) else CONFIRM
        if now - self._since < wait:
            return None
        self._settle(None if seen == UNKNOWN else seen)
        return DISCONNECTED if state == ON_BLUETOOTH or (state == ON_DONGLE and seen == OFF) else None


@dataclass(frozen=True)
class Notice:
    """One notification: the event in the title, the detail in the body. The kind and the battery pick its picture."""
    kind: str
    title: str
    body: str
    battery: object = None


class Alerts:
    """When to warn. Low battery warns at the chosen level and again at CRITICAL, once per discharge. A new one starts after
    charging or climbing 5 points. Full charge warns when charging stops at 100%, once until the battery is seen below 100%
    or the controller leaves, which is not the end of a charge (`gone`)."""

    def __init__(self, threshold=15, low_enabled=True, full_enabled=False, connect_enabled=True, disconnect_enabled=True):
        self.threshold, self.low_enabled, self.full_enabled = threshold, low_enabled, full_enabled
        self.connect_enabled, self.disconnect_enabled = connect_enabled, disconnect_enabled
        self.presence = Presence()
        self._warned = None         # the lowest level already warned about
        self._was_charging = False
        self._told_full = False     # until the battery is seen below 100% again
        self._last = None           # the last battery seen, told when the controller leaves

    def gone(self):
        """The controller left while it may have been charging: the readings that come after it do not end that charge."""
        self._was_charging = self._told_full = False

    def connection(self, status, now):
        # By cable these notices stay as they were: the controller is plugged in to charge, and leaves when it turns off.
        seen = replace(status, battery=None) if status.wired else status
        before, event = self.presence.state, self.presence.update(seen, now)
        if event == CONNECTED and self.connect_enabled:
            level = status.battery.text
            body = (tr("Por Bluetooth · {level}", level=level) if status.bluetooth else
                    tr("Pelo dongle · {level}", level=level))
            notices = [Notice(CONNECTED, tr("Controle conectado"), body, status.battery)]
        elif event == DISCONNECTED and self.disconnect_enabled:
            level = self._last.text if self._last else "?"
            body = (tr("Por Bluetooth · estava com {level}", level=level) if before == ON_BLUETOOTH else
                    tr("Pelo dongle · estava com {level}", level=level))
            notices = [Notice(DISCONNECTED, tr("Controle desconectado"), body, self._last)]
        else:
            notices = []
        if status.battery is not None:
            self._last = status.battery
        return notices

    def update(self, battery, estimate=None):
        """The notices for this level. The estimate (a Remaining or None) adds the time left to the low battery ones."""
        if battery is None:
            return []
        notices = []
        if battery.charging or battery.percent >= self.threshold + 5:
            self._warned = None
        elif battery.percent <= self.threshold:
            level = CRITICAL if battery.percent <= CRITICAL else self.threshold
            if self._warned is None or level < self._warned:
                self._warned = level
                if self.low_enabled:
                    notices.append(self._low(level, battery, estimate))
        if self._was_charging and not battery.charging and battery.percent == 100 and not self._told_full:
            self._told_full = True      # the charger may top it up again while it stays plugged in
            if self.full_enabled:
                notices.append(Notice(FULL, tr("Carga completa"), tr("Já pode tirar o cabo."), battery))
        elif not battery.charging and battery.percent < 100:
            self._told_full = False
        self._was_charging = battery.charging
        return notices

    @staticmethod
    def _low(level, battery, estimate):
        # By Bluetooth there is no history, so no time; under a minute, the time says nothing.
        time = None
        if battery.exact and estimate is not None and estimate.seconds >= 60:
            time = duration(estimate.seconds)
            if estimate.confidence == "low":        # as the Battery page says it
                time = f"{time} ({tr('estimativa inicial')})"
        level_text = battery.text
        if level == CRITICAL:
            body = (tr("{level} restantes · cerca de {time}. Carregue o controle.", level=level_text, time=time)
                    if time else tr("{level} restantes. Carregue o controle.", level=level_text))
            return Notice(ALMOST_EMPTY, tr("Bateria quase no fim"), body, battery)
        body = (tr("{level} restantes · cerca de {time}", level=level_text, time=time)
                if time else tr("{level} restantes", level=level_text))
        return Notice(LOW, tr("Bateria baixa"), body, battery)


class _HistoryWorker(QObject):
    result = Signal(object, object, object, object)     # readings for the chart, Remaining or None, Health, and the
                                                        # time to a full charge: Remaining or None
    estimated = Signal(object, float)                   # a new time left (Remaining or None), and when it was reckoned
    finished = Signal()

    def __init__(self, path, clock):
        super().__init__()
        self.path, self.clock = Path(path), clock
        self.store = None
        self._forget()

    def _forget(self):
        self.estimate, self.charge, self.health = None, None, health([])
        self.charging = None
        self.estimated_at = self.health_at = float("-inf")

    @Slot()
    def load(self):
        if self.store is None:
            self.store = Store(self.path)
        now = self.clock()
        if abs(now - self.health_at) >= HEALTH_EVERY:
            self.health, self.health_at = health(self.store.readings()), now
        if abs(now - self.estimated_at) >= ESTIMATE_EVERY:
            readings = self.store.readings(since=now - ESTIMATE_DAYS * DAY)
            self.estimate, self.charge, self.estimated_at = remaining(readings, now), to_full(readings, now), now
            self.estimated.emit(self.estimate, now)
        self.result.emit(self.store.readings(since=now - CHART_DAYS * DAY), self.estimate, self.health, self.charge)

    @Slot(object)
    def record(self, battery):
        if self.store is None:
            self.store = Store(self.path)
        self.store.add(Reading(self.clock(), battery.percent, battery.charging))
        if battery.charging != self.charging:
            # plugged in or out: the other estimate is wanted now, not within a minute
            self.charging, self.estimated_at = battery.charging, float("-inf")
        self.load()

    @Slot()
    def clear(self):
        self._close()
        for suffix in ("", "-wal", "-shm"):
            Path(f"{self.path}{suffix}").unlink(missing_ok=True)
        self._forget()
        self.load()

    @Slot()
    def stop(self):
        self._close()
        self.finished.emit()

    def _close(self):
        if self.store is not None:
            self.store.close()
            self.store = None


class Controller(QObject):
    changed = Signal(object)
    history = Signal(object, object, object, object)
    notice = Signal(object)     # a Notice
    clear = Signal()
    _record = Signal(object)
    _load = Signal()
    _stop = Signal()

    def __init__(self, path, clock=time.time):
        super().__init__()
        self.path, self.clock = Path(path), clock
        self._recorded, self._recorded_at = None, 0
        self._by_cable = False      # a battery came by cable since the cable was plugged in
        self._unfinished = None     # when the last charging reading was kept, if the cable left while it charged
        self.alerts = Alerts()
        self.level = Level()        # what the screen, the tray and the alerts show; the history keeps the readings
        self._estimate, self._estimated_at = None, float("-inf")
        self._charging_at = float("-inf")       # when the level shown last said charging
        self._thread = QThread()
        self._worker = _HistoryWorker(path, clock)
        self._worker.moveToThread(self._thread)
        queued = Qt.ConnectionType.QueuedConnection
        for signal, slot in ((self._record, self._worker.record), (self._load, self._worker.load),
                             (self.clear, self._worker.clear), (self._stop, self._worker.stop)):
            signal.connect(slot, queued)
        self._worker.result.connect(self.history)
        self._worker.estimated.connect(self._estimated)
        self._worker.finished.connect(self._thread.quit, Qt.ConnectionType.DirectConnection)
        self._thread.start()

    def load(self):
        self._load.emit()

    @Slot(object, float)
    def _estimated(self, estimate, at):
        self._estimate, self._estimated_at = estimate, at

    def estimate(self, now):
        """The time left for a notice, or None when there is none worth telling: one reckoned before the last charge,
        or more than STALE ago."""
        if self._estimate is None or self._estimated_at <= self._charging_at or abs(now - self._estimated_at) > STALE:
            return None
        return self._estimate

    def _cable(self, status):
        """Taking the cable out of a PC turns the controller off (HANDOFF, "Fatos do firmware"). Whatever it read next,
        through the dongle, would look like the end of the charge: neither the full charge notice nor the history may take
        it so."""
        if status.cable:
            self._by_cable = self._by_cable or status.wired
            return
        if not self._by_cable:
            return
        self._by_cable = False
        self.alerts.gone()
        self.level = Level()
        if self._recorded is not None and self._recorded.charging:
            self._unfinished = self._recorded_at

    def _ends_a_lost_charge(self, battery, now):
        """True for a reading that the history would take as the end of the charge the cable took away."""
        if self._unfinished is None or abs(now - self._unfinished) > CHARGE_END:
            self._unfinished = None
            return False
        return not battery.charging and battery.percent == 100

    @Slot(object)
    def accept(self, status):
        battery, now = status.battery, self.clock()
        self._cable(status)
        shown = self.level.update(battery, now)
        if shown != battery:
            status = replace(status, battery=shown)
        if shown is not None and shown.charging:
            self._charging_at = now
        for notice in self.alerts.connection(status, now) + self.alerts.update(shown, self.estimate(now)):
            self.notice.emit(notice)
        self.changed.emit(status)
        last, elapsed = self._recorded, abs(now - self._recorded_at)
        if battery and battery.exact and (elapsed >= RECORD_EVERY or last is None or battery.charging != last.charging
                                          or (battery != last and elapsed >= RECORD_GAP)):
            if self._ends_a_lost_charge(battery, now):
                return
            self._recorded, self._recorded_at, self._unfinished = battery, now, None
            self._record.emit(battery)

    def close(self):
        if self._thread.isRunning():
            self._stop.emit()
            self._thread.wait()
