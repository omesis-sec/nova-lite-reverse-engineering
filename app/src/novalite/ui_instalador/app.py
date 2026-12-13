"""Installer window: a wizard that prepares the dongle firmware, writes it and checks the result."""
import os
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QActionGroup, QDesktopServices
from PySide6.QtWidgets import (QAbstractButton, QFileDialog, QHBoxLayout, QLineEdit, QMenu, QVBoxLayout, QWidget,
                               QWizard, QWizardPage)

from ..device import dongle, jl_dll, uboot
from ..firmware import builder, catalog, download, flash
from ..firmware.ufw import UfwError
from ..i18n import mark, tr
from ..ui import dialogs, theme
from ..ui.controls import Banner, Button, CheckBox, Option, ProgressBar, Status, Text
from ..ui.tokens import Space
from .steps import Instructions, StatusList, Steps
from .worker import Cancelled, ElevatedJob

PAGE_START, PAGE_PREPARE, PAGE_CONNECT, PAGE_WRITE, PAGE_VERIFY = range(5)
STEPS = (mark("Firmware"), mark("Preparação"), mark("Conexão"), mark("Gravação"), mark("Conferência"))


def data_dir():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NovaLiteInstalador"


class FilePicker(QWidget):
    changed = Signal(str)

    def __init__(self, name, choose):
        super().__init__()
        self.edit = QLineEdit()
        self.edit.setReadOnly(True)
        self.edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.edit.setAccessibleName(name)
        self.edit.setPlaceholderText(tr("Nada escolhido ainda"))
        self.choose = choose
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Space.S)
        layout.addWidget(self.edit, 1)
        layout.addWidget(Button(tr("Escolher…"), self._pick, "folder"))

    def _pick(self):
        if path := self.choose(self):
            self.set(path)

    def set(self, path):
        self.edit.setText(path)
        self.changed.emit(path)


class Page(QWizardPage):
    """A page with a title, an optional introduction and a vertical layout."""

    def __init__(self, title, intro=""):
        super().__init__()
        self.setAccessibleName(title)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(Space.XXL, Space.XL, Space.XXL, Space.L)
        self.box.setSpacing(Space.M)
        self.box.addWidget(Text(title, "title"))
        if intro:
            self.box.addWidget(Text(intro, tone=2))
        self.box.addSpacing(Space.S)


class StatusThread(QThread):
    result = Signal(object)
    leaving = []        # still reading after their window closed: a silent dongle takes seconds to give up on

    def __init__(self, read, parent=None):
        super().__init__(parent)
        self.read = read

    def run(self):
        try:
            self.result.emit(self.read())
        except Exception:       # an unreadable dongle is just "not connected yet"
            self.result.emit(dongle.Status(False))


class WatchPage(Page):
    """A page that asks the dongle about itself, now and then, while it is the current one."""

    def __init__(self, read, *texts):
        super().__init__(*texts)
        self.read, self.thread_ = read, None
        self.timer = QTimer(self, interval=2000)
        self.timer.timeout.connect(self._check)

    def watch(self, on):
        if on:
            self.timer.start()
            self._check()
        else:
            self.timer.stop()

    def stop(self):
        """Without waiting for a reading in progress."""
        self.timer.stop()
        if self.thread_:
            self.thread_.result.disconnect(self._show)
            self.thread_.finished.disconnect(self._finished)
            self.thread_.setParent(None)
            StatusThread.leaving[:] = [t for t in StatusThread.leaving if not t.isFinished()] + [self.thread_]
            self.thread_ = None

    def _check(self):
        if self.thread_ is None:
            self.thread_ = StatusThread(self.read, self)
            self.thread_.result.connect(self._show)
            self.thread_.finished.connect(self._finished)
            self.thread_.start()

    def _finished(self):
        self.thread_ = None


