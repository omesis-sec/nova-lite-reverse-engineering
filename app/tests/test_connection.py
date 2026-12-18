"""Warnings when the controller connects or disconnects, and how often the panel reads."""
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from novalite.device.a5 import Battery, Identity
from novalite.device.dongle import ORIGINAL, PATCHED, Status
from novalite.ui_painel import poller as polling
from novalite.ui_painel.controller import Alerts

XINPUT, WAITING = (0x045E, 0x028E), (0x3537, 0x2106)
DONGLE = Status(True, Identity(16, "x"), 6, Battery(80, False), PATCHED, *XINPUT)        # the controller on, by the dongle
SILENT = Status(True, Identity(16, "x"), 6, None, PATCHED, *XINPUT)                     # the dongle with no controller
ALONE = Status(True, vid=WAITING[0], pid=WAITING[1])        # a dongle that has not met the controller since plugged in
NONE = Status(False)                                        # nothing plugged in, nothing by Bluetooth
BT = Status(False, battery=Battery(60, False, exact=False), bluetooth=True)
BT_AND_DONGLE = Status(True, Identity(16, "x"), 6, Battery(60, False, exact=False), PATCHED, *XINPUT, bluetooth=True)
ORIGINAL_FW = Status(True, Identity(16, "x"), 6, None, ORIGINAL, *XINPUT)
WIRED = Status(False, battery=Battery(60, True), cable=True, wired=True)          # the controller by cable, no dongle
WIRED_AND_DONGLE = Status(True, Identity(16, "x"), 6, Battery(60, True), PATCHED, *XINPUT, cable=True, wired=True)

ON_DONGLE, ON_BT = ("Controle conectado", "Pelo dongle · 80%"), ("Controle conectado", "Por Bluetooth · 60–69%")
OFF, OFF_BT = (("Controle desconectado", "Pelo dongle · estava com 80%"),
               ("Controle desconectado", "Por Bluetooth · estava com 60–69%"))


