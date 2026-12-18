import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from novalite.battery.estimate import Remaining
from novalite.battery.health import Health
from novalite.battery.model import Reading
from novalite.device.a5 import Battery, Identity
from novalite.device.dongle import ORIGINAL, PATCHED, Status
from novalite.ui_painel import chart as charts
from novalite.ui_painel.app import CloseQuestion, Window
from novalite.ui_painel.controller import ALMOST_EMPTY, CONNECTED, DISCONNECTED, FULL, LOW, PANEL, Alerts, Notice
from novalite.ui_painel.icons import NOTICE_SIZES, battery_icon, notice_icon, number, number_icon, tooltip
from novalite.ui_painel.pages import battery as page
from novalite.ui_painel.pages import settings as settings_page
from novalite.ui_painel.pages.firmware import device_rows
from novalite.ui_painel.pages.settings import ASK, QUIT, TRAY
from novalite.ui_painel.pages.tester import TesterPage as PadPage
from novalite.ui_painel.poller import Poller
from novalite.ui_painel.updates import AVAILABLE, FAILED, LATEST, PAGE, Updates, is_newer, latest


@pytest.fixture(scope="session", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


def wait(until, timeout=5000):
    """Runs the event loop until the condition holds."""
    loop, timer = QEventLoop(), QTimer(interval=10)
    timer.timeout.connect(lambda: until() and loop.quit())
    timer.start()
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    timer.stop()
    assert until()


def feed(alerts, *values):
    return [(n.title, n.body) for percent, charging in values for n in alerts.update(Battery(percent, charging))]


LOW_TITLE = "Bateria baixa"


def empty(level):
    return "Bateria quase no fim", f"{level} restantes. Carregue o controle."


def test_each_notice_has_its_kind_and_battery():
    alerts = Alerts(full_enabled=True)
    low, almost = alerts.update(Battery(15, False)) + alerts.update(Battery(5, False))
    assert (low.kind, almost.kind) == (LOW, ALMOST_EMPTY) and low.battery == Battery(15, False)
    alerts.update(Battery(99, True))
    assert [(n.kind, n.battery) for n in alerts.update(Battery(100, False))] == [(FULL, Battery(100, False))]


def test_low_battery_warns_once_per_discharge():
    assert feed(Alerts(), (20, False), (15, False), (14, False), (16, False), (13, False)) == [(LOW_TITLE, "15% restantes")]


@pytest.mark.parametrize("between", [(14, True), (20, False)])
def test_low_battery_rearms(between):
    assert len(feed(Alerts(), (15, False), between, (15, False))) == 2


def test_almost_empty_warns_again():
    assert feed(Alerts(), (15, False), (6, False), (5, False), (4, False)) == [(LOW_TITLE, "15% restantes"), empty("5%")]
    assert feed(Alerts(), (30, False), (3, False), (10, False)) == [empty("3%")]
    assert feed(Alerts(threshold=5), (6, False), (5, False), (4, False)) == [empty("5%")]
    assert feed(Alerts(low_enabled=False), (15, False), (4, False)) == []


def test_low_battery_by_bluetooth_tells_the_range():
    alerts = Alerts()
    levels = [(n.title, n.body) for percent in (20, 10, 0) for n in alerts.update(Battery(percent, False, exact=False))]
    assert levels == [(LOW_TITLE, "10–19% restantes"), empty("0–9%")]


def test_controller_turned_off_does_not_rearm():
    alerts = Alerts()
    assert feed(alerts, (15, False)) and alerts.update(None) == [] and feed(alerts, (14, False)) == []


def test_low_battery_tells_the_time_left_as_the_battery_page_does():
    def bodies(estimate, *batteries):
        alerts = Alerts()
        return [n.body for battery in batteries for n in alerts.update(battery, estimate)]

    assert bodies(Remaining(2400, "high"), Battery(15, False), Battery(5, False)) == [
        "15% restantes · cerca de 40 min", "5% restantes · cerca de 40 min. Carregue o controle."]
    assert bodies(Remaining(3900, "medium"), Battery(15, False)) == ["15% restantes · cerca de 1 h 5 min"]
    assert bodies(Remaining(600, "low"), Battery(5, False)) == [
        "5% restantes · cerca de 10 min (estimativa inicial). Carregue o controle."]
    # without an estimate, under a minute, or by Bluetooth: as before
    assert bodies(None, Battery(15, False)) == ["15% restantes"]
    assert bodies(Remaining(30, "high"), Battery(5, False)) == ["5% restantes. Carregue o controle."]
    assert bodies(Remaining(2400, "high"), Battery(10, False, exact=False)) == ["10–19% restantes"]
    full = Alerts(full_enabled=True)
    full.update(Battery(99, True))
    assert [n.body for n in full.update(Battery(100, False), Remaining(2400, "high"))] == ["Já pode tirar o cabo."]


def test_notice_time_left_in_german():
    from novalite import i18n
    try:
        i18n.set_language("de")
        alerts = Alerts()
        low = alerts.update(Battery(15, False), Remaining(2400, "high"))
        empty_ = alerts.update(Battery(5, False), Remaining(4500, "low"))
        assert [(n.title, n.body) for n in low + empty_] == [
            ("Akku schwach", "Noch 15% · etwa 40 Min."),
            ("Akku fast leer", "Noch 5% · etwa 1 Std. 15 Min. (erste Schätzung) – lade den Controller auf.")]
    finally:
        i18n.set_language("pt")


def test_notice_leaves_out_an_old_estimate_or_one_from_before_a_charge(tmp_path):
    from novalite.ui_painel.controller import STALE, Controller
    now = [1000.0]
    c = Controller(tmp_path / "h.db", lambda: now[0])
    try:
        c._estimated(Remaining(2400, "high"), 1000.0)
        assert c.estimate(1000.0 + STALE) == Remaining(2400, "high") and c.estimate(1001.0 + STALE) is None
        c._estimated(None, 1000.0)
        assert c.estimate(1000.0) is None
        c._estimated(Remaining(2400, "high"), 1000.0)
        now[0] = 1010.0
        c.accept(Status(True, battery=Battery(40, True)))           # plugged in after it was reckoned
        now[0] = 1020.0
        c.accept(Status(True, battery=Battery(40, False)))
        assert c.estimate(1020.0) is None
        c._estimated(Remaining(1800, "high"), 1030.0)               # the next one, after the charge
        assert c.estimate(1040.0) == Remaining(1800, "high")
    finally:
        c.close()


def test_controller_puts_the_time_left_in_the_low_battery_notice(tmp_path):
    from novalite.ui_painel.controller import Controller
    now, notices = [1000.0], []
    c = Controller(tmp_path / "h.db", lambda: now[0])
    c.notice.connect(notices.append)
    try:
        c._estimated(Remaining(2400, "high"), 1000.0)
        c.accept(Status(True, battery=Battery(15, False)))
        assert [n.body for n in notices] == ["15% restantes · cerca de 40 min"]
    finally:
        c.close()


def test_full_charge():
    assert feed(Alerts(full_enabled=True), (99, True), (100, False), (100, False)) == [("Carga completa", "Já pode tirar o cabo.")]
    assert feed(Alerts(full_enabled=True), (60, True), (60, False)) == []
    assert feed(Alerts(), (99, True), (100, False)) == []


@pytest.mark.parametrize("notice", [
    Notice(CONNECTED, "t", "b", Battery(80, False)), Notice(CONNECTED, "t", "b", Battery(60, True, exact=False)),
    Notice(LOW, "t", "b", Battery(15, False)), Notice(ALMOST_EMPTY, "t", "b", Battery(0, False)),
    Notice(FULL, "t", "b", Battery(100, False)), Notice(DISCONNECTED, "t", "b", Battery(40, False)),
    Notice(DISCONNECTED, "t", "b"), Notice(PANEL, "t", "b")])
def test_every_notice_has_its_own_picture(notice):
    icon = notice_icon(notice)
    for size in NOTICE_SIZES:
        assert not icon.pixmap(size, size).isNull()
    assert max(s.width() for s in icon.availableSizes()) >= 256       # sharp when Windows shows it large


def test_notifications_have_a_title_a_body_and_a_picture(window):
    shown = []
    window.tray.showMessage = lambda *args: shown.append(args)
    window.controller.notice.emit(Notice(LOW, "Bateria baixa", "15% restantes", Battery(15, False)))
    window.settings.setValue("tray_notice", False)
    window._to_tray()
    assert [args[:2] for args in shown] == [("Bateria baixa", "15% restantes"), (
        "O painel continua aberto", "Ele fica perto do relógio. Para encerrar, use Sair no menu do ícone.")]
    assert all(not args[2].isNull() for args in shown)
    assert "oficial" not in window.windowTitle()


def test_poller_survives_errors_and_stops_cleanly():
    calls, results = [], []

    def reader():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError
        return Status(True)
    poller = Poller(reader, 20)
    poller.status.connect(results.append)
    wait(lambda: len(results) >= 3)
    poller.close()
    assert [r.connected for r in results[:3]] == [False, True, True]
    count = len(calls)
    time.sleep(0.1)
    assert len(calls) == count


ON = Status(True, Identity(16, "x"), 6, Battery(59, False), PATCHED, 0x045E, 0x028E)


def test_texts():
    assert page.state_text(Status(False)) == "Dongle não conectado"
    assert "original" in page.state_text(Status(True, patch=ORIGINAL))
    assert "desligado" in page.state_text(Status(True, patch=PATCHED))
    assert page.state_text(ON) == "Em uso"
    assert page.duration(15600) == "4 h 20 min" and page.duration(3600) == "1 h" and page.duration(59) == "1 min"
    assert page.estimate_text(ON, Remaining(15600, "high")) == "Cerca de 4 h 20 min restantes"
    assert "inicial" in page.estimate_text(ON, Remaining(15600, "low"))
    assert "aprendendo" in page.estimate_text(ON, None)
    assert page.estimate_text(Status(False), Remaining(15600, "high")) == ""     # an old estimate is not shown
    assert page.health_text(Health("collecting", 2, None, None, None)) == "Coletando dados: 2 de 4 descargas completas"
    assert page.health_text(Health("ok", 5, 18000, 15300, 0.85)) == \
        "Cerca de 85% da referência, ou aproximadamente 8 h 30 min de uso por carga"
    assert tooltip(Status(True, battery=Battery(59, True)), Remaining(15600, "high")) == "Nova Lite: 59% (carregando)"
    assert tooltip(ON, Remaining(15600, "high")) == "Nova Lite: 59%\nCerca de 4 h 20 min restantes"
    assert tooltip(ON) == "Nova Lite: 59%"
    assert tooltip(Status(False, battery=Battery(60, False, False)), Remaining(15600, "high")) == "Nova Lite: 60–69%"
    assert {name: value for name, value, _ in device_rows(ON)} == {"Versão": "V16", "Patch de bateria": "Instalado",
                                     "Modo USB": "XInput", "Identificação USB": "045E:028E"}
    assert device_rows(Status(False)) == [] == device_rows(None)


@pytest.mark.parametrize("size", [16, 20, 24, 32, 40, 48])
@pytest.mark.parametrize("battery", [None, Battery(0, False), Battery(59, True), Battery(100, False)])
def test_icons(size, battery):
    assert not battery_icon(battery).pixmap(size, size).isNull()


@pytest.mark.parametrize("battery, text", [(Battery(59, False), "59"), (Battery(100, False), "100"), (Battery(0, False), "0"),
                                           (Battery(60, False, False), "60+"), (Battery(0, False, False), "<10"),
                                           (Battery(100, False, False), "100")])
def test_number_icon(battery, text):
    assert number(battery) == text
    for size in (16, 32):
        for light in (True, False):
            assert not number_icon(battery, light).pixmap(size, size).isNull()


@pytest.mark.parametrize("days", [1, 7, 30])
def test_chart_ticks_are_round_and_inside(days):
    end = time.time()
    found = charts.ticks(end - days * 86400, end, days)
    assert 4 <= len(found) <= 8
    assert all(end - days * 86400 <= ts <= end for ts, _ in found)


def test_chart_breaks_at_gaps_but_not_at_charging():
    now = time.time()
    c = charts.HistoryChart()
    c.resize(800, 300)
    c.set_data([Reading(now - 9000 + i * 30, 50, False) for i in range(50)]
               + [Reading(now - 3000 + i * 30, 60, i >= 20) for i in range(50)])
    c.grab()
    lines, charges = c._shape[6:]
    assert len(lines) == 2 and len(charges) == 1


def test_chart_empty_single_and_huge():
    now = time.time()
    c = charts.HistoryChart()
    c.resize(800, 300)
    c.grab()
    c.set_data([Reading(now - 10, 50, False)])
    c.hover = 780
    c.grab()
    c.set_data([Reading(now - 2_500_000 + i * 25, i % 101, i % 5000 < 900) for i in range(100_000)])
    c.set_days(30)
    c.grab()
    assert 0 < sum(map(len, c._shape[6])) < 10_000
    c.show()                            # a hidden widget gets a resize event on every grab, which drops the drawing
    c.grab()
    start = time.perf_counter()
    for x in range(50, 750, 70):        # moving the mouse must not rebuild anything
        c.hover = x
        c.grab()
    assert time.perf_counter() - start < 2
    c.close()


class FakeXinput:
    def __init__(self):
        self.calls, self.slots = [], [0]

    def connected_slots(self):
        return list(self.slots)

    def get_state(self, slot):
        if slot in self.slots:
            return SimpleNamespace(buttons=frozenset({"a", "l3"}), lt=1.0, rt=.3, left=(1, 1), right=(0, -1), packet=7)

    def describe(self, slot):
        return "", str(slot + 1), "XInput"

    def release(self):
        pass

    def has_vibration(self, slot):
        return True

    def vibrate(self, *args):
        self.calls.append(args)


@pytest.mark.parametrize("stop", ["hide", "gone", "timer", "other"])
def test_vibration_always_stops(stop, monkeypatch):
    monkeypatch.setattr("novalite.ui_painel.pages.tester.RUMBLE_MS", 30)
    api = FakeXinput()
    if stop == "other":
        api.slots = [0, 1]
    p = PadPage(api)
    p.set_active(True)
    p.vibrate(1, 1)
    assert api.calls[-1][1] > 0
    if stop == "hide":
        p.set_active(False)
    elif stop == "gone":
        api.slots = []
        p._read()
    elif stop == "other":
        p.slots.setCurrentIndex(1)
    else:
        wait(lambda: len(api.calls) > 1)
    assert api.calls[-1] == (0, 0, 0)
    p.set_active(False)


def test_circularity_follows_the_sticks_while_on():
    api = FakeXinput()
    p = PadPage(api)
    p.set_active(True)
    assert all(dial.trace is None for dial in p.dials)
    p.circularity.setChecked(True)
    p._read()
    assert all(dial.trace.reached == 0 for dial in p.dials)        # nothing changed since the last frame
    api.get_state = lambda slot: SimpleNamespace(buttons=frozenset(), lt=0, rt=0, left=(1, 0), right=(0, -0.1), packet=8)
    p._read()
    assert [dial.trace.farthest[0] for dial in p.dials] == [1, None] and p.dials[1].trace.reached == 0
    p.dials[1].trace.farthest[:] = [1.02] * len(p.dials[1].trace.farthest)
    assert p.dials[1].trace.error() == pytest.approx(0.02)
    for dial in p.dials:
        dial.grab()          # draws an incomplete and a complete contour
    p.circularity.setChecked(False)
    assert all(dial.trace is None for dial in p.dials)
    p.circularity.setChecked(True)
    assert all(dial.trace.reached == 0 for dial in p.dials)
    p.set_active(False)


def test_circularity_starts_again_for_another_controller():
    api = FakeXinput()
    api.slots = [0, 1]
    p = PadPage(api)
    p.set_active(True)
    p.circularity.setChecked(True)
    p.dials[0].trace.add(1, 0)
    p.slots.setCurrentIndex(1)
    assert p.dials[0].trace.reached == 0
    p.dials[0].trace.add(1, 0)
    api.slots = [0]
    p.scan()
    assert p.dials[0].trace.reached == 0
    p.set_active(False)


def test_no_vibration_while_hidden():
    api = FakeXinput()
    p = PadPage(api)
    p.vibrate(1, 1)
    assert api.calls == []


class NoRegistry:
    def enabled(self):
        return False

    def set_enabled(self, _):
        raise AssertionError("unexpected registry write")


class FakeRegistry:
    """The only value of the only key that the program uses."""
    HKEY_CURRENT_USER = REG_SZ = None

    def __init__(self, value=None, locked=False):
        self.value, self.locked = value, locked

    def OpenKey(self, *_):
        return nullcontext()

    def CreateKey(self, *_):
        if self.locked:
            raise PermissionError
        return nullcontext()

    def QueryValueEx(self, *_):
        if self.value is None:
            raise FileNotFoundError
        return self.value, 1

    def SetValueEx(self, *args):
        self.value = args[-1]

    def DeleteValue(self, *_):
        self.value = None


OLD, NEW = '"C:/old/NovaLite.exe" --tray', '"C:/new/NovaLite.exe" --tray'


@pytest.mark.parametrize("frozen, before, locked, after", (
    (True, OLD, False, NEW),            # updated to another folder
    (True, NEW, False, NEW),
    (True, None, False, None),          # never turned on by itself
    (True, OLD, True, OLD),             # Windows refuses: the program still opens
    (False, OLD, False, OLD),           # running from source
))
def test_start_with_windows_follows_the_new_version(monkeypatch, frozen, before, locked, after):
    registry = FakeRegistry(before, locked)
    monkeypatch.setattr(settings_page, "winreg", registry)
    monkeypatch.setattr(settings_page, "sys", SimpleNamespace(frozen=frozen, executable="C:/new/NovaLite.exe"))
    settings_page.Startup().follow()
    assert registry.value == after


def test_start_with_windows_on_and_off(monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setattr(settings_page, "winreg", registry)
    monkeypatch.setattr(settings_page, "sys", SimpleNamespace(frozen=True, executable="C:/new/NovaLite.exe"))
    startup = settings_page.Startup()
    startup.set_enabled(True)
    assert registry.value == NEW and startup.enabled()
    startup.set_enabled(False)
    assert registry.value is None and not startup.enabled()


def test_window(tmp_path):
    api = FakeXinput()
    w = Window(tmp_path, reader=lambda: ON, xinput_api=api, startup=NoRegistry())
    w.show()
    wait(lambda: w.battery.percent.text() == "59%" and len(w.battery.chart.readings) == 1)
    for i in range(4):
        w.nav.setCurrentRow(i)
        assert w.tester.active == (i == 1)
        w.grab()
    w.nav.setCurrentRow(1)
    w.tester.vibrate(1, 1)
    w.settings.setValue("close", TRAY)
    w.close()                               # hides to the tray
    assert not w.isVisible() and not w.exiting and not w.tester.active and api.calls[-1] == (0, 0, 0)
    w.show_window()
    assert w.tester.active
    w.controller.clear.emit()
    wait(lambda: w.battery.chart.readings == [])
    w.shutdown()
    assert not w.tester.active


def test_settings_are_kept(tmp_path):
    w = Window(tmp_path, reader=lambda: Status(False), xinput_api=FakeXinput(), startup=NoRegistry())
    w.preferences.threshold.setValue(25)
    w.preferences.full.setChecked(True)
    w.shutdown()
    w.settings.sync()
    again = Window(tmp_path, reader=lambda: Status(False), xinput_api=FakeXinput(), startup=NoRegistry())
    assert (again.controller.alerts.threshold, again.controller.alerts.full_enabled) == (25, True)
    again.shutdown()


@pytest.fixture
def window(tmp_path):
    w = Window(tmp_path, reader=lambda: ON, xinput_api=FakeXinput(), startup=NoRegistry())
    w.show()
    yield w
    w.shutdown()


def test_nothing_is_claimed_before_the_first_reading():
    p = page.BatteryPage(lambda: None)
    assert p.state.text() == "Procurando o dongle…" and p.percent.isHidden() and p.installer.isHidden()
    p.set_status(Status(True, patch=ORIGINAL))
    assert not p.installer.isHidden() and "patch" in p.estimate.text()
    p.set_status(ON)
    assert p.percent.text() == "59%" and not p.percent.isHidden() and p.installer.isHidden()


def test_refresh_shows_progress_and_ends(window):
    wait(lambda: window.status == ON)
    button = window.firmware.refresh
    button.click()
    assert button.busy and not button.isEnabled()
    wait(lambda: not button.busy and button.isEnabled())


def test_small_windows_hide_the_navigation_labels(window):
    window.resize(600, 600)
    wait(lambda: window.nav.narrow)
    window.resize(1000, 700)
    wait(lambda: not window.nav.narrow)


def test_clearing_asks_first_and_reports(window, monkeypatch):
    wait(lambda: len(window.battery.chart.readings) == 1)
    answer = [False]
    monkeypatch.setattr("novalite.ui_painel.app.dialogs.confirm", lambda *a: answer[0])
    window.clear_history()
    assert window.preferences.history_status.text() == ""
    answer[0] = True
    window.clear_history()
    wait(lambda: window.preferences.history_status.text() == "Histórico apagado.")


@pytest.mark.parametrize("folder,tone", [("", "success"), ("missing/", "error")])
def test_export_reports(window, tmp_path, monkeypatch, folder, tone):
    wait(lambda: len(window.battery.chart.readings) == 1)
    target = tmp_path / f"{folder}out.csv"
    monkeypatch.setattr("novalite.ui_painel.app.QFileDialog.getSaveFileName", lambda *a: (str(target), ""))
    window.export_history()
    assert window.preferences.history_status.mark.tone == tone
    assert target.exists() == (tone == "success")


def test_theme_choice_is_kept(window):
    window.preferences.theme.group.button(2).click()
    assert window.settings.value("theme") == "dark"
    window.preferences.theme.group.button(0).click()
    assert window.settings.value("theme") == "system"


def test_number_near_the_clock(window):
    wait(lambda: window.status == ON)
    drawn = window.tray.icon().cacheKey()
    window.preferences.icon.group.button(1).click()
    assert window.settings.value("tray_number", type=bool) and window.tray.icon().cacheKey() != drawn
    window.set_status(Status(False))        # nothing to count
    window._rebuild()
    assert window.preferences.icon.value() is True


def test_latest_version():
    def opened(address):
        return lambda url, timeout: nullcontext(SimpleNamespace(geturl=lambda: address))
    assert latest(opened(PAGE.replace("latest", "tag/v0.10.1"))) == "0.10.1"
    for other in (PAGE, PAGE.replace("/latest", ""), PAGE.replace("latest", "tag/other-v1.0")):
        with pytest.raises(ValueError):
            latest(opened(other))
    assert is_newer("0.10.0", "0.9.9") and not is_newer("0.3.0", "0.3.0") and not is_newer("0.2.9", "0.3.0")


def no_internet():
    raise OSError


@pytest.mark.parametrize("find, state, text, button", (
    (lambda: "99.0.0", AVAILABLE, "A versão 99.0.0 está disponível.", "Baixar"),
    (lambda: "0.0.1", LATEST, "Você já tem a versão mais recente.", "Procurar atualizações"),
    (no_internet, FAILED, "Não foi possível procurar atualizações. Verifique a internet e tente de novo.", "Procurar atualizações"),
))
def test_updates(tmp_path, monkeypatch, find, state, text, button):
    asked, opened = [], []
    updates = Updates(lambda: asked.append(1) or find())
    monkeypatch.setattr(settings_page.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    w = Window(tmp_path, reader=lambda: ON, xinput_api=FakeXinput(), startup=NoRegistry(), updates=updates)
    assert not asked                        # only when the user clicks
    w.preferences.update_button.click()
    wait(lambda: updates.state == state)
    assert w.preferences.update_status.text() == text and w.preferences.update_button.text() == button
    w._rebuild()                            # the answer survives a change of language
    assert w.preferences.update_status.text() == text
    if state == AVAILABLE:
        w.preferences.update_button.click()
        assert opened == [PAGE] and len(asked) == 1
    w.shutdown()


def test_warning_level_follows_the_settings(window):
    window.preferences.threshold.setValue(30)
    assert window.battery.scale.threshold == 30
    window.preferences.low.click()
    assert window.battery.scale.threshold is None and not window.preferences.threshold.isEnabled()


def test_chart_by_keyboard():
    now = time.time()
    c = charts.HistoryChart()
    c.resize(800, 300)
    c.set_data([Reading(now - 3600 + i * 60, 50, False) for i in range(60)])
    c.grab()
    QTest.keyClick(c, Qt.Key.Key_Left)
    last = c.hover
    QTest.keyClick(c, Qt.Key.Key_Left)
    assert c.hover < last
    QTest.keyClick(c, Qt.Key.Key_Escape)
    assert c.hover is None


def test_charging_animation_only_runs_on_screen(window):
    wait(lambda: window.status == ON)
    scale = window.battery.scale
    scale.set_battery(Battery(50, True))
    wait(lambda: scale._timer.isActive())
    window.nav.setCurrentRow(2)
    wait(lambda: not scale._timer.isActive())


class Shown(QObject):
    """Records every widget that appears as a window of its own."""

    def __init__(self):
        super().__init__()
        self.seen = []

    def eventFilter(self, target, event):
        if event.type() == QEvent.Type.Show and getattr(target, "isWindow", lambda: False)():
            self.seen.append(type(target).__name__)
        return False


def test_building_the_windows_shows_no_stray_window(tmp_path, qapp):
    from novalite.ui_instalador.app import Installer
    spy = Shown()
    qapp.installEventFilter(spy)
    w = Window(tmp_path, reader=lambda: ON, xinput_api=FakeXinput(), startup=NoRegistry())
    wait(lambda: w.status == ON)
    installer = Installer(w, settings=w.settings, find=lambda: [], read=lambda: ON)
    qapp.processEvents()
    qapp.removeEventFilter(spy)
    installer.done(0)
    w.shutdown()
    assert spy.seen == []


def test_language_changes_at_once_and_is_kept(window):
    wait(lambda: window.battery.percent.text() == "59%" and len(window.battery.chart.readings) == 1)
    window.nav.setCurrentRow(3)
    window.preferences.language.chosen.emit("en")
    wait(lambda: window.nav.item(0).text() == "Battery")
    assert window.nav.currentRow() == 3 and window.windowTitle() == "Nova Lite Panel"
    assert window.battery.state.text() == "In use" and window.battery.percent.text() == "59%"
    assert len(window.battery.chart.readings) == 1 and window.settings.value("language") == "en"
    assert [a.text() for a in window.menu.actions() if a.text()] == ["Open panel", "Refresh now", "Exit"]
    window.preferences.language.chosen.emit("")
    wait(lambda: window.nav.item(0).text() == "Bateria")


def test_installer_belongs_to_the_panel(window, qapp):
    window.open_installer(patch=True)
    installer = window.installer
    assert installer.isVisible() and installer.patch and installer.parent() is window
    window.open_installer()
    assert window.installer is installer        # one at a time
    installer.page(3).job = type("Job", (), {"finished": False, "poll": lambda self: []})()     # writing
    asked = []
    installer.warn_busy = lambda: asked.append(1)
    window.leave()
    assert asked and not window.exiting
    installer.page(3).job = None
    installer.reject()
    wait(lambda: window.installer is None)


@pytest.mark.parametrize("maximized", (False, True))
def test_minimizing_goes_to_the_tray(window, maximized):
    if maximized:
        window.showMaximized()
    window.setWindowState(window.windowState() | Qt.WindowState.WindowMinimized)
    wait(lambda: not window.isVisible())
    assert not window.exiting and window.settings.value("tray_notice", type=bool)
    window.show_window()
    assert window.isVisible() and not window.isMinimized() and window.isMaximized() == maximized


def test_minimizing_with_the_installer_open_keeps_it_in_the_taskbar(window, qapp):
    window.open_installer()
    window.showMinimized()
    qapp.processEvents()
    assert window.isVisible() and window.isMinimized()
    window.installer.reject()
    wait(lambda: window.installer is None)


def answer(monkeypatch, result, keep=False):
    """Answers the question of the X as a person would; returns the list of times it was asked."""
    asked = []

    def exec_(question):
        asked.append(question)
        question.again.setChecked(keep)
        return result
    monkeypatch.setattr(CloseQuestion, "exec", exec_)
    return asked


@pytest.mark.parametrize("result, exiting, visible", ((CloseQuestion.EXIT, True, False),
                                                      (QDialog.DialogCode.Accepted, False, False),
                                                      (QDialog.DialogCode.Rejected, False, True)))     # Esc or its X
def test_the_x_asks_without_a_choice(window, monkeypatch, result, exiting, visible):
    asked = answer(monkeypatch, result)
    window.close()
    QTest.qWait(50)
    assert len(asked) == 1 and window.exiting == exiting and window.isVisible() == visible
    assert window.settings.value("close") is None and window.preferences.closing.value() == ASK
    if not exiting:
        window.close()
        assert len(asked) == 2              # asks again: nothing was kept


def test_going_on_in_the_background_tells_where_the_panel_is_the_first_time(window, monkeypatch):
    shown = []
    window.tray.showMessage = lambda *args: shown.append(args)
    answer(monkeypatch, QDialog.DialogCode.Accepted)
    window.close()
    window.show_window()
    window.close()
    assert len(shown) == 1 and shown[0][0] == "O painel continua aberto"


@pytest.mark.parametrize("result, choice", ((CloseQuestion.EXIT, QUIT), (QDialog.DialogCode.Accepted, TRAY)))
def test_the_answer_can_be_kept_and_shows_in_the_settings(window, monkeypatch, result, choice):
    asked = answer(monkeypatch, result, keep=True)
    window.close()
    QTest.qWait(50)
    assert window.settings.value("close") == choice and window.preferences.closing.value() == choice
    if choice == TRAY:
        window.show_window()
        window.close()
        assert len(asked) == 1 and not window.isVisible() and not window.exiting


def test_a_cancelled_question_keeps_nothing(window, monkeypatch):
    answer(monkeypatch, QDialog.DialogCode.Rejected, keep=True)
    window.close()
    assert window.settings.value("close") is None and window.isVisible()


@pytest.mark.parametrize("choice, exiting", ((QUIT, True), (TRAY, False)))
def test_a_choice_made_in_the_settings_is_followed(window, monkeypatch, choice, exiting):
    asked = answer(monkeypatch, QDialog.DialogCode.Rejected)
    segments = window.preferences.closing
    segments.group.button(segments.values.index(choice)).click()
    assert window.settings.value("close") == choice
    window.close()
    QTest.qWait(50)
    assert not asked and window.exiting == exiting and not window.isVisible()


def test_the_choice_can_go_back_to_asking(window, monkeypatch):
    window.settings.setValue("close", TRAY)
    window.preferences.show_close()
    segments = window.preferences.closing
    assert segments.value() == TRAY
    segments.group.button(segments.values.index(ASK)).click()
    asked = answer(monkeypatch, QDialog.DialogCode.Rejected)
    window.close()
    assert asked and window.settings.value("close") == ASK and window.isVisible()


def test_an_unknown_kept_choice_asks(window, monkeypatch):
    window.settings.setValue("close", "something else")
    asked = answer(monkeypatch, QDialog.DialogCode.Rejected)
    window.close()
    assert asked and window.isVisible()


@pytest.mark.parametrize("writing", (False, True))
@pytest.mark.parametrize("choice", (ASK, QUIT, TRAY))
def test_with_the_installer_open_the_x_leaves_everything_as_it_is(window, monkeypatch, choice, writing):
    """Qt holds back the X of a window behind the installer; a close from elsewhere neither exits nor hides."""
    asked = answer(monkeypatch, CloseQuestion.EXIT)
    window.settings.setValue("close", choice)
    window.open_installer()
    installer, warned = window.installer, []
    installer.warn_busy = lambda: warned.append(1)
    if writing:
        installer.page(3).job = type("Job", (), {"finished": False, "poll": lambda self: []})()
    window.close()
    QTest.qWait(50)
    assert not asked and not window.exiting and window.isVisible() and installer.isVisible()
    assert bool(warned) == writing
    installer.page(3).job = None
    installer.reject()
    wait(lambda: window.installer is None)


def test_exit_in_the_tray_menu_does_not_ask(window, monkeypatch):
    asked = answer(monkeypatch, QDialog.DialogCode.Rejected)
    next(a for a in window.menu.actions() if a.text() == "Sair").trigger()
    assert not asked and window.exiting and not window.isVisible()


def test_windows_ending_the_session_does_not_ask(window, monkeypatch):
    asked = answer(monkeypatch, QDialog.DialogCode.Rejected)
    monkeypatch.setattr(QApplication, "isSavingSession", lambda self: True)
    window.close()
    assert not asked and not window.exiting
    window.shutdown()                       # what the end of the session does next, by aboutToQuit
    assert window.exiting and not window.isVisible()


def test_the_question_has_both_ways_out_and_enter_goes_on_in_the_background(window):
    question = CloseQuestion(window)
    assert question.yes.isDefault() and not question.exit.isDefault() and not question.again.isChecked()
    assert [question.yes.text(), question.exit.text()] == ["Continuar em segundo plano", "Sair"]
    for click, result in ((question.exit.click, CloseQuestion.EXIT), (question.yes.click, QDialog.DialogCode.Accepted),
                          (lambda: QTest.keyClick(question, Qt.Key.Key_Escape), QDialog.DialogCode.Rejected)):
        question.open()
        click()
        assert not question.isVisible() and question.result() == result
    question.deleteLater()


def test_version_is_the_same_everywhere():
    import tomllib
    from pathlib import Path

    from novalite import VERSION
    project = Path(__file__).parents[1] / "pyproject.toml"
    assert tomllib.loads(project.read_text("utf-8"))["project"]["version"] == VERSION


def test_a_change_of_devices_is_noticed_at_once(qapp):
    seen, plugged = [], [1]
    poller = Poller(lambda: seen.append(plugged[0]) or Status(bool(plugged[0])), 60000, lambda: plugged[0], 10)
    try:
        wait(lambda: seen == [1])
        plugged[0] = 0
        wait(lambda: seen == [1, 0])
    finally:
        poller.close()


def test_battery_by_bluetooth(window):
    wait(lambda: len(window.battery.chart.readings) == 1)
    window.poller.close()
    window.controller.accept(Status(False, battery=Battery(60, False, exact=False), bluetooth=True))
    wait(lambda: window.battery.percent.text() == "60–69%")
    assert window.battery.state.text() == "Em uso" and "Bluetooth" in window.battery.estimate.text()
    assert "Bluetooth" in window.firmware.controller.state.text() and window.battery.installer.isHidden()
    wait(lambda: len(window.battery.chart.readings) == 1)       # too coarse for the history


def test_frequent_readings_do_not_fill_the_history(tmp_path):
    from novalite.ui_painel.controller import Controller
    now, recorded = [1000.0], []
    c = Controller(tmp_path / "h.db", lambda: now[0])
    c._record.connect(recorded.append)
    try:
        for at, percent in ((0, 50), (10, 50), (20, 50), (30, 50), (40, 49)):
            now[0] = 1000.0 + at
            c.accept(Status(True, battery=Battery(percent, False)))
        assert [b.percent for b in recorded] == [50, 50, 49]
        for at, percent, charging in ((42, 48, False), (44, 49, False), (46, 48, False), (48, 48, True), (50, 49, True),
                                      (52, 48, True)):
            now[0] = 1000.0 + at
            c.accept(Status(True, battery=Battery(percent, charging)))
        # the level wavers every 2 s: kept once in 10 s, but charging is kept at once
        assert [(b.percent, b.charging) for b in recorded[3:]] == [(48, True)]
    finally:
        c.close()


def test_time_to_a_full_charge_only_while_charging_through_the_dongle():
    charging = Status(True, battery=Battery(59, True))
    full = Remaining(2700, "high")
    assert page.estimate_text(charging, None, full) == "Carga completa em cerca de 45 min"
    assert page.estimate_text(charging, None, Remaining(2700, "low")) == \
        "Carga completa em cerca de 45 min (estimativa inicial)"
    assert page.estimate_text(charging, Remaining(15600, "high"), None) == ""   # no number without completed charges
    assert page.estimate_text(charging, None, Remaining(30, "high")) == ""      # done in less than a minute
    assert page.estimate_text(ON, Remaining(15600, "high"), full) == "Cerca de 4 h 20 min restantes"
    by_bluetooth = Status(False, battery=Battery(50, True, False), bluetooth=True)
    assert page.estimate_text(by_bluetooth, None, full) == ""
    assert tooltip(charging, Remaining(15600, "high"), full) == \
        "Nova Lite: 59% (carregando)\nCarga completa em cerca de 45 min"
    assert tooltip(charging, None, None) == "Nova Lite: 59% (carregando)"
    assert tooltip(by_bluetooth, None, full) == "Nova Lite: 50–59% (carregando)"
    assert tooltip(ON, Remaining(15600, "high"), full) == "Nova Lite: 59%\nCerca de 4 h 20 min restantes"


def test_page_shows_the_charge_estimate_from_the_history(tmp_path):
    from novalite.battery.store import Store
    from novalite.ui_painel.controller import Controller
    # a completed charge from 50% to the end in 50 minutes, a point a minute and 0 min at 100%
    with Store(tmp_path / "h.db") as store:
        for minute in range(51):
            store.add(Reading(minute * 60.0, 50 + minute, True))
        store.add(Reading(51 * 60.0, 100, False))
    now = [10000.0]
    c = Controller(tmp_path / "h.db", lambda: now[0])
    p, emitted = page.BatteryPage(lambda: None), []
    c.history.connect(lambda *args: (emitted.append(args), p.set_history(*args)))
    try:
        charging = Status(True, battery=Battery(70, True))
        p.set_status(charging)
        for at in range(0, 300, 30):
            now[0] = 10000.0 + at
            c.accept(Status(True, battery=Battery(70, True)))
        wait(lambda: len(emitted) >= 10)
        assert len(emitted[-1]) == 4 and emitted[-1][3] is not None
        assert p.estimate.text().startswith("Carga completa em cerca de") and not p.estimate.isHidden()
        p.set_status(ON)
        assert p.estimate.text() == "Tempo restante: aprendendo com o seu uso"
    finally:
        c.close()


def test_the_level_shown_is_steady_and_the_history_keeps_the_readings(tmp_path):
    from novalite.ui_painel.controller import Controller
    now, recorded, emitted, notices = [1000.0], [], [], []
    c = Controller(tmp_path / "h.db", lambda: now[0])
    c._record.connect(recorded.append)
    c.changed.connect(emitted.append)
    c.notice.connect(notices.append)
    c.alerts.threshold = 46
    try:
        for at, percent in enumerate((47, 46, 47, 46, 47, 46, 47)):
            now[0] = 1000.0 + 2 * at
            c.accept(Status(True, identity=Identity(16, "Nova Lite"), battery=Battery(percent, False), patch=PATCHED))
        assert [s.battery.percent for s in emitted] == [47] * 7
        assert all(s.identity == Identity(16, "Nova Lite") and s.patch == PATCHED for s in emitted)
        assert [b.percent for b in recorded] == [47, 46]                # as before: the readings, once in 10 s
        assert notices == []                                            # 46 was read, but not shown
        bluetooth = Status(False, battery=Battery(60, False, exact=False), bluetooth=True)
        c.accept(bluetooth)
        assert emitted[-1] is bluetooth
    finally:
        c.close()
