"""The controller's settings by cable in the Controller page: read once, apply, undo and save, each checked by reading
again, with a fake controller."""
import gc
import threading

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from novalite.device import a5, dongle
from novalite.device.profile import Deadzone, Profile, SessionError
from novalite.ui_painel.app import Window
from novalite.ui_painel.icons import tooltip
from novalite.ui_painel.pages import adjust
from novalite.ui_painel.pages.adjust import Adjuster, AdjustSection
from novalite.ui_painel.pages.battery import hint_text, state_text
from test_painel import FakeXinput, NoRegistry, wait
from test_profile import SAMPLE, FakeController, changed, frame, real_profile

D6, D7, PERSIST = 0xD6, 0xD7, 0x0E


@pytest.fixture(autouse=True)
def qapp(monkeypatch):
    """Every Adjuster made by a test has its thread stopped, even when the test fails."""
    app = QApplication.instance() or QApplication([])
    made, start = [], Adjuster.__init__

    def init(self, *args, **kwargs):
        start(self, *args, **kwargs)
        made.append(self)
    monkeypatch.setattr(Adjuster, "__init__", init)
    yield app
    for adjuster in made:
        adjuster.close()
    # The sections made here have no parent: free them now, in this thread. Collected later from a thread of another
    # test (subprocess reads its pipes in threads), a widget would be destroyed outside the GUI thread and Qt aborts.
    made.clear()
    gc.collect()


class Cable:
    """Opens the fake controller, or fails as if the cable were gone. Counts what each opening sent."""

    def __init__(self, controller=None, gone=False):
        self.controller, self.gone, self.opened = controller or FakeController(), gone, 0

    def __call__(self):
        self.opened += 1
        if self.gone:
            raise SessionError("The controller by cable is gone")
        return self

    def __enter__(self):
        return self.controller

    def __exit__(self, *_):
        pass

    def commands(self):
        """The commands sent, in order; a D7 counts once, by its first fragment."""
        return [p[2] for p in self.controller.written if p[0] == 0xA5 or p[0] == 0xA4 and p[3] == 1]


class Ignores(FakeController):
    """Accepts the D7 but keeps another profile: the reading after it will not match."""

    def reply_to(self, cmd, data):
        if cmd == D7:
            self.queue.append(frame(D7, b"\0"))
        else:
            super().reply_to(cmd, data)


class Stuck(FakeController):
    """Holds each write until released, as a controller that takes its time."""

    def __init__(self):
        super().__init__()
        self.release, self.done = threading.Event(), threading.Event()

    def write_report(self, report, timeout):
        if report[1] == 0xA4:
            self.release.wait(5)
        super().write_report(report, timeout)
        if report[1] == 0xA4 and len(report) <= 65 and report[2] < 64:
            self.done.set()


def spin(ms):
    """Runs the event loop for a while, for what must not happen."""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def ready(cable=None):
    cable = cable or Cable()
    adjuster = Adjuster(cable)
    section = AdjustSection(adjuster)
    adjuster.set_cable(True)
    wait(lambda: adjuster.current is not None and not adjuster.busy)
    return adjuster, section, cable


@pytest.fixture
def setup():
    adjuster, section, cable = ready()
    yield adjuster, section, cable
    adjuster.close()


def test_without_the_cable_nothing_is_opened_and_a_sentence_says_why():
    cable = Cable()
    adjuster = Adjuster(cable)
    section = AdjustSection(adjuster)
    adjuster.set_cable(False)
    assert not section.absent.isHidden() and section.editor.isHidden() and section.reading.isHidden()
    assert cable.opened == 0
    adjuster.close()


def test_it_reads_once_when_the_cable_appears(setup):
    adjuster, section, cable = setup
    assert adjuster.read_copy == adjuster.current == adjuster.saved == Profile(SAMPLE)
    assert cable.commands() == [D6] and section.absent.isHidden() and not section.editor.isHidden()
    assert [b.value() for b in section.zones["left"]] == [10, 6] and [b.value() for b in section.zones["right"]] == [10, 6]
    assert [b.value() for b in section.zones["lt"]] == [5, 5] and [b.value() for b in section.zones["rt"]] == [5, 5]
    assert not any(box.isChecked() for box in section.turbo.values())
    assert not section.apply_button.isEnabled() and not section.undo_button.isEnabled() and not section.save_button.isEnabled()
    adjuster.set_cable(True)                # the same cable, read again by the panel: nothing more is sent
    assert cable.commands() == [D6]