@pytest.fixture(scope="module", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


def notices(*readings, step=2.0, **options):
    """Feeds readings `step` seconds apart. A number instead of a status waits that many seconds more."""
    alerts, now, out = Alerts(**options), 0.0, []
    for reading in readings:
        if isinstance(reading, (int, float)):
            now += reading
            continue
        out += [(n.title, n.body) for n in alerts.connection(reading, now)]
        now += step
    return out


def settled(status):
    """The dongle without the controller, for two readings."""
    return [status, status]


def test_opening_the_panel_says_nothing():
    for first in (DONGLE, SILENT, ALONE, NONE, BT, ORIGINAL_FW):
        assert notices(first, first, first) == []
    assert notices(NONE, DONGLE) == notices(NONE, BT) == []        # one reading that failed, at the start


def test_by_the_dongle():
    assert notices(*settled(SILENT), DONGLE) == [ON_DONGLE]
    assert notices(DONGLE, SILENT, SILENT, SILENT, SILENT) == [OFF]                       # once
    assert notices(DONGLE, SILENT, SILENT, DONGLE, SILENT, SILENT, DONGLE) == [OFF, ON_DONGLE, OFF, ON_DONGLE]


def test_by_bluetooth():
    assert notices(NONE, NONE, BT) == [ON_BT]
    assert notices(BT, NONE, NONE, NONE) == [OFF_BT]
    assert notices(*settled(SILENT), BT) == [ON_BT]                     # the dongle is plugged in but unused
    assert notices(BT_AND_DONGLE, *settled(SILENT)) == [OFF_BT]


def test_one_failed_reading_says_nothing():
    for failed in (SILENT, NONE, ALONE, ORIGINAL_FW):
        assert notices(DONGLE, failed, DONGLE) == []
        assert notices(BT, failed, BT) == []
    assert notices(DONGLE, SILENT, DONGLE, SILENT, DONGLE) == []
    assert notices(DONGLE, SILENT, SILENT, step=0.2) == []        # two readings too close together


def test_plugging_and_unplugging_the_dongle_says_nothing():
    assert notices(DONGLE, NONE, NONE, NONE) == []
    assert notices(NONE, NONE, ALONE, NONE, DONGLE) == []                          # it was found at once
    assert notices(NONE, NONE, ALONE, ALONE, ALONE, NONE, DONGLE, step=1.0) == []
    assert notices(*settled(SILENT), NONE, NONE, NONE, 10, DONGLE) == []
    assert notices(DONGLE, NONE, 10, ALONE, ALONE, ALONE, NONE, DONGLE) == []


def test_the_dongle_changes_identity_with_the_controller():
    """It leaves the bus for a moment and comes back with another identity when it finds or loses the controller."""
    assert notices(*settled(ALONE), NONE, DONGLE) == [ON_DONGLE]
    assert notices(*settled(ALONE), NONE, NONE, DONGLE) == [ON_DONGLE]
    assert notices(DONGLE, NONE, ALONE, ALONE) == [OFF]
    assert notices(DONGLE, NONE, ALONE, DONGLE) == []          # unplugged and plugged back at once


def test_changing_between_dongle_and_bluetooth_says_nothing():
    assert notices(DONGLE, SILENT, BT_AND_DONGLE) == []
    assert notices(BT_AND_DONGLE, SILENT, DONGLE) == []
    assert notices(BT, NONE, DONGLE) == []


def test_the_original_firmware_cannot_tell():
    assert notices(ORIGINAL_FW, 10, ORIGINAL_FW, ORIGINAL_FW) == []


def test_by_cable_they_say_what_they_said_before():
    """Plugged in to charge and gone when it turns off: the readings by cable count as no controller, as before 0.7.0."""
    assert notices(NONE, NONE, WIRED, WIRED, NONE, NONE, NONE) == []
    assert notices(*settled(SILENT), WIRED_AND_DONGLE, WIRED_AND_DONGLE) == []
    # the dongle lost it, as without the battery; the level told is the last one read
    assert notices(DONGLE, WIRED_AND_DONGLE, WIRED_AND_DONGLE) == [("Controle desconectado", "Pelo dongle · estava com 60%")]
    assert notices(*settled(SILENT), WIRED_AND_DONGLE, SILENT, SILENT, DONGLE) == [ON_DONGLE]


def test_each_warning_can_be_turned_off():
    assert notices(*settled(SILENT), DONGLE, SILENT, SILENT, connect_enabled=False) == [OFF]
    assert notices(*settled(SILENT), DONGLE, SILENT, SILENT, disconnect_enabled=False) == [ON_DONGLE]
    assert Alerts().connect_enabled is True and Alerts().disconnect_enabled is True


def wait(until, timeout=5000):
    loop, timer = QEventLoop(), QTimer(interval=5)
    timer.timeout.connect(lambda: until() and loop.quit())
    timer.start()
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    timer.stop()
    assert until()


def test_interval():
    worker = polling._Worker(None, 10000, None, 1000)
    assert worker.next_interval(DONGLE) == worker.next_interval(SILENT) == polling.DONGLE_MS == 2000
    assert worker.next_interval(BT) == polling.BLUETOOTH_MS
    assert worker.next_interval(WIRED) == worker.next_interval(WIRED_AND_DONGLE) == polling.DONGLE_MS
    for other in (NONE, ALONE, ORIGINAL_FW, None):
        assert worker.next_interval(other) == 10000


def pause(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.mark.parametrize("plugged, fast", [(DONGLE, True), (SILENT, True), (ORIGINAL_FW, False), (NONE, False)])
def test_a_dongle_with_the_patch_is_read_more_often(monkeypatch, plugged, fast):
    monkeypatch.setattr(polling, "DONGLE_MS", 30)
    read = []
    poller = polling.Poller(lambda: read.append(1) or plugged, 60000)
    try:
        wait(lambda: len(read) >= 1)
        pause(300)
        assert (len(read) >= 4) if fast else (len(read) == 1)
    finally:
        poller.close()


def test_a_silent_controller_is_read_again_soon(monkeypatch):
    monkeypatch.setattr(polling, "DONGLE_MS", 60000)
    monkeypatch.setattr(polling, "RECHECK_MS", 20)
    answers = [DONGLE, SILENT, SILENT, SILENT]
    read = []
    poller = polling.Poller(lambda: read.append(1) or answers[min(len(read), len(answers)) - 1], 60000)
    try:
        wait(lambda: len(read) == 1)
        poller.refresh()                    # the controller is silent now: one more reading comes soon
        wait(lambda: len(read) >= 3)
        pause(200)
        assert len(read) == 3               # only one check per disappearance
    finally:
        poller.close()


def test_the_window_warns_by_the_tray(tmp_path):
    from novalite.ui_painel.app import Window

    class NoRegistry:
        def enabled(self):
            return False

        def set_enabled(self, enabled):
            pass

    class NoPads:
        def connected_slots(self):
            return []

        def release(self):
            pass

    w = Window(tmp_path, reader=lambda: NONE, xinput_api=NoPads(), startup=NoRegistry())
    try:
        w.poller.close()
        shown, now = [], [1000.0]
        w.controller.notice.connect(lambda n: shown.append((n.title, n.body)))
        w.controller.clock = lambda: now[0]
        assert w.preferences.left.isChecked() and w.preferences.joined.isChecked()      # the defaults
        w.preferences.left.setChecked(False)
        assert not w.settings.value("disconnect", type=bool) and not w.controller.alerts.disconnect_enabled
        w.preferences.left.setChecked(True)
        w.controller.alerts.presence = type(w.controller.alerts.presence)()
        for status in (SILENT, SILENT, DONGLE, SILENT, SILENT):
            w.controller.accept(status)
            now[0] += 2
        assert shown == [ON_DONGLE, OFF]
    finally:
        w.shutdown()