class StartPage(WatchPage):
    """What to install, and what the dongle has now."""

    def __init__(self, read):
        super().__init__(read, tr("Escolha o firmware"))
        self.device = Status("busy", tr("Procurando o dongle…"), keep=True)
        self.box.addWidget(self.device)
        self.box.addSpacing(Space.M)
        self.online = Option(tr("Firmware oficial V16"), tr("O instalador baixa do site da GameSir e confere antes de gravar."))
        self.local = Option(tr("Arquivo do meu computador"), tr("Um firmware oficial do dongle (.ufw), versão V16, que você já tem."))
        self.online.setChecked(True)
        self.picker = FilePicker(tr("Arquivo do meu computador"), lambda p: QFileDialog.getOpenFileName(
            p, tr("Firmware do dongle"), "", "Firmware (*.ufw)")[0])
        self.result = Status()
        for widget in (self.online, self.local, self.picker, self.result):
            self.box.addWidget(widget)
        self.box.addStretch()
        self.notice = Banner("info")
        self.box.addWidget(self.notice)
        self.local.toggled.connect(self._choose)
        self.picker.changed.connect(self._load)
        self.file, self.status, self.patch = None, None, False
        self._choose()
        self.set_patch(False)

    def _choose(self, *_):
        for widget in (self.picker, self.result):
            widget.setVisible(self.local.isChecked() and (widget is self.picker or bool(self.result.text())))
        self.completeChanged.emit()

    def _load(self, path):
        self.file = None
        try:
            data = Path(path).read_bytes()
            builder.check_source(data, catalog.ORIGINAL_V16)
            self.file = data
            self.result.set("success", tr("Firmware original V16 reconhecido."))
        except (OSError, UfwError) as e:
            self.result.set("error", str(e))
        self.completeChanged.emit()

    def set_patch(self, on):
        self.patch = on
        self._explain()

    def _show(self, status):
        self.status = status
        if not status.connected:
            self.device.set("info", tr("Dongle não conectado. Você pode preparar os arquivos mesmo assim."))
        else:
            kind = {dongle.PATCHED: tr("com o patch de bateria"), dongle.ORIGINAL: tr("firmware original")}.get(status.patch)
            if status.identity:
                version = f"V{status.identity.version}"
                self.device.set("success", tr("Dongle conectado: {about}", about=", ".join(filter(None, (version, kind)))))
            else:
                self.device.set("success", tr("Dongle conectado. Ligue o controle para ver a versão."))
        self._explain()

    def _explain(self):
        """Says it when what will be installed is not plainly the official firmware."""
        has = self.status.patch if self.status and self.status.connected else dongle.ORIGINAL
        removes = not self.patch and has != dongle.ORIGINAL
        if removes:
            self.notice.set("warning", tr("O patch de bateria será removido") if has == dongle.PATCHED else
                            tr("Se o dongle tiver o patch de bateria, ele será removido"),
                            tr("Para continuar vendo a bateria no painel, ative o patch no rodapé."))
        elif self.patch:
            self.notice.set("info", tr("Com o patch de bateria"), tr(catalog.BATTERY_V2.description))
        self.notice.setVisible(bool(removes or self.patch))

    def source(self):
        """The chosen file, or None to download it."""
        return self.file if self.local.isChecked() else None

    def isComplete(self):
        return self.online.isChecked() or self.file is not None


class Preparation(QObject):
    """Downloads, builds and checks in the background. A new start makes the previous one be ignored."""
    event = Signal(int, str, object)        # run, what, value

    def __init__(self, parent):
        super().__init__(parent)
        self.run = 0

    def start(self, source, image, dll, folder):
        self.run += 1
        threading.Thread(target=self._work, args=(self.run, source, image, dll, folder), daemon=True).start()

    def cancel(self):
        self.run += 1

    def _work(self, run, source, image, dll, folder):
        def say(what, value=None):
            if run == self.run:
                try:
                    self.event.emit(run, what, value)
                except RuntimeError:        # the window is gone
                    pass
        step = "firmware"
        try:
            if source is None:
                say("downloading", step)
                source = download.firmware(lambda percent: say("progress", percent))
            built = builder.build(source, image)
            say("built", built)
            step = "tool"
            if dll is None:
                say("downloading", step)
                dll = download.tool(folder, lambda percent: say("progress", percent))
            say("tool", dll)
        except (download.DownloadError, UfwError, OSError) as e:
            say("failed", (step, str(e)))
        except Exception as e:              # the page must always learn how it ended
            say("failed", (step, tr("Erro inesperado: {error}", error=repr(e))))


