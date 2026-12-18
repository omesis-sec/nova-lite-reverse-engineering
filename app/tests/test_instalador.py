import json
import threading
import time
from datetime import datetime

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWizard

from novalite.device import a5, dongle
from novalite.device.uboot import UpdateDevice
from novalite.firmware import catalog
from novalite.ui_instalador import app as ui
from novalite.ui_instalador.worker import Cancelled


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


ID = a5.Identity(16, "x")


class FakeJob:
    def __init__(self, script):
        self.script, self.finished, self.args = list(script), False, None

    def __call__(self, *args):
        self.args = args
        self.finished = False
        return self

    def start(self):
        if self.script and isinstance(self.script[0], Exception):
            raise self.script.pop(0)

    def poll(self):
        event = self.script.pop(0)
        self.finished = event.get("state") in ("done", "failed", "refused")
        return [event]


def wait(qapp, until, seconds=20):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)
    assert until()


@pytest.fixture
def wizard(qapp, tmp_path, monkeypatch, original):
    monkeypatch.setattr(ui, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(ui.jl_dll, "locate", lambda folder: folder + "/x.dll" if folder else None)
    monkeypatch.setattr(ui.download, "firmware", lambda progress, target: progress(100) or original)

    def make(script, devices=(UpdateDevice("E", "BD19"),), patch=True, read=lambda: dongle.Status(False)):
        w = ui.Installer(None, patch, QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat), lambda: list(devices), read,
                         FakeJob(script))
        w.show()
        return w
    made = []
    yield lambda *a, **k: made.append(make(*a, **k)) or made[-1]
    for w in made:
        w.page(ui.PAGE_WRITE).job = None
        w.done(0)


def to_prepare(w, qapp):
    w.next()
    assert w.currentId() == ui.PAGE_PREPARE
    wait(qapp, w.currentPage().isComplete)


def to_connect(w, qapp, checked=True):
    to_prepare(w, qapp)
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT
    if checked:         # the controller has said V70 by cable
        wait(qapp, lambda: not w.page(ui.PAGE_CONNECT).checking)


def to_write(w, qapp):
    to_connect(w, qapp)
    w.page(ui.PAGE_CONNECT).understood.setChecked(True)
    w.next()
    assert w.currentId() == ui.PAGE_WRITE
    qapp.processEvents()


def test_the_official_firmware_is_the_default(qapp, wizard):
    w = wizard([], patch=False)
    start = w.page(ui.PAGE_START)
    assert not start.battery.isChecked() and not start.notice.isVisible()
    assert start.summary.text() == "Firmware oficial V16" and not start.already.isVisible()
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.DONGLE_V16_SHA256


def test_the_patch_is_in_sight_on_the_first_page(qapp, wizard):
    w = wizard([], patch=False)
    start = w.page(ui.PAGE_START)
    assert start.dongle_patches.isVisible() and not start.controller_patches.isVisible()
    start.battery.click()
    assert w.patch and w.image() is catalog.BATTERY_V2 and start.summary.text() == "Patch de bateria (v2)"
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.BATTERY_V2.result_sha256
    w.back()
    assert start.battery.isChecked()
    start.battery.click()
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.DONGLE_V16_SHA256


def test_warns_when_the_patch_would_be_removed(qapp, wizard):
    w = wizard([], patch=False, read=lambda: dongle.Status(True, ID, 6, None, dongle.PATCHED))
    page = w.page(ui.PAGE_START)
    wait(qapp, page.notice.isVisible)
    assert "removido" in page.notice.title.text() and "V16" in page.device.text()
    w.set_patch(True)
    assert not page.notice.isVisible() and page.battery.isChecked()


def test_warns_about_the_patch_when_the_dongle_is_silent(qapp, wizard):
    w = wizard([], patch=False, read=lambda: dongle.Status(True))
    wait(qapp, w.page(ui.PAGE_START).notice.isVisible)
    assert "Se o dongle tiver" in w.page(ui.PAGE_START).notice.title.text()


