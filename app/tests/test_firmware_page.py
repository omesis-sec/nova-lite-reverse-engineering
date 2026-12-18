"""The Firmware page (ui_painel/pages/firmware.py): the dongle and the controller side by side, the controller's patches only
from the records of this program's writings, and its E2 by cable once per connection, only with the page in sight."""
import functools
from datetime import datetime

import pytest

from novalite.device.a5 import Battery, Identity
from novalite.device.dongle import PATCHED, WAITING, Status
from novalite.device.profile import SessionError
from novalite.firmware import catalog, history
from novalite.ui_instalador import app as installer_app
from novalite.ui_instalador.app import ControllerStatus
from novalite.ui_painel import app as panel_app
from novalite.ui_painel.app import Window
from novalite.ui_painel.pages import firmware
from test_history import T, record, writing
from test_painel import FakeXinput, NoRegistry, wait

DONGLE = Status(True, Identity(16, "ZJ-T4N_DO"), 6, Battery(59, False), PATCHED, 0x45E, 0x28E)
CABLE = Status(False, cable=True)
BOTH = Status(True, vid=WAITING[0], pid=WAITING[1], patch=PATCHED, cable=True)    # the dongle waits: its controller is by cable
NOTHING = Status(False)
V70 = ControllerStatus(True, Identity(70, "ZJ-T4N_LI"))
FIRMWARE = 2        # its row in the sidebar
WHEN = datetime.fromtimestamp(T + 10.3).strftime("%d/%m")        # the end of the writing in test_history.writing


def facts(section):
    """(name, value, note) of each line."""
    found = [section.facts.itemAt(i).widget() for i in range(section.facts.count())]
    return [(f.name.text(), f.value.text(), f.note.text()) for f in found]


def value(section, name):
    return next(v for n, v, _ in facts(section) if n == name)


def note(section, name):
    return next(t for n, _, t in facts(section) if n == name)


def wrote(image):
    record(history.folder(), image.id, *writing(image))


class Reads:
    """A fake E2 by cable: counts the times it is asked."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def __call__(self):
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def reads(monkeypatch):
    fake = Reads(V70)
    monkeypatch.setattr(firmware, "read_controller", fake)
    return fake


@pytest.fixture
def make_window(tmp_path):
    made = []

    def make(status=NOTHING):
        current = [status]
        w = Window(tmp_path / f"w{len(made)}", reader=lambda: current[0], xinput_api=FakeXinput(), startup=NoRegistry())
        w.current = current
        made.append(w)
        w.show()
        return w
    yield make
    for w in made:
        w.shutdown()


def show(w, status):
    """What the panel's reading says from now on."""
    w.current[0] = status
    w.poller.refresh()
    wait(lambda: w.status == status)


def test_the_tab_is_called_firmware(make_window):
    w = make_window()
    assert w.nav.item(FIRMWARE).text() == "Firmware" and w.pages.widget(FIRMWARE) is w.firmware
    assert w.firmware.heading.text() == "Firmware"


@pytest.mark.parametrize("status, dongle_state, controller_state", [
    (NOTHING, "Dongle não conectado", "Controle não conectado"),
    (DONGLE, "Dongle conectado", "Controle conectado pelo dongle"),
    (CABLE, "Dongle não conectado", "Controle conectado pelo cabo"),
    (BOTH, "Dongle conectado", "Controle conectado pelo cabo"),
    (Status(False, battery=Battery(60, False, exact=False), bluetooth=True), "Dongle não conectado",
     "Controle conectado por Bluetooth"),
])
def test_both_devices_in_each_state(make_window, reads, status, dongle_state, controller_state):
    w = make_window(status)
    wait(lambda: w.status == status)
    w.nav.setCurrentRow(FIRMWARE)
    page = w.firmware
    assert page.dongle.state.text() == dongle_state and page.controller.state.text() == controller_state
    assert value(page.dongle, "Última gravação por este app") == "Nenhuma neste computador"
    assert value(page.controller, "Patches") == "Não informados"
    if status is DONGLE:
        assert value(page.dongle, "Versão") == "V16" and value(page.dongle, "Patch de bateria") == "Instalado"
    if status.cable:
        wait(lambda: value(page.controller, "Versão") == "V70")
        assert not page.controller.hint.isVisible() and reads.calls == 1
    else:
        assert value(page.controller, "Versão") == "Não lida" and reads.calls == 0
        assert "cabo" in page.controller.hint.text()


@pytest.mark.parametrize("image, patches", [(catalog.TURBO_LOCK, "Patch do turbo"),
                                            (catalog.TURBO_LOCK_LED_COLOR, "Patch do turbo e do LED: cor pela bateria"),
                                            (catalog.ORIGINAL_V70, "Nenhum (firmware oficial)")])
def test_the_controller_patches_come_from_the_record_as_written_never_as_checked(make_window, reads, image, patches):
    wrote(image)
    w = make_window()
    w.nav.setCurrentRow(FIRMWARE)
    section = w.firmware.controller
    assert value(section, "Patches") == patches
    assert note(section, "Patches") == f"Gravado por este app em {WHEN}. O controle não informa os patches."
    assert value(section, "Versão") == "V70" and f"Gravada por este app em {WHEN}" in note(section, "Versão")
    said = " ".join(" ".join(line) for line in facts(section)).lower()
    assert "conferid" not in said and "instalad" not in said
    assert value(w.firmware.dongle, "Última gravação por este app") == "Nenhuma neste computador"