class PreparePage(Page):
    """Gets every file ready. Nothing is written to the dongle here."""

    def __init__(self, settings):
        super().__init__(tr("Preparar os arquivos"), tr("Nada é gravado no dongle nesta etapa."))
        self.settings = settings
        self.firmware, self.tool = Status(keep=True), Status()
        self.bar = ProgressBar()
        self.retry = Button(tr("Tentar de novo"), self._start, "refresh")
        self.choose = Button(tr("Escolher pasta…"), self._pick_tool, "folder")
        self.hash_title, self.hash = Text("SHA-256", "caption", 2), Text("", "mono", wrap=False)
        self.hash.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.save = Button(tr("Salvar arquivo .ufw…"), self._save, "save")
        self.saved = Status()
        for widget in (self.firmware, self.tool, self.bar):
            self.box.addWidget(widget)
        row = QHBoxLayout()
        row.setSpacing(Space.S)
        for widget in (self.retry, self.choose):
            row.addWidget(widget)
        row.addStretch()
        self.box.addLayout(row)
        self.box.addStretch()
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(self.hash_title)
        column.addWidget(self.hash)
        self.box.addLayout(column)
        self.box.addWidget(self.save)
        self.box.addWidget(self.saved)
        self.work = Preparation(self)
        self.work.event.connect(self._event)
        self.built = self.dll = None

    def initializePage(self):
        self.built = None
        self.saved.clear()
        self._start()

    def cleanupPage(self):
        self.work.cancel()

    def _known_tool(self):
        for folder in (self.settings.value("tool_folder", ""), str(data_dir() / "ferramenta")):
            if folder and (dll := jl_dll.locate(folder)):
                return dll
        return None

    def _start(self):
        self.dll = self.dll or self._known_tool()
        self.firmware.set("busy", tr("Preparando o firmware…"))
        self.tool.set("", "")
        for widget in (self.bar, self.retry, self.choose):
            widget.hide()
        self._show_file()
        self.work.start(self.wizard().page(PAGE_START).source(), self.wizard().image(), self.dll, data_dir() / "ferramenta")

    def _show_file(self):
        for widget in (self.hash_title, self.hash, self.save):
            widget.setVisible(self.built is not None)
        self.completeChanged.emit()

    def _event(self, run, what, value):
        if run != self.work.run:
            return
        if what == "downloading":
            self.bar.reset()
            self.bar.setValue(0)
            self.bar.show()
            line, text = ((self.firmware, tr("Baixando o firmware da GameSir…")) if value == "firmware" else
                          (self.tool, tr("Baixando a ferramenta de gravação da GameSir…")))
            line.set("busy", text)
        elif what == "progress":
            self.bar.setValue(value)
        elif what == "built":
            self.built = value
            self.bar.hide()
            self.firmware.set("success", tr("{name}: criado e conferido.", name=tr(self.wizard().image().title))
                              if self.wizard().image().edits else tr("Firmware oficial V16 conferido."))
            self.hash.setText(value.sha256)
            self._show_file()
        elif what == "tool":
            self.dll = value
            self.bar.hide()
            self.tool.set("success", tr("Ferramenta de gravação conferida."))
            self.completeChanged.emit()
            self.wizard().button(QWizard.WizardButton.NextButton).setFocus()
        elif what == "failed":
            step, message = value
            self.bar.hide()
            hint = (tr("Tente de novo ou volte e escolha um arquivo do computador.") if step == "firmware" else
                    tr("Tente de novo ou escolha a pasta onde você extraiu o atualizador manual da GameSir."))
            (self.firmware if step == "firmware" else self.tool).set("error", f"{message} {hint}")
            self.retry.show()
            self.choose.setVisible(step == "tool")

    def _pick_tool(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Pasta que contém {file}", file=jl_dll.DLL_NAME))
        if folder:
            self.set_tool(folder)

    def set_tool(self, folder):
        dll = jl_dll.locate(folder)
        if dll:
            self.settings.setValue("tool_folder", folder)
            self.retry.hide()
            self.choose.hide()
            self._event(self.work.run, "tool", dll)
        else:
            self.tool.set("error", tr("A versão conhecida de {file} não está nessa pasta.", file=jl_dll.DLL_NAME))

    def _save(self):
        path = QFileDialog.getSaveFileName(self, tr("Salvar firmware"), f"{self.wizard().image().id}.ufw", "Firmware (*.ufw)")[0]
        if path:
            try:
                Path(path).write_bytes(self.built.data)
                self.saved.set("success", tr("Salvo em {path}", path=path))
            except OSError as e:
                self.saved.set("error", tr("Não foi possível salvar: {error}", error=e))

    def isComplete(self):
        return self.built is not None and self.dll is not None


class ConnectPage(Page):
    """Waits for the dongle in update mode."""

    def __init__(self, find):
        super().__init__(tr("Dongle em modo de atualização"))
        self.find = find
        layout = self.box
        layout.addWidget(Instructions(tr("Desconecte o dongle do computador."),
                                      tr("Segure o botão do dongle e conecte-o de novo, sem soltar."),
                                      tr("Solte quando a luz apagar.")))
        layout.addSpacing(Space.XS)
        layout.addWidget(Banner("warning", tr("Não formate o disco"), tr("Se o Windows oferecer para formatar, clique em Cancelar.")))
        layout.addSpacing(Space.XS)
        self.status = Status(keep=True)
        layout.addWidget(self.status)
        layout.addStretch()
        self.understood = CheckBox(tr("Entendo que gravar firmware tem risco e que não devo desconectar o dongle durante a "
                                      "gravação"))
        self.understood.toggled.connect(lambda _: self.completeChanged.emit())
        layout.addWidget(self.understood)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)
        self.ready = False

    def initializePage(self):
        self.understood.setChecked(False)
        self.setCommitPage(True)
        self.setButtonText(QWizard.WizardButton.CommitButton, tr("Gravar"))
        self._look()
        self.timer.start()

    def cleanupPage(self):
        self.timer.stop()

    def validatePage(self):
        self._look()
        if self.isComplete():
            self.timer.stop()
        return self.isComplete()

    def _look(self):
        devices = self.find()
        try:
            letter = flash.pick_device(devices).letter
            self.ready, tone, text = True, "success", tr("Dongle em modo de atualização (unidade {letter}:).", letter=letter)
        except flash.FlashRefused as e:
            self.ready, tone, text = False, *(("error", str(e)) if devices else ("busy", tr("Aguardando o dongle…")))
        self.status.set(tone, text)
        self.completeChanged.emit()

    def isComplete(self):
        return self.ready and self.understood.isChecked()