def test_closing_does_not_wait_for_a_silent_dongle(qapp, wizard):
    gate = threading.Event()
    w = wizard([], read=lambda: gate.wait(10) and dongle.Status(True))
    wait(qapp, lambda: w.page(ui.PAGE_START).thread_)
    start = time.monotonic()
    w.done(0)
    took = time.monotonic() - start
    gate.set()
    for thread in ui.StatusThread.leaving:
        thread.wait()
    assert took < 1


def test_own_file(qapp, wizard, tmp_path, original, monkeypatch):
    monkeypatch.setattr(ui.download, "firmware", None)      # must not be used
    w = wizard([])
    page = w.page(ui.PAGE_START)
    page.local.setChecked(True)
    w.next()
    assert w.currentId() == ui.PAGE_START       # no file yet
    (tmp_path / "bad.ufw").write_bytes(b"not firmware")
    page.picker.set(str(tmp_path / "bad.ufw"))
    w.next()
    assert w.currentId() == ui.PAGE_START and page.result.mark.tone == "error"
    (tmp_path / "good.ufw").write_bytes(original)
    page.picker.set(str(tmp_path / "good.ufw"))
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.BATTERY_V2.result_sha256


@pytest.mark.parametrize("part", ["firmware", "tool"])
def test_failed_downloads_can_be_retried(qapp, wizard, monkeypatch, original, part):
    fail = [True]

    def get(result):
        def run(*_, **__):
            if fail[0]:
                raise ui.download.DownloadError("sem internet")
            return result
        return run
    w = wizard([])
    page = w.page(ui.PAGE_PREPARE)
    if part == "firmware":
        monkeypatch.setattr(ui.download, "firmware", get(original))
    else:
        monkeypatch.setattr(ui.jl_dll, "locate", lambda folder: None)
        monkeypatch.setattr(ui.download, "tool", get("x.dll"))
    w.next()
    wait(qapp, page.retry.isVisible)
    assert not page.isComplete() and page.choose.isVisible() == (part == "tool") and page.save.isVisible() == (part == "tool")
    assert "sem internet" in getattr(page, part).text()
    fail[0] = False
    page.retry.click()
    wait(qapp, page.isComplete)


def test_going_back_forgets_a_running_preparation(qapp, wizard, monkeypatch, original):
    gate = threading.Event()
    monkeypatch.setattr(ui.download, "firmware", lambda progress, target: gate.wait(10) and original)
    w = wizard([])
    w.next()
    w.back()
    gate.set()
    time.sleep(1.5)
    qapp.processEvents()
    assert w.page(ui.PAGE_PREPARE).built is None


@pytest.mark.parametrize("devices", [[], [UpdateDevice("F", "BR23")], [UpdateDevice("E", "BD19")] * 2])
def test_will_not_write_without_exactly_one_dongle(qapp, wizard, devices):
    w = wizard([], devices)
    to_connect(w, qapp)
    w.page(ui.PAGE_CONNECT).understood.setChecked(True)
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT


def test_needs_the_confirmation(qapp, wizard):
    w = wizard([])
    to_connect(w, qapp)
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT


def copies(tmp_path):
    return list((tmp_path / "data" / "gravacoes").glob("*.ufw"))


def test_copies_of_the_firmware_are_removed(qapp, wizard, tmp_path):
    folder = tmp_path / "data" / "gravacoes"
    folder.mkdir(parents=True)
    (folder / "old.ufw").write_bytes(b"left by an older version")
    (folder / "old.jsonl").write_text("the log stays")
    w = wizard([Cancelled("no"), {"state": "writing"}, {"state": "done"}])
    assert not copies(tmp_path) and (folder / "old.jsonl").exists()
    to_write(w, qapp)
    assert not copies(tmp_path)             # permission denied
    page = w.page(ui.PAGE_WRITE)
    page._start()
    page._poll()
    assert len(copies(tmp_path)) == 1       # still being written
    page._poll()
    assert page.done and not copies(tmp_path)