def test_apply_writes_reads_back_and_tells_it(setup):
    adjuster, section, cable = setup
    section.zones["left"][0].setValue(20)
    section.zones["right"][1].setValue(3)
    section.turbo["A"].setChecked(True)
    section.turbo["RT"].setChecked(True)
    assert section.apply_button.isEnabled() and not section.save_button.isEnabled()       # Apply comes first
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    assert adjuster.message == (adjust.APPLY, "success", adjust.APPLIED)
    assert cable.commands() == [D6, D7, D6]
    assert adjuster.current.left == Deadzone(20, 6) and adjuster.current.right == Deadzone(10, 3)
    assert adjuster.current.turbo == {"A", "RT"} and adjuster.current.data == cable.controller.profile
    assert adjuster.read_copy == Profile(SAMPLE)
    assert section.edit_status.text() == "Aplicado. Para guardar de vez, salve no controle."
    assert not section.apply_button.isEnabled() and section.undo_button.isEnabled() and section.save_button.isEnabled()
    assert cable.controller.persisted == 0


def test_the_triggers_change_only_their_four_bytes(setup):
    adjuster, section, cable = setup
    section.zones["rt"][0].setValue(20)
    section.zones["lt"][1].setValue(12)
    assert section.apply_button.isEnabled()
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    assert adjuster.message == (adjust.APPLY, "success", adjust.APPLIED) and cable.commands() == [D6, D7, D6]
    assert adjuster.current.lt == Deadzone(5, 12) and adjuster.current.rt == Deadzone(20, 5)
    assert set(changed(SAMPLE, cable.controller.profile)) == {0, 1, 0x0B, 0x0C}
    assert adjuster.current.data == cable.controller.profile and section.save_button.isEnabled()


def test_with_the_real_profile_only_the_trigger_and_the_crc_change():
    path = real_profile()
    if not path.is_file():
        pytest.skip(f"No profile read from the controller at {path}")
    data = path.read_bytes()
    adjuster, section, cable = ready(Cable(FakeController(data)))
    assert [b.value() for b in section.zones["lt"]] == [min(data[0x0A], 99), min(data[0x0B], 99 - min(data[0x0A], 99))]
    section.zones["rt"][0].setValue(20 if data[0x0C] != 20 else 21)
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    assert adjuster.message == (adjust.APPLY, "success", adjust.APPLIED)
    assert set(changed(data, cable.controller.profile)) == {0, 1, 0x0C}
    section.undo_button.click()
    wait(lambda: adjuster.message and adjuster.message[0] == adjust.UNDO)
    assert adjuster.message == (adjust.UNDO, "success", adjust.UNDONE) and cable.controller.profile == data
    adjuster.close()


def test_undo_writes_the_copy_read_and_checks_it(setup):
    adjuster, section, cable = setup
    section.zones["left"][1].setValue(15)
    section.zones["lt"][0].setValue(30)
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    section.undo_button.click()
    wait(lambda: adjuster.message and adjuster.message[0] == adjust.UNDO)
    assert adjuster.message == (adjust.UNDO, "success", adjust.UNDONE)
    assert cable.controller.profile == SAMPLE and adjuster.current == adjuster.read_copy
    assert cable.commands() == [D6, D7, D6, D7, D6]
    assert section.zones["left"][1].value() == 6 and section.zones["lt"][0].value() == 5
    assert not section.undo_button.isEnabled()


def test_undo_of_changes_not_applied_only_resets_the_controls(setup):
    adjuster, section, cable = setup
    section.turbo["B"].setChecked(True)
    section.zones["rt"][1].setValue(40)
    assert section.undo_button.isEnabled()
    section.undo_button.click()
    assert not section.turbo["B"].isChecked() and section.zones["rt"][1].value() == 5
    assert cable.commands() == [D6] and not section.apply_button.isEnabled()


def test_save_asks_the_controller_and_only_after_a_change(setup):
    adjuster, section, cable = setup
    section.turbo["LB"].setChecked(True)
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    section.save_button.click()
    wait(lambda: adjuster.message[0] == adjust.SAVE)
    assert adjuster.message == (adjust.SAVE, "success", adjust.SAVED) and cable.controller.persisted == 1
    assert adjuster.saved == adjuster.current and not section.save_button.isEnabled()
    assert section.save_status.text() == "Salvo no controle." and section.edit_status.text() == ""
    assert cable.commands() == [D6, D7, D6, PERSIST]


def test_a_reading_back_that_does_not_match_is_an_error_and_shows_the_real_values():
    adjuster, section, cable = ready(Cable(Ignores()))
    section.zones["left"][0].setValue(30)
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    assert adjuster.message == (adjust.APPLY, "error", adjust.MISMATCH)
    assert section.zones["left"][0].value() == 10 and adjuster.current == Profile(SAMPLE)
    assert section.edit_status.text().startswith("O controle não ficou com o que foi enviado.")
    adjuster.close()