class WritePage(Page):
    """Starts the elevated worker and follows it. The window cannot be closed while it writes."""

    def __init__(self, job_factory):
        super().__init__(tr("Gravar no dongle"))
        self.job_factory = job_factory
        self.bar, self.status, self.percent = ProgressBar(), Status(keep=True), Text("", "strong", wrap=False)
        self.notice = Banner("warning")
        self.retry = Button(tr("Tentar de novo"), self._start, "refresh")
        self.log = Text("", "caption", 3)
        self.log.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout = self.box
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(self.percent)
        layout.addLayout(row)
        layout.addWidget(self.bar)
        layout.addSpacing(Space.S)
        layout.addWidget(self.notice)
        layout.addWidget(self.retry)
        layout.addStretch()
        self.show_log = Button(tr("Abrir pasta"), self._open_log, kind="quiet")
        self.show_log.hide()
        row = QHBoxLayout()
        row.addWidget(self.log, 1)
        row.addWidget(self.show_log)
        layout.addLayout(row)
        self.bar.valueChanged.connect(lambda v: self.percent.setText(f"{v}%"))
        self.timer = QTimer(self, interval=200)
        self.timer.timeout.connect(self._poll)
        self.job = None
        self.done = False
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._remove_copies()

    @staticmethod
    def _remove_copies():
        """The firmware is only on the disk for the elevated process to read it. Only the logs stay."""
        for copy in (data_dir() / "gravacoes").glob("*.ufw"):
            try:
                copy.unlink()
            except OSError:         # in use: the next time
                pass

    @staticmethod
    def _open_log():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir() / "gravacoes")))

    @property
    def busy(self):
        return self.job is not None and not self.job.finished

    def initializePage(self):
        self.done = False
        QTimer.singleShot(0, self._start)

    def _start(self):
        if self.busy or self.done:
            return
        self.setFocus()                 # not on Close, where Qt would put it
        self.retry.hide()
        self.notice.hide()
        self.bar.failed = False
        self.bar.setValue(0)
        self.percent.clear()
        self.status.set("busy", tr("Aguardando a permissão de administrador do Windows…"))
        folder = data_dir() / "gravacoes"
        stem = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        ufw, events = stem.with_suffix(".ufw"), stem.with_suffix(".jsonl")
        self.log.setText(tr("Registro: {file}", file=events.name))
        self.show_log.show()
        self.log.setToolTip(str(events))
        try:
            folder.mkdir(parents=True, exist_ok=True)
            ufw.write_bytes(self.wizard().page(PAGE_PREPARE).built.data)
            job = self.job_factory(ufw, self.wizard().page(PAGE_PREPARE).dll, events)
            job.start()
        except (Cancelled, OSError) as e:
            self._remove_copies()
            self._stopped("error", str(e), retry=True)
            return
        self.job = job
        self.timer.start()

    def _poll(self):
        for event in self.job.poll():
            if "progress" in event:
                self.bar.setValue(event["progress"])
            state, message = event.get("state"), event.get("message", "")
            if state == "checking":
                self.status.set("busy", tr("Conferindo o arquivo e o aparelho…"))
            elif state == "writing":
                self.status.set("busy", tr("Gravando…"))
                self._warn("warning", tr("Não desconecte o dongle"), tr("A gravação leva alguns instantes."))
            elif state == "done":
                self.done = True
                self.bar.setValue(100)
                self._stopped("success", tr("Gravação concluída."))
            elif state == "refused":
                self._stopped("error", message, retry=True)
            elif state == "failed":
                self.bar.failed = True
                self._stopped("error", tr("A gravação falhou: {error}", error=message), retry=True)
                self._warn("error", tr("A gravação não terminou"), tr(
                    "Clique em Tentar de novo. Se o dongle não for mais encontrado, reconecte-o segurando o botão. "
                    "Se ele não entrar no modo de atualização, a gravação não pode ser refeita por aqui."))
        if self.job.finished:
            self.timer.stop()
            self._remove_copies()

    def _warn(self, *what):
        self.notice.set(*what)
        self.notice.show()

    def _stopped(self, tone, text, retry=False):
        self.notice.hide()
        self.status.set(tone, text)
        self.retry.setVisible(retry)
        if retry:
            self.retry.setFocus()
        self.completeChanged.emit()

    def isComplete(self):
        return self.done


