"""The panel's log: where it goes, what it leaves out, and what it records."""
import logging
import os
import sys
import threading

import pytest
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtWidgets import QApplication

from novalite import log
from novalite.device.a5 import Battery, Identity
from novalite.device.dongle import PATCHED, Status
from novalite.ui import prefs
from novalite.ui_painel.app import Window
from novalite.ui_painel.pages import settings as settings_page
from test_painel import FakeXinput, NoRegistry

FAKE_HOME = r"C:\Users\Fulano da Silva"
DONGLE = Status(True, Identity(16, "x"), 6, Battery(80, False), PATCHED, 0x045E, 0x028E)
SILENT = Status(True, Identity(16, "x"), 6, None, PATCHED, 0x045E, 0x028E)
BT = Status(False, battery=Battery(60, False, exact=False), bluetooth=True)


@pytest.fixture(scope="module", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def logfile(monkeypatch):
    """The log as the panel opens it, in the test's own folder, with no failures left by other tests."""
    monkeypatch.setattr(log, "failures", log.Failures())
    log.setup(prefs.folder(), "9.9.9")
    yield prefs.folder() / log.NAME
    log.close()


def text(path):
    for handler in logging.getLogger("novalite").handlers:
        handler.flush()
    return path.read_text(encoding="utf-8")


def test_it_stays_in_the_test_folder(logfile, tmp_path):
    assert logfile.is_relative_to(tmp_path) and logfile.parent.name == "NovaLitePainel"
    first = text(logfile)
    assert "Panel 9.9.9 started" in first and "Windows" in first


def test_it_rotates_and_stays_within_the_limit(logfile, monkeypatch):
    monkeypatch.setattr(log._state["budget"], "limit", 10 ** 9)
    line = "x" * 1000
    for _ in range(4000):           # about 4 MB
        logging.getLogger("novalite.test").info(line)
    log.close()
    files = sorted(p.name for p in logfile.parent.iterdir())
    assert files == [log.NAME, f"{log.NAME}.1", f"{log.NAME}.2"]
    assert all((logfile.parent / name).stat().st_size <= log.MAX_BYTES for name in files)


def test_many_lines_in_an_hour_become_one(logfile):
    for i in range(log.BUDGET * 3):
        logging.getLogger("novalite.test").warning("again %d", i)
    log.close()
    lines = text(logfile).splitlines()
    assert len(lines) == log.BUDGET + 1 and lines[-1].endswith(f"{log.BUDGET * 2 + 1} lines left out in the last hour")


def test_budget_starts_again_each_period():
    now = [0.0]
    budget = log._Budget(limit=2, period=10, clock=lambda: now[0])
    records = [logging.LogRecord("novalite", logging.INFO, "", 0, "line", None, None) for _ in range(5)]
    assert [budget.filter(r) for r in records[:4]] == [True, True, False, False]
    now[0] = 11
    assert budget.filter(records[4]) and records[4].getMessage() == "(2 lines left out in the last hour) line"


def test_nothing_personal(monkeypatch, tmp_path):
    real_user = os.environ.get("USERNAME", "")
    monkeypatch.setenv("USERPROFILE", FAKE_HOME)
    monkeypatch.setenv("USERNAME", "Fulano da Silva")
    monkeypatch.setattr(log, "failures", log.Failures())
    path = log.setup(prefs.folder(), "9.9.9").baseFilename
    events = logging.getLogger("novalite.test")
    local = os.environ["LOCALAPPDATA"]
    events.info("exe at %s", FAKE_HOME + r"\Desktop\NovaLite\NovaLite.exe")
    events.info("also %s and %s", "c:/users/fulano da silva/Downloads", FAKE_HOME.upper())
    events.info("data in %s", os.path.join(local, "NovaLitePainel", "history.db"))
    events.info("another profile: C:\\Users\\Beltrano\\x.txt")
    events.info("signed in as Fulano da Silva")
    bluetooth = (r"\\?\hid#{00001124-0000-1000-8000-00805f9b34fb}_vid&0002054c_pid&09cc#8&2a3b&0&aabbccddeeff_c00000000"
                 r"#{4d1e55b2-f16f-11cf-88cb-001111000030}")
    try:
        raise OSError(2, f"Could not open {bluetooth}")
    except OSError:
        events.warning("controller at AA:BB:CC:DD:EE:01", exc_info=True)       # the traceback names this test's real path
    log.close()
    written = open(path, encoding="utf-8").read()
    for private in ("Fulano", "fulano", "FULANO", "Beltrano", "aabbccddeeff", "AA:BB", "00805f9b34fb", "2a3b"):
        assert private not in written
    if len(real_user) >= 3:
        assert real_user.lower() not in written.lower()
    assert r"~\Desktop\NovaLite\NovaLite.exe" in written and "~/Downloads" in written
    assert r"%LOCALAPPDATA%\NovaLitePainel\history.db" in written
    assert "Could not open <device>" in written and "controller at <address>" in written
    assert "signed in as <user>" in written and "Traceback" in written


def test_unhandled_exceptions_are_logged_and_the_old_hooks_still_run(monkeypatch):
    before, threads_before = [], []
    monkeypatch.setattr(sys, "excepthook", lambda *a: before.append(a[1]))
    monkeypatch.setattr(threading, "excepthook", lambda args: threads_before.append(args.exc_value))
    monkeypatch.setattr(log, "failures", log.Failures())
    path = log.setup(prefs.folder(), "9.9.9").baseFilename

    class Source(QObject):
        fired = Signal()

    def broken():
        raise ValueError("in a slot")
    source = Source()
    source.fired.connect(broken)
    source.fired.emit()             # Qt hands the error to sys.excepthook and carries on
    thread = threading.Thread(target=lambda: 1 / 0, name="reader")
    thread.start()
    thread.join()
    log.close()
    written = open(path, encoding="utf-8").read()
    assert "ERROR novalite: Unhandled exception\nTraceback" in written and "ValueError: in a slot" in written
    assert "Unhandled exception in thread reader" in written and "ZeroDivisionError" in written
    assert [str(e) for e in before] == ["in a slot"] and len(threads_before) == 1
    assert sys.excepthook is not log._excepthook and threading.excepthook is not log._thread_excepthook


def test_a_repeated_failure_is_one_line_and_a_count(caplog):
    failures = log.Failures(logging.getLogger("novalite.test"))
    caplog.set_level(logging.INFO, logger="novalite")
    for _ in range(500):
        try:
            raise OSError("gone")
        except OSError:
            failures.failed("Reading the dongle")
    failures.worked("Reading the dongle")
    failures.worked("Reading the dongle")
    try:
        raise OSError("again")
    except OSError:
        failures.failed("Reading the dongle")
    failures.flush()
    assert [r.getMessage() for r in caplog.records] == [
        "Reading the dongle failed", "Reading the dongle works again, after 500 failures",
        "Reading the dongle failed", "Reading the dongle was still failing, 1 time"]
    assert caplog.records[0].exc_info[1].args == ("gone",)


def test_the_poller_logs_a_failing_reader_once(caplog, monkeypatch):
    from novalite.ui_painel import poller
    monkeypatch.setattr(poller, "failures", log.Failures())
    caplog.set_level(logging.INFO, logger="novalite")
    calls = []

    def reader():
        calls.append(1)
        if len(calls) <= 20:
            raise OSError("no access")
        return SILENT
    worker = poller._Worker(reader, 10000, None, 1000)
    worker.timer = poller.QTimer()
    for _ in range(25):
        worker.poll()
    assert [r.getMessage() for r in caplog.records] == ["Reading the status failed",
                                                         "Reading the status works again, after 20 failures"]


def test_connections_are_logged_once_each(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="novalite")
    w = Window(tmp_path, reader=lambda: Status(False), xinput_api=FakeXinput(), startup=NoRegistry())
    now = [0.0]
    w.controller.clock = lambda: now[0]
    readings = [DONGLE] * 100 + [SILENT, SILENT, Status(False), Status(False), Status(False), Status(False), BT, BT]
    for status in readings:
        w.controller.accept(status)
        now[0] += 2
    w._rebuild()                    # a change of language shows the same status again
    w.open_installer()
    w.installer.done(0)
    w._installer_closed()
    w.shutdown()
    lines = [r.getMessage() for r in caplog.records if r.name == "novalite.ui_painel.app"]
    assert lines == ["Dongle connected (045E:028E, firmware V16, patch patched)", "Controller connected through the dongle",
                     "Controller disconnected", "Dongle removed", "Controller connected by Bluetooth",
                     "Installer opened on the dongle", "Installer closed", "Panel closing"]


def test_settings_open_the_log_folder(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(settings_page.QDesktopServices, "openUrl", lambda url: opened.append(url))
    w = Window(tmp_path / "panel", reader=lambda: Status(False), xinput_api=FakeXinput(), startup=NoRegistry())
    w.preferences.log_button.click()
    w.shutdown()
    assert opened == [QUrl.fromLocalFile(str(tmp_path / "panel"))]