def test_a_write_without_answer_says_so():
    adjuster, section, cable = ready()
    cable.controller.silent = True
    section.turbo["X"].setChecked(True)
    section.apply_button.click()
    wait(lambda: adjuster.message is not None, 8000)
    assert adjuster.message == (adjust.APPLY, "error", adjust.NO_ANSWER) and adjuster.current == Profile(SAMPLE)
    assert section.edit_status.text() == "O controle não respondeu. Confira o cabo e tente de novo."
    adjuster.close()


def test_a_reading_that_fails_offers_to_try_again_and_never_repeats_alone():
    cable = Cable(gone=True)
    adjuster = Adjuster(cable)
    section = AdjustSection(adjuster)
    adjuster.set_cable(True)
    wait(lambda: adjuster.message is not None)
    assert adjuster.message == (adjust.READ, "error", adjust.READ_FAILED)
    assert section.read_status.text() == "Não foi possível ler os ajustes do controle."
    assert not section.retry.isHidden() and section.editor.isHidden()
    spin(300)
    assert cable.opened == 1
    cable.gone = False
    section.retry.click()
    wait(lambda: adjuster.current is not None)
    assert cable.opened == 2 and section.retry.isHidden() and not section.editor.isHidden()
    adjuster.close()


def test_a_job_that_ends_after_the_cable_left_is_ignored():
    controller = Stuck()
    adjuster, section, cable = ready(Cable(controller))
    section.zones["right"][0].setValue(25)
    section.apply_button.click()
    assert adjuster.busy == adjust.APPLY and section.edit_status.text() == "Enviando ao controle…"
    assert not section.apply_button.isEnabled() and not section.zones["right"][0].isEnabled()
    adjuster.set_cable(False)
    assert not section.absent.isHidden() and section.editor.isHidden()
    controller.release.set()
    wait(lambda: controller.done.is_set())
    wait(lambda: cable.commands() == [D6, D7, D6])
    spin(200)
    assert adjuster.current is None and adjuster.message is None and adjuster.busy is None
    adjuster.close()


@pytest.mark.parametrize("analog, outer_read", [("left", 6), ("rt", 5)])
def test_the_dead_zones_never_add_up_to_100(setup, analog, outer_read):
    adjuster, section, cable = setup
    inner, outer = section.zones[analog]
    assert (inner.minimum(), outer.minimum()) == (0, 0)
    inner.setValue(99)
    assert inner.value() == 99 - outer_read and outer.maximum() == outer_read
    outer.setValue(outer_read)
    inner.setValue(95)
    assert inner.value() + outer.value() <= 99
    inner.setValue(0)
    outer.setValue(120)
    assert outer.value() == 99 and inner.maximum() == 0
    section.wanted()                        # Profile.with_changes would refuse 100


def test_values_outside_the_apps_limits_are_shown_inside_them_and_kept_until_changed():
    odd = Profile(SAMPLE).data
    odd = bytearray(odd)
    odd[0x10:0x14] = bytes([60, 50, 120, 0])            # left adds up to 110, right inner above 100
    odd[:2] = a5.profile_crc(odd[2:]).to_bytes(2, "big")
    adjuster, section, cable = ready(Cable(FakeController(bytes(odd))))
    assert [b.value() for b in section.zones["left"]] == [60, 39] and [b.value() for b in section.zones["right"]] == [99, 0]
    section.turbo["Y"].setChecked(True)
    assert section.wanted().data[0x10:0x14] == bytes([60, 50, 120, 0]) and section.wanted().turbo == {"Y"}
    section.zones["right"][0].setValue(30)
    assert section.wanted().right == Deadzone(30, 0) and section.wanted().data[0x10:0x12] == bytes([60, 50])


def test_trigger_values_outside_the_apps_limits_are_kept_until_that_trigger_changes():
    odd = bytearray(SAMPLE)
    odd[0x0A:0x0E] = bytes([200, 30, 80, 70])           # LT inner above 100, RT adds up to 150
    odd[:2] = a5.profile_crc(odd[2:]).to_bytes(2, "big")
    adjuster, section, cable = ready(Cable(FakeController(bytes(odd))))
    assert [b.value() for b in section.zones["lt"]] == [99, 0] and [b.value() for b in section.zones["rt"]] == [80, 19]
    section.zones["left"][0].setValue(12)
    assert section.wanted().data[0x0A:0x0E] == bytes([200, 30, 80, 70]) and section.wanted().left == Deadzone(12, 6)
    section.zones["rt"][0].setValue(50)
    wanted = section.wanted()
    assert wanted.rt == Deadzone(50, 19) and wanted.data[0x0A:0x0C] == bytes([200, 30])
    section.apply_button.click()
    wait(lambda: adjuster.message is not None)
    assert adjuster.message == (adjust.APPLY, "success", adjust.APPLIED)
    assert set(changed(odd, cable.controller.profile)) == {0, 1, 0x0C, 0x0D, 0x10}