class VerifyPage(WatchPage):
    """Confirms, after reconnecting, that the dongle runs what was written."""

    def __init__(self, read):
        super().__init__(read, tr("Conferir"), tr("Desconecte o dongle e conecte-o de novo, sem segurar o botão. Depois ligue o controle."))
        self.text = StatusList()
        self.box.addWidget(self.text)
        self.box.addStretch()

    def initializePage(self):
        self.text.set(("busy", tr("Aguardando o dongle…")))

    def _show(self, s):
        if not s.connected or s.identity is None:
            self.text.set(("busy", tr("Aguardando o dongle…")))
            return
        lines = [("success", tr("Dongle respondendo: {version}.", version=f"V{s.identity.version}"))]
        want = dongle.PATCHED if self.wizard().image().edits else dongle.ORIGINAL
        if s.patch != want:
            lines.append(("error", tr("O firmware em uso não é o que foi gravado. Reconecte o dongle; se continuar, grave de novo.")))
        elif want == dongle.ORIGINAL:
            lines.append(("success", tr("Firmware original em uso.")))
        elif s.battery:
            lines.append(("success", tr("Bateria do controle: {percent}%. Está tudo funcionando.", percent=s.battery.percent)))
        else:
            lines.append(("success", tr("Patch de bateria em uso. Ligue o controle para testar a leitura.")))
        self.text.set(*lines)


