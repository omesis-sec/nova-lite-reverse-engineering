"""Alerts, and a background thread that owns the history database and the estimates."""
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from novalite.battery.estimate import remaining
from novalite.battery.health import health
from novalite.battery.model import Reading
from novalite.battery.store import Store
from novalite.i18n import tr

DAY = 86400
CHART_DAYS, ESTIMATE_DAYS = 30, 60
ESTIMATE_EVERY, HEALTH_EVERY = 60, 1800
RECORD_EVERY = 25       # seconds, while the battery does not change


CRITICAL = 5            # percent


class Alerts:
    """When to warn. Low battery warns at the chosen level and again at CRITICAL, once per discharge. A new one starts after
    charging or climbing 5 points."""

    def __init__(self, threshold=15, low_enabled=True, full_enabled=False):
        self.threshold, self.low_enabled, self.full_enabled = threshold, low_enabled, full_enabled
        self._warned = None         # the lowest level already warned about
        self._was_charging = False

    def update(self, battery):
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
                    notices.append(tr("Bateria quase no fim: {level}", level=battery.text) if level == CRITICAL else
                                   tr("Bateria baixa: {level}", level=battery.text))
        if self._was_charging and not battery.charging and battery.percent == 100 and self.full_enabled:
            notices.append(tr("Carga completa"))
        self._was_charging = battery.charging
        return notices


class _HistoryWorker(QObject):
    result = Signal(object, object, object)     # readings for the chart, Remaining or None, Health
    finished = Signal()

    def __init__(self, path, clock):
        super().__init__()
        self.path, self.clock = Path(path), clock
        self.store = None
        self._forget()

    def _forget(self):
        self.estimate, self.health = None, health([])
        self.estimated_at = self.health_at = float("-inf")

    @Slot()
    def load(self):
        if self.store is None:
            self.store = Store(self.path)
        now = self.clock()
        if abs(now - self.health_at) >= HEALTH_EVERY:
            self.health, self.health_at = health(self.store.readings()), now
        if abs(now - self.estimated_at) >= ESTIMATE_EVERY:
            self.estimate, self.estimated_at = remaining(self.store.readings(since=now - ESTIMATE_DAYS * DAY), now), now
        self.result.emit(self.store.readings(since=now - CHART_DAYS * DAY), self.estimate, self.health)

    @Slot(object)
    def record(self, battery):
        if self.store is None:
            self.store = Store(self.path)
        self.store.add(Reading(self.clock(), battery.percent, battery.charging))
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
    history = Signal(object, object, object)
    notice = Signal(str)
    clear = Signal()
    _record = Signal(object)
    _load = Signal()
    _stop = Signal()

    def __init__(self, path, clock=time.time):
        super().__init__()
        self.path, self.clock = Path(path), clock
        self._recorded, self._recorded_at = None, 0
        self.alerts = Alerts()
        self._thread = QThread()
        self._worker = _HistoryWorker(path, clock)
        self._worker.moveToThread(self._thread)
        queued = Qt.ConnectionType.QueuedConnection
        for signal, slot in ((self._record, self._worker.record), (self._load, self._worker.load),
                             (self.clear, self._worker.clear), (self._stop, self._worker.stop)):
            signal.connect(slot, queued)
        self._worker.result.connect(self.history)
        self._worker.finished.connect(self._thread.quit, Qt.ConnectionType.DirectConnection)
        self._thread.start()

    def load(self):
        self._load.emit()

    @Slot(object)
    def accept(self, status):
        for message in self.alerts.update(status.battery):
            self.notice.emit(message)
        self.changed.emit(status)
        battery, now = status.battery, self.clock()
        if battery and battery.exact and (battery != self._recorded or abs(now - self._recorded_at) >= RECORD_EVERY):
            self._recorded, self._recorded_at = battery, now
            self._record.emit(battery)

    def close(self):
        if self._thread.isRunning():
            self._stop.emit()
            self._thread.wait()