def test_success(qapp, wizard, monkeypatch):
    warned = []
    monkeypatch.setattr(ui.dialogs, "warn", lambda *a: warned.append(a))
    w = wizard([{"state": "writing"}, {"progress": 50}, {"state": "done"}])
    to_write(w, qapp)
    page = w.page(ui.PAGE_WRITE)
    page._poll()
    page._poll()
    assert page.bar.value() == 50 and page.busy
    w.close()
    w.reject()
    assert len(warned) == 2 and w.isVisible()       # cannot be closed while writing
    assert not w.button(QWizard.WizardButton.NextButton).isEnabled()
    page._poll()
    assert page.done and not page.timer.isActive()
    w.next()
    assert w.currentId() == ui.PAGE_VERIFY


@pytest.mark.parametrize("script", [[Cancelled("negada")], [OSError("x")], [{"state": "refused", "message": "não"}],
                                    [{"state": "failed", "message": "erro 5"}]])
def test_problems_can_be_retried(qapp, wizard, script):
    w = wizard(script + [{"state": "done"}])
    to_write(w, qapp)
    page = w.page(ui.PAGE_WRITE)
    if page.job:
        page._poll()
    assert not page.done and not page.busy and page.retry.isVisible()
    page.retry.click()
    page._poll()
    assert page.done


def test_failed_write_says_how_to_retry_without_promising_recovery(qapp, wizard):
    w = wizard([{"state": "writing"}, {"state": "failed", "message": "erro 5"}])
    to_write(w, qapp)
    page = w.page(ui.PAGE_WRITE)
    page._poll()
    assert page.notice.title.text() == "Não desconecte o dongle"
    page._poll()
    assert page.notice.title.text() == "A gravação não terminou"
    text = page.notice.label.text()
    assert not page.notice.isHidden() and "segurando o botão" in text and "não pode ser refeita por aqui" in text
    assert "sozinho" not in text



@pytest.mark.parametrize("image,status,expected", [
    (catalog.BATTERY_V2, dongle.Status(False), "Aguardando"),
    (catalog.BATTERY_V2, dongle.Status(True, ID, 6, a5.Battery(59, False), dongle.PATCHED), "59%"),
    (catalog.BATTERY_V2, dongle.Status(True, ID, 6, None, dongle.PATCHED), "Ligue o controle"),
    (catalog.BATTERY_V2, dongle.Status(True, ID, 6, None, dongle.ORIGINAL), "não é o que foi gravado"),
    (catalog.ORIGINAL_V16, dongle.Status(True, ID, 6, None, dongle.ORIGINAL), "original em uso"),
    (catalog.ORIGINAL_V16, dongle.Status(True, ID, 6, None, dongle.PATCHED), "não é o que foi gravado"),
])
def test_verification_texts(wizard, image, status, expected):
    w = wizard([], patch=image is catalog.BATTERY_V2)
    w.page(ui.PAGE_VERIFY)._show(status)
    assert expected in w.page(ui.PAGE_VERIFY).text.text()


# The controller

V70 = a5.Identity(70, "ZJ-T4N_LI")


@pytest.fixture
def controller(wizard, monkeypatch, controller_original, original):
    """A wizard with the controller chosen on the first page. Each device downloads its own firmware."""
    monkeypatch.setattr(ui.download, "firmware",
                        lambda progress, target: progress(100) or (controller_original if target == ui.CONTROLLER else original))

    def make(script=(), devices=(UpdateDevice("F", "BR23"),), read_controller=lambda: ui.ControllerStatus(True, V70), **k):
        devices = list(devices)
        w = wizard(list(script), devices, patch=False, **k)
        w.devices = devices         # the list the wizard looks at: a test may change it
        for page in (ui.PAGE_START, ui.PAGE_VERIFY):
            w.page(page).readers[ui.CONTROLLER] = (read_controller, ui.ControllerStatus(False))
        w.page(ui.PAGE_CONNECT).read_controller = read_controller
        w.page(ui.PAGE_START).device_choice.group.button(1).click()
        assert w.target == ui.CONTROLLER
        return w
    return make


def test_the_dongle_is_the_default_device(qapp, wizard):
    w = wizard([], patch=False)
    assert w.target == ui.DONGLE and w.page(ui.PAGE_START).device_choice.value() == ui.DONGLE
    assert "V16" in w.page(ui.PAGE_START).online.text()


