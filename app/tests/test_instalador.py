import threading
import time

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
    monkeypatch.setattr(ui.download, "firmware", lambda progress: progress(100) or original)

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


def to_connect(w, qapp):
    to_prepare(w, qapp)
    w.next()
    assert w.currentId() == ui.PAGE_CONNECT


def to_write(w, qapp):
    to_connect(w, qapp)
    w.page(ui.PAGE_CONNECT).understood.setChecked(True)
    w.next()
    assert w.currentId() == ui.PAGE_WRITE
    qapp.processEvents()


def test_the_official_firmware_is_the_default(qapp, wizard):
    w = wizard([], patch=False)
    assert "desativado" in w.patch_button.text() and not w.page(ui.PAGE_START).notice.isVisible()
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.DONGLE_V16_SHA256


def test_the_patch_is_chosen_in_the_footer(qapp, wizard):
    w = wizard([], patch=False)
    w.patch_actions[True].trigger()
    assert "ativado" in w.patch_button.text() and w.page(ui.PAGE_START).notice.isVisible()
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.BATTERY_V2.result_sha256
    assert not w.patch_button.isVisible()
    w.back()
    assert w.patch_button.isVisible()
    w.patch_actions[False].trigger()
    to_prepare(w, qapp)
    assert w.page(ui.PAGE_PREPARE).built.sha256 == catalog.DONGLE_V16_SHA256


def test_warns_when_the_patch_would_be_removed(qapp, wizard):
    w = wizard([], patch=False, read=lambda: dongle.Status(True, ID, 6, None, dongle.PATCHED))
    page = w.page(ui.PAGE_START)
    wait(qapp, page.notice.isVisible)
    assert "removido" in page.notice.title.text() and "V16" in page.device.text()
    w.set_patch(True)
    assert "removido" not in page.notice.title.text()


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
        def run(*_):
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
    monkeypatch.setattr(ui.download, "firmware", lambda progress: gate.wait(10) and original)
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