def test_the_dongle_section_shows_its_last_writing(make_window):
    wrote(catalog.BATTERY_V2)
    w = make_window(DONGLE)
    wait(lambda: w.status == DONGLE)
    section = w.firmware.dongle
    assert value(section, "Última gravação por este app") == "Patch de bateria (v2)"
    assert note(section, "Última gravação por este app").startswith(f"Em {WHEN}, às ")
    assert value(w.firmware.controller, "Patches") == "Não informados"


def test_the_record_is_read_again_after_the_installer(make_window, monkeypatch):
    monkeypatch.setattr(panel_app, "Installer", functools.partial(
        installer_app.Installer, find=lambda: [], read=lambda: NOTHING, read_controller=lambda: ControllerStatus(False)))
    w = make_window()
    w.nav.setCurrentRow(FIRMWARE)
    w.firmware.controller.install.click()
    wrote(catalog.TURBO_LOCK)
    w.installer.reject()
    wait(lambda: w.installer is None)
    assert value(w.firmware.controller, "Patches") == "Patch do turbo"


@pytest.mark.parametrize("section, target", [("dongle", catalog.DONGLE), ("controller", catalog.CONTROLLER)])
def test_each_button_opens_the_installer_on_its_device(make_window, monkeypatch, section, target):
    monkeypatch.setattr(panel_app, "Installer", functools.partial(
        installer_app.Installer, find=lambda: [], read=lambda: NOTHING, read_controller=lambda: ControllerStatus(False)))
    w = make_window()
    w.nav.setCurrentRow(FIRMWARE)
    getattr(w.firmware, section).install.click()
    installer = w.installer
    assert installer.target == target and installer.page(0).device_choice.value() == target
    assert not installer.patch
    installer.reject()
    wait(lambda: w.installer is None)


def test_the_battery_page_still_opens_it_on_the_dongle_with_the_patch(make_window, monkeypatch):
    opened = []
    monkeypatch.setattr(panel_app, "Installer", lambda *a, **k: opened.append((a[1:], k)) or _NoInstaller())
    w = make_window()
    w.open_installer(patch=True)
    assert opened == [((True,), {"target": catalog.DONGLE})]
    w.installer = None


class _NoInstaller:
    """Enough of an installer for open_installer."""
    finished = type("Signal", (), {"connect": lambda self, f: None})()

    def __getattr__(self, name):
        return lambda *a, **k: None


def test_e2_goes_once_per_connection_and_only_with_the_page_in_sight(make_window, reads):
    w = make_window(CABLE)
    wait(lambda: w.status == CABLE)
    for _ in range(3):
        w.poller.refresh()
    wait(lambda: w.adjuster.cable)
    assert reads.calls == 0                 # the Battery page is in sight
    w.nav.setCurrentRow(FIRMWARE)
    wait(lambda: value(w.firmware.controller, "Versão") == "V70")
    for _ in range(3):                      # more readings of the panel: nothing more is asked
        w.poller.refresh()
        wait(lambda: w.status == CABLE)
    w.firmware.refresh.click()              # nor by Refresh, after a version that came
    w._rebuild()                            # nor when the language changes: the page is built again
    assert value(w.firmware.controller, "Versão") == "V70"
    assert reads.calls == 1
    show(w, NOTHING)                        # the cable leaves: the version is forgotten
    assert value(w.firmware.controller, "Versão") == "Não lida"
    show(w, CABLE)                          # and comes back: a new connection
    wait(lambda: reads.calls == 2)
    w.nav.setCurrentRow(0)
    show(w, NOTHING)
    show(w, CABLE)
    w.poller.refresh()
    wait(lambda: w.status == CABLE)
    assert reads.calls == 2                 # out of sight
    w.hide()
    w.nav.setCurrentRow(FIRMWARE)
    assert reads.calls == 2                 # the window in the tray
    w.show()
    wait(lambda: reads.calls == 3)


def test_a_version_that_did_not_come_is_asked_again_only_by_refresh(make_window, monkeypatch):
    fake = Reads(SessionError("No reply to E2"), V70)
    monkeypatch.setattr(firmware, "read_controller", fake)
    w = make_window(CABLE)
    wait(lambda: w.status == CABLE)
    w.nav.setCurrentRow(FIRMWARE)
    section = w.firmware.controller
    wait(lambda: value(section, "Versão") == "Não informada")
    assert "Atualizar" in note(section, "Versão")
    for _ in range(3):
        w.poller.refresh()
    wait(lambda: w.status == CABLE)
    assert fake.calls == 1
    w.firmware.refresh.click()
    wait(lambda: value(section, "Versão") == "V70")
    assert fake.calls == 2


def test_a_reading_that_ends_after_the_cable_left_is_ignored():
    reading = firmware.CableReading(read=lambda: V70)
    reading.set_cable(True)
    reading._finished(reading._generation - 1, V70)
    assert reading.result is None
    reading._finished(reading._generation, ControllerStatus(False))      # it left the USB meanwhile
    assert reading.result == ControllerStatus(True)


def test_narrow_pages_put_the_controller_below_the_dongle(make_window):
    w = make_window()
    w.nav.setCurrentRow(FIRMWARE)
    w.resize(1200, 760)
    wait(lambda: w.firmware.columns.direction() == w.firmware.columns.Direction.LeftToRight)
    w.resize(560, 500)
    wait(lambda: w.firmware.columns.direction() == w.firmware.columns.Direction.TopToBottom)