def test_the_official_controller_firmware_is_the_default(qapp, controller):
    w = controller()
    start = w.page(ui.PAGE_START)
    assert "V70" in start.online.text() and "controle" in start.local.accessibleDescription()
    assert start.controller_patches.isVisible() and not start.dongle_patches.isVisible()
    assert not start.turbo.isChecked() and start.led.value() is None and not start.notice.isVisible()
    assert w.image() is catalog.ORIGINAL_V70 and start.summary.text() == "Firmware oficial V70"
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.CONTROLLER_V70_SHA256
    assert "controle" in w.page(ui.PAGE_PREPARE).intro.text()


def test_the_turbo_lock_is_chosen_on_the_first_page(qapp, controller):
    w = controller()
    start = w.page(ui.PAGE_START)
    start.turbo.click()
    assert w.turbo_lock and w.image() is catalog.TURBO_LOCK and start.summary.text() == "Patch do turbo"
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.TURBO_LOCK.result_sha256
    w.back()
    start.turbo.click()
    assert w.image() is catalog.ORIGINAL_V70


@pytest.mark.parametrize("lock", [False, True])
@pytest.mark.parametrize("mode", ["steps", "color"])
def test_the_led_is_chosen_on_the_first_page(qapp, controller, lock, mode):
    w = controller()
    start = w.page(ui.PAGE_START)
    assert start.led.value() is None and w.led is None and "firmware oficial" in start.led_about.text()
    if lock:
        start.turbo.click()
    start.led.group.button(start.led.values.index(mode)).click()
    image = catalog.controller_image(lock, mode)
    assert w.image() is image and start.summary.text() == image.title
    assert start.led_about.text() == next(m for m in catalog.led_modes() if m.id == mode).description
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == image.result_sha256
    w.back()
    start.led.group.button(0).click()
    assert w.image() is catalog.controller_image(lock, None)


def test_without_led_images_there_is_no_led_option(qapp, controller, monkeypatch):
    monkeypatch.setattr(ui.catalog, "led_modes", lambda: ())
    w = controller()
    start = w.page(ui.PAGE_START)
    assert start.led.values == [None] and not start.led_box.isVisible() and w.image() is catalog.ORIGINAL_V70
    with pytest.raises(ValueError):
        w.set_led("color")


def test_each_device_keeps_its_own_patches(qapp, controller):
    w = controller()
    start = w.page(ui.PAGE_START)
    start.turbo.click()
    start.device_choice.group.button(0).click()
    assert w.image() is catalog.ORIGINAL_V16 and start.dongle_patches.isVisible() and not start.controller_patches.isVisible()
    start.battery.click()
    start.device_choice.group.button(1).click()
    assert w.image() is catalog.TURBO_LOCK and start.turbo.isChecked()
    w.page(ui.PAGE_START).device_choice.group.button(0).click()
    assert w.image() is catalog.BATTERY_V2


# What this program wrote before

WHEN = 1797286914.0         # 2026-12-14