class Installer(QWizard):
    def __init__(self, parent=None, patch=False, settings=None, find=uboot.find_update_devices, read=dongle.read_status,
                 job_factory=ElevatedJob):
        super().__init__(parent)
        settings = settings or QSettings(str(data_dir() / "settings.ini"), QSettings.Format.IniFormat)
        self.patch = False
        self.setWindowTitle(tr("Instalar firmware"))
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnLastPage)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage)
        self.setOption(QWizard.WizardOption.HaveCustomButton1)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(760, 580)
        kind, self._buttons = QWizard.WizardButton, []
        for which, text, look in ((kind.BackButton, tr("Voltar"), "standard"), (kind.NextButton, tr("Avançar"), "primary"),
                                  (kind.CommitButton, tr("Gravar"), "primary"), (kind.FinishButton, tr("Concluir"), "primary"),
                                  (kind.CancelButton, tr("Fechar"), "quiet"), (kind.CustomButton1, "", "subtle")):
            self._buttons.append(Button(text, kind=look))      # QWizard does not keep the Python object alive
            self.setButton(which, self._buttons[-1])
            self.setButtonText(which, text)
        self.setButtonLayout([kind.CustomButton1, kind.Stretch, kind.CancelButton, kind.BackButton, kind.NextButton,
                              kind.CommitButton, kind.FinishButton])
        self._steps = Steps([tr(name) for name in STEPS])
        self.setSideWidget(self._steps)
        for number, page in ((PAGE_START, StartPage(read)), (PAGE_PREPARE, PreparePage(settings)),
                             (PAGE_CONNECT, ConnectPage(find)), (PAGE_WRITE, WritePage(job_factory)),
                             (PAGE_VERIFY, VerifyPage(read))):
            self.setPage(number, page)
        self._add_patch_menu()
        self.set_patch(patch)
        self.currentIdChanged.connect(self._moved)
        QTimer.singleShot(0, self.page(PAGE_START), self.page(PAGE_START).online.setFocus)

    def image(self):
        return catalog.BATTERY_V2 if self.patch else catalog.ORIGINAL_V16

    def _add_patch_menu(self):
        """The patch is an extra: it lives in a small menu of the footer."""
        self.patch_button, self.patch_menu = self._buttons[-1], QMenu(self)
        self.patch_button.icon_name = "chevron_up"
        self.patch_menu.setWindowFlags(self.patch_menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                                       | Qt.WindowType.NoDropShadowWindowHint)
        self.patch_menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        group = QActionGroup(self)
        self.patch_actions = {}
        for on, text in ((False, tr("Sem patch")), (True, tr(catalog.BATTERY_V2.title))):
            action = self.patch_menu.addAction(text)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda _=False, v=on: self.set_patch(v))
            self.patch_actions[on] = action
        self.patch_button.clicked.connect(self._open_patch_menu)

    def _open_patch_menu(self):
        at = self.patch_button.mapToGlobal(self.patch_button.rect().topLeft())
        at.setY(at.y() - self.patch_menu.sizeHint().height() - 2)
        self.patch_menu.popup(at)

    def set_patch(self, on):
        self.patch = on
        self.patch_actions[on].setChecked(True)
        self.setButtonText(QWizard.WizardButton.CustomButton1,
                           tr("Patch de bateria: ativado") if on else tr("Patch de bateria: desativado"))
        self.patch_button.updateGeometry()
        self.page(PAGE_START).set_patch(on)

    def _moved(self, number):
        self._steps.set_current(number)
        self.patch_button.setVisible(number == PAGE_START)
        for page in (PAGE_START, PAGE_VERIFY):
            self.page(page).watch(number == page)

    def validateCurrentPage(self):      # QWizard itself only disables the button
        return self.currentPage().isComplete() and super().validateCurrentPage()

    def showEvent(self, event):
        super().showEvent(event)
        theme.paint_title_bar(self)
        for b in self.findChildren(QAbstractButton):    # the back arrow of the Aero style, that Qt leaves behind
            if type(b) is QAbstractButton:
                b.setFixedSize(0, 0)
                b.hide()
        for row in self.findChildren(QHBoxLayout):      # the buttons, in line with the page above them
            if row.indexOf(self._buttons[0]) >= 0:
                row.setContentsMargins(Space.S, Space.M, Space.XXL, Space.M)

    def reject(self):
        self._leave(super().reject)

    def closeEvent(self, event):
        if self.busy:
            self.warn_busy()
            event.ignore()
        else:
            super().closeEvent(event)

    def _leave(self, go):
        if self.busy:
            self.warn_busy()
        else:
            go()

    @property
    def busy(self):
        return self.page(PAGE_WRITE).busy

    def warn_busy(self):
        dialogs.warn(self, tr("Gravação em andamento"), tr("Espere terminar antes de fechar."))

    def done(self, result):
        self.page(PAGE_PREPARE).work.cancel()
        self.page(PAGE_CONNECT).timer.stop()
        for page in (PAGE_START, PAGE_VERIFY):
            self.page(page).stop()
        super().done(result)
