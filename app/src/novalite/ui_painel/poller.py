from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot, Qt

from novalite.device import dongle, link

BLUETOOTH_MS = 3000     # listening costs nothing, and Windows is slow to notice that the controller is gone
SETTLE_MS = 1500        # a device that has just appeared may not answer at once


class Poller(QObject):
    status = Signal(object)
    request = Signal()
    stop_requested = Signal()

    def __init__(self, reader=None, interval=10000, present=None, watch=1000):
        """Reads every `interval`, and also as soon as what `present` returns, every `watch`, changes."""
        super().__init__()
        if reader is None:
            reader, present = link.read_status, link.present
        self.reader = reader
        self.interval = interval
        self.thread = QThread()
        self.worker = _Worker(reader, interval, present, watch)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.start)
        self.worker.status.connect(self.status)
        self.request.connect(self.worker.poll, Qt.ConnectionType.QueuedConnection)
        self.stop_requested.connect(self.worker.stop, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self.thread.quit, Qt.ConnectionType.DirectConnection)
        self.thread.start()

    def refresh(self):
        self.request.emit()

    def close(self):
        if self.thread.isRunning():
            self.stop_requested.emit()
            self.thread.wait()


class _Worker(QObject):
    status = Signal(object)
    finished = Signal()

    def __init__(self, reader, interval, present, watch):
        super().__init__()
        self.reader, self.interval, self.present, self.watch_interval = reader, interval, present, watch
        self.timer = self.watcher = self.settle = self.seen = None

    @Slot()
    def start(self):
        self.timer = QTimer(self)
        self.timer.setInterval(self.interval)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self.settle.timeout.connect(self.poll)
        if self.present:
            self.watcher = QTimer(self, interval=self.watch_interval)
            self.watcher.timeout.connect(self.watch)
            self.seen = self._look()
            self.watcher.start()
        self.poll()

    def _look(self):
        try:
            return self.present()
        except Exception:
            return None

    @Slot()
    def watch(self):
        now = self._look()
        if now != self.seen:
            self.seen = now
            self.poll()
            self.settle.start()

    @Slot()
    def poll(self):
        try:
            result = self.reader()
        except Exception:
            result = dongle.Status(False)
        self.status.emit(result)
        self.timer.setInterval(BLUETOOTH_MS if getattr(result, "bluetooth", False) else self.interval)

    @Slot()
    def stop(self):
        for timer in (self.timer, self.watcher, self.settle):
            if timer:
                timer.stop()
        self.finished.emit()