def written(tmp_path, image, t=WHEN, end="done"):
    """A record like the ones the elevated worker leaves, in the folder the wizard of these tests reads."""
    folder = tmp_path / "data" / "gravacoes"
    folder.mkdir(parents=True, exist_ok=True)
    events = [{"t": t, "state": "checking", "target": image.target, "image": image.id, "sha256": image.result_sha256},
              {"t": t + 1, "state": "writing"}, {"t": t + 2, "progress": 100}, {"t": t + 3, "state": end}]
    (folder / f"{int(t)}-{image.id}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def day(t=WHEN):
    return datetime.fromtimestamp(t + 3).strftime("%d/%m")


def test_the_controller_says_when_this_app_wrote_the_same_choice(qapp, controller, tmp_path):
    written(tmp_path, catalog.TURBO_LOCK)
    w = controller()
    start = w.page(ui.PAGE_START)
    assert w.image() is catalog.ORIGINAL_V70 and not start.already.text()
    start.turbo.click()
    text = start.already.text()
    assert start.already.isVisible() and start.already.mark.tone == "info"
    assert f"gravada por este app no controle em {day()}" in text and "gravar de novo" in text
    assert not any(word in text for word in ("conferid", "instalad", "confirmad"))
    start.led.group.button(start.led.values.index("color")).click()
    assert not start.already.text()
    start.led.group.button(0).click()
    assert start.already.text() == text
    to_prepare(w, qapp)                 # it only informs: the writing goes on
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.TURBO_LOCK.result_sha256


def test_only_the_last_writing_that_ended_well_counts(qapp, controller, tmp_path):
    written(tmp_path, catalog.TURBO_LOCK, WHEN)
    written(tmp_path, catalog.ORIGINAL_V70, WHEN + 100)
    written(tmp_path, catalog.TURBO_LOCK, WHEN + 200, end="failed")
    written(tmp_path, catalog.BATTERY_V2, WHEN + 300)          # the other device
    w = controller()
    start = w.page(ui.PAGE_START)
    assert "no controle" in start.already.text()
    start.turbo.click()
    assert not start.already.text()


def test_the_dongle_reading_wins_over_the_record(qapp, wizard, tmp_path):
    written(tmp_path, catalog.BATTERY_V2)
    w = wizard([], patch=True)
    start = w.page(ui.PAGE_START)
    assert f"gravada por este app no dongle em {day()}" in start.already.text()
    start._show(dongle.Status(True, ID, 6, None, dongle.ORIGINAL))
    assert not start.already.text()
    w.set_patch(False)
    assert "O dongle já está com o firmware oficial V16" in start.already.text()
    start._show(dongle.Status(True, a5.Identity(15, "x"), 6, None, dongle.ORIGINAL))
    assert not start.already.text()
    start._show(dongle.Status(True, ID, 6, None, dongle.PATCHED))
    w.set_patch(True)
    assert "O dongle já está com o patch de bateria" in start.already.text()
    start._show(dongle.Status(True))            # silent: the record again
    assert "no dongle em" in start.already.text()
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.BATTERY_V2.result_sha256


def test_a_broken_record_is_no_trouble(qapp, wizard, tmp_path):
    folder = tmp_path / "data" / "gravacoes"
    folder.mkdir(parents=True)
    (folder / "a.jsonl").write_bytes(b"\xff\xfe not json")
    (folder / "b.jsonl").write_text('{"t": 1797286914.6, "state": "checking", "target": "BD19", "ima', encoding="utf-8")
    w = wizard([], patch=False)
    assert not w.page(ui.PAGE_START).already.text()


def test_own_controller_file(qapp, controller, tmp_path, original, controller_original, monkeypatch):
    w = controller()
    monkeypatch.setattr(ui.download, "firmware", None)      # must not be used
    page = w.page(ui.PAGE_START)
    page.local.setChecked(True)
    (tmp_path / "dongle.ufw").write_bytes(original)
    page.picker.set(str(tmp_path / "dongle.ufw"))
    assert page.result.mark.tone == "error" and "do dongle" in page.result.text() and not page.isComplete()
    (tmp_path / "ctrl.ufw").write_bytes(controller_original)
    page.picker.set(str(tmp_path / "ctrl.ufw"))
    assert "V70" in page.result.text() and page.isComplete()
    page.device_choice.group.button(0).click()          # the other device forgets the file
    assert page.file is None and not page.isComplete()
    page.device_choice.group.button(1).click()
    page.picker.set(str(tmp_path / "ctrl.ufw"))
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.CONTROLLER_V70_SHA256


def test_the_controller_page_says_the_risk_and_the_buttons(qapp, controller, wizard):
    w = controller()
    to_connect(w, qapp)
    page = w.page(ui.PAGE_CONNECT)
    assert page.title_.text() == "Controle em modo de atualização"
    assert page.steps[ui.CONTROLLER].isVisible() and not page.steps[ui.DONGLE].isVisible()
    assert page.risk.isVisible() and "sem abri-lo" in page.risk.label.text()
    assert "Controle em modo de atualização (unidade F:)" in page.status.text() and not page.isComplete()
    page.understood.setChecked(True)
    assert page.isComplete()
    d = wizard([], patch=False)
    to_connect(d, qapp)
    assert not d.page(ui.PAGE_CONNECT).risk.isVisible() and d.page(ui.PAGE_CONNECT).steps[ui.DONGLE].isVisible()


@pytest.mark.parametrize("choose, devices, text", [
    (1, [UpdateDevice("E", "BD19")], "é o dongle, não o controle"),
    (0, [UpdateDevice("F", "BR23")], "é o controle, não o dongle"),
])
def test_the_wrong_device_in_update_mode_is_explained_and_nothing_is_written(qapp, controller, wizard, choose, devices,
                                                                              text):
    w = controller(devices=devices) if choose else wizard([], devices, patch=False)
    to_connect(w, qapp)
    page = w.page(ui.PAGE_CONNECT)
    page.understood.setChecked(True)
    assert text in page.status.text() and page.status.mark.tone == "error"
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT and w.page(ui.PAGE_WRITE).job is None


def test_the_controller_is_written_as_the_controller(qapp, controller):
    w = controller([{"state": "writing"}, {"state": "failed", "message": "erro 5"}])
    to_write(w, qapp)
    page = w.page(ui.PAGE_WRITE)
    assert page.job.args[3] == catalog.CONTROLLER and page.title_.text() == "Gravar no controle"
    page._poll()
    assert page.notice.title.text() == "Não desconecte nem mexa no controle"
    page._poll()
    text = page.notice.label.text()
    assert "M + B + X" in text and "não pode ser refeita por aqui" in text and "segurando o botão" not in text


def test_the_dongle_is_written_as_the_dongle(qapp, wizard):
    w = wizard([{"state": "writing"}])
    to_write(w, qapp)
    assert w.page(ui.PAGE_WRITE).job.args[3] == catalog.DONGLE


def test_the_led_is_told_but_never_confirmed(controller):
    w = controller()
    w.set_led("color")
    page = w.page(ui.PAGE_VERIFY)
    page._show(ui.ControllerStatus(True, V70))
    assert "Cor pela bateria" in page.text.text() and "não tem como informar" in page.text.text()


@pytest.mark.parametrize("lock, status, expected, tone", [
    (False, ui.ControllerStatus(False), "Aguardando o controle", "busy"),
    (False, ui.ControllerStatus(True), "versão não foi confirmada", "warning"),
    (False, ui.ControllerStatus(True, V70), "V70 informada pelo firmware", "success"),
    (False, ui.ControllerStatus(True, a5.Identity(16, "ZJ-T4N_DO")), "não a V70 gravada", "error"),
    (True, ui.ControllerStatus(True, V70), "V70 informada pelo firmware", "success"),
])
def test_controller_verification_texts(controller, lock, status, expected, tone):
    w = controller()
    w.set_turbo_lock(lock)
    page = w.page(ui.PAGE_VERIFY)
    page._show(status)
    assert expected in page.text.text() and page.text.lines[0][0] == tone
    assert ("sem turbo" in page.text.text()) == (lock and status.connected)
    assert "conferido" not in page.text.text() and "confirmado" not in page.text.text()


def test_the_first_page_shows_the_controller_by_cable(qapp, controller):
    w = controller(read_controller=lambda: ui.ControllerStatus(True, V70))
    wait(qapp, lambda: "V70" in w.page(ui.PAGE_START).device.text())
    assert w.page(ui.PAGE_START).device.text() == "Controle conectado pelo cabo: V70"


class FakeCable:
    def __init__(self, reply):
        self.reply, self.written, self.path = reply, [], "cabo"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def write_report(self, report, timeout):
        self.written.append(bytes(report[1:]))

    def read_report(self, timeout):
        if self.written and self.reply:
            return b"\0" + self.reply.pop(0).ljust(64, b"\0")
        return None


def frame(cmd, data):
    body = bytes([0xA5, len(data) + 4, cmd]) + data
    return body + bytes([sum(body) & 0xFF])


def test_controller_status_asks_only_the_identity(monkeypatch):
    monkeypatch.setattr(ui.profile, "TIMEOUT", 0.05)
    cable = FakeCable([frame(0xE2, bytes.fromhex("700000") + b"ZJ-T4N_LI")])
    assert ui.controller_status(lambda: cable, lambda path: cable) == ui.ControllerStatus(True, V70)
    assert cable.written == [bytes.fromhex("a504e28b")]
    silent = FakeCable([])
    assert ui.controller_status(lambda: silent, lambda path: silent, ) == ui.ControllerStatus(True)
    assert ui.controller_status(lambda: None) == ui.ControllerStatus(False)


# The check before flashing: the controller, switched on by cable, must say V70 before the update mode is asked for

def test_the_update_mode_is_asked_for_only_after_the_v70(qapp, controller):
    gate = threading.Event()
    w = controller(devices=[], read_controller=lambda: gate.wait(10) and ui.ControllerStatus(True, V70))
    to_connect(w, qapp, checked=False)
    page = w.page(ui.PAGE_CONNECT)
    assert page.checking and page.first.isVisible() and not page.steps[ui.CONTROLLER].isVisible()
    assert not page.no_format.isVisible() and page.risk.isVisible()
    w.devices.append(UpdateDevice("F", "BR23"))
    page.understood.setChecked(True)
    assert not page.isComplete()
    gate.set()
    wait(qapp, lambda: not page.checking)
    assert page.steps[ui.CONTROLLER].isVisible() and not page.first.isVisible() and page.no_format.isVisible()
    assert page.version.text() == "V70 informada pelo firmware." and page.isComplete()


@pytest.mark.parametrize("status, text", [
    (ui.ControllerStatus(True, a5.Identity(16, "ZJ-T4N_DO")), "não a V70"),
    (ui.ControllerStatus(True), "não respondeu pelo cabo"),
])
def test_another_version_or_silence_is_refused(qapp, controller, status, text):
    w = controller(devices=[], read_controller=lambda: status)
    to_connect(w, qapp, checked=False)
    page = w.page(ui.PAGE_CONNECT)
    wait(qapp, lambda: text in page.version.text())
    assert page.version.mark.tone == "error" and page.checking and not page.steps[ui.CONTROLLER].isVisible()
    w.devices.append(UpdateDevice("F", "BR23"))
    page.understood.setChecked(True)
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT and w.page(ui.PAGE_WRITE).job is None


def test_a_controller_already_in_update_mode_without_the_check_is_refused(qapp, controller):
    w = controller(read_controller=lambda: ui.ControllerStatus(False))
    to_connect(w, qapp, checked=False)
    page = w.page(ui.PAGE_CONNECT)
    assert "já está no modo de atualização" in page.version.text() and page.checking
    assert "segure o HOME por uns 10 segundos" in page.version.text()
    page.understood.setChecked(True)
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT


def test_the_v70_read_on_the_first_page_counts_and_another_version_undoes_it(qapp, controller):
    w = controller(read_controller=lambda: ui.ControllerStatus(False))
    w.note_controller(V70)
    to_connect(w, qapp, checked=False)
    page = w.page(ui.PAGE_CONNECT)
    assert not page.checking and page.version.text() == "V70 informada pelo firmware."
    w.back()
    w.back()
    w.note_controller(a5.Identity(16, "ZJ-T4N_DO"))
    assert page.checking
    start = w.page(ui.PAGE_START)
    start._show(ui.ControllerStatus(True, a5.Identity(16, "ZJ-T4N_DO")))
    assert start.device.mark.tone == "warning" and "só grava o controle que tem a V70" in start.device.text()


def test_the_dongle_has_no_version_check(qapp, wizard):
    w = wizard([], patch=False)
    to_connect(w, qapp, checked=False)
    page = w.page(ui.PAGE_CONNECT)
    assert not page.checking and not page.first.isVisible() and not page.version.isVisible()


def test_a_v70_from_the_first_page_during_the_check_moves_the_page_on(qapp, controller):
    gate = threading.Event()
    w = controller(devices=[], read_controller=lambda: gate.wait(10) and ui.ControllerStatus(True, V70))
    to_connect(w, qapp, checked=False)
    page = w.page(ui.PAGE_CONNECT)
    assert page.checking and page.first.isVisible()
    w.note_controller(V70)                  # as the first page's reading, still running, would
    assert page.steps[ui.CONTROLLER].isVisible() and not page.first.isVisible()
    assert page.version.text() == "V70 informada pelo firmware."
    gate.set()