def test_the_window_reads_by_cable_and_keeps_it_through_a_change_of_language(tmp_path):
    cable, now = Cable(), [dongle.Status(False)]
    w = Window(tmp_path, reader=lambda: now[0], xinput_api=FakeXinput(), startup=NoRegistry(), adjuster=Adjuster(cable))
    wait(lambda: w.status == now[0])
    assert w.tester.adjust.editor.isHidden() and cable.opened == 0
    now[0] = dongle.Status(False, cable=True)
    w.set_status(now[0])
    wait(lambda: w.adjuster.current is not None)
    assert not w.tester.adjust.editor.isHidden()
    w.preferences.language.chosen.emit("de")
    wait(lambda: w.nav.item(0).text() == "Akku")
    assert w.tester.adjust.adjuster is w.adjuster
    assert not w.tester.adjust.editor.isHidden() and cable.commands() == [D6]
    now[0] = dongle.Status(False)
    w.set_status(now[0])
    assert w.tester.adjust.editor.isHidden() and w.adjuster.current is None
    w.shutdown()


def test_a_window_never_looks_for_the_real_controller_in_the_tests(tmp_path):
    w = Window(tmp_path, reader=lambda: CABLE_ONLY, xinput_api=FakeXinput(), startup=NoRegistry())
    wait(lambda: w.adjuster.message is not None)
    assert w.adjuster.message == (adjust.READ, "error", adjust.READ_FAILED)
    w.shutdown()


CABLE_ONLY = dongle.Status(False, cable=True)
WAITING = dongle.Status(True, vid=0x3537, pid=0x2106)


def test_by_cable_the_battery_page_and_the_icon_say_why_there_is_no_level():
    assert state_text(CABLE_ONLY) == "Controle pelo cabo" and hint_text(CABLE_ONLY) == ""      # until its battery comes
    wired = dongle.Status(False, battery=a5.Battery(60, True), cable=True, wired=True)
    assert (state_text(wired), hint_text(wired), tooltip(wired)) == ("Carregando", "", "Nova Lite: 60% (carregando)")
    assert state_text(dongle.Status(True, vid=0x3537, pid=0x2106, cable=True)) == "Controle pelo cabo"
    assert tooltip(CABLE_ONLY) == "Nova Lite: pelo cabo, sem a bateria"
    assert state_text(dongle.Status(False)) == "Dongle não conectado"
    assert tooltip(dongle.Status(False)) == "Nova Lite: dongle não conectado"
    with_battery = dongle.Status(True, battery=a5.Battery(59, False), patch=dongle.PATCHED, cable=False)
    assert state_text(with_battery) == "Em uso"


@pytest.mark.parametrize("status, text", [
    (WAITING, "Dongle: controle desligado"),
    (dongle.Status(True, a5.Identity(16, "x"), 6, None, dongle.PATCHED, 0x3537, 0x1040), "Dongle: controle desligado"),
    (dongle.Status(True, a5.Identity(16, "x"), 6, None, dongle.ORIGINAL, 0x45E, 0x28E), "Dongle conectado"),
    (dongle.Status(True, a5.Identity(16, "x"), 6, a5.Battery(59, False), dongle.PATCHED, 0x45E, 0x28E), "Dongle conectado"),
    (dongle.Status(True, vid=0x3537, pid=0x2106, cable=True), "Controle pelo cabo"),
    (dongle.Status(False), "Dongle não conectado"),
])
def test_the_sidebar_tells_a_dongle_without_its_controller(tmp_path, status, text):
    w = Window(tmp_path, reader=lambda: dongle.Status(False), xinput_api=FakeXinput(), startup=NoRegistry(),
               adjuster=Adjuster(Cable(gone=True)))
    w.set_status(status)
    assert w.sidebar.connection.label == text
    w.shutdown()


def test_the_hid_errors_speak_of_both_devices():
    import inspect
    from novalite.device import hid
    source = inspect.getsource(hid.HidDevice)
    assert "o dongle ou o controle" in source and '"Não foi possível abrir o dongle"' not in source
