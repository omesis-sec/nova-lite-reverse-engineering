"""Installer window: a wizard that prepares the firmware of the dongle or of the controller, writes it and checks the result.

The device (`target`, catalog.DONGLE or catalog.CONTROLLER) is chosen on the first page and goes with every step: the
image, the download, the update mode, the elevated job and the check at the end.
"""
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractButton, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout,
                               QWidget, QWizard, QWizardPage)

from ..device import a5, dongle, hid, jl_dll, profile, uboot
from ..firmware import builder, catalog, download, flash, history
from ..firmware.ufw import UfwError
from ..i18n import mark, tr
from ..ui import dialogs, theme
from ..ui.controls import Banner, Button, CheckBox, Option, ProgressBar, Row, Segmented, Status, Switch, Text, show_if
from ..ui.tokens import Space
from .steps import Instructions, StatusList, Steps
from .worker import Cancelled, ElevatedJob

PAGE_START, PAGE_PREPARE, PAGE_CONNECT, PAGE_WRITE, PAGE_VERIFY = range(5)
STEPS = (mark("Firmware"), mark("Preparação"), mark("Conexão"), mark("Gravação"), mark("Conferência"))
DONGLE, CONTROLLER = catalog.DONGLE, catalog.CONTROLLER
ORIGINAL = {DONGLE: catalog.ORIGINAL_V16, CONTROLLER: catalog.ORIGINAL_V70}
# What the V70 answers to E2: 0x70 and its name cut to nine letters (re/instalador_controle/t80b_resultado.md, 3.2).
CONTROLLER_VERSION, CONTROLLER_NAME = 70, "ZJ-T4N_LI"
DONGLE_VERSION = 16
HEIGHT = 720         # of the window, when the screen has the room: the first page fits without scrolling


def is_v70(identity):
    return identity is not None and identity.version == CONTROLLER_VERSION and identity.name.startswith(CONTROLLER_NAME)


def data_dir():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NovaLiteInstalador"


@dataclass(frozen=True)
class ControllerStatus:
    connected: bool                     # by cable
    identity: a5.Identity | None = None


def controller_status(find=dongle.find_controller, open_=hid.HidDevice):
    """The controller by cable and what its firmware says it is (E2). Never asks it anything else."""
    info = find()
    if info is None:
        return ControllerStatus(False)
    try:
        with open_(info.path) as device:
            return ControllerStatus(True, profile.identity(device))
    except OSError:         # no answer (SessionError), or it left the USB: the version is not confirmed
        return ControllerStatus(True)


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
    """A page with a title, an optional introduction and a vertical layout. With `scroll`, the layout scrolls when the
    window is too short for it."""

    def __init__(self, title="", intro="", scroll=False):
        super().__init__()
        self.box = QVBoxLayout(self)
        if scroll:
            self.box.setContentsMargins(0, 0, 0, 0)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            area.viewport().setAutoFillBackground(False)
            inside = QWidget()
            inside.setObjectName("scrolled")
            inside.setAutoFillBackground(False)
            area.setWidget(inside)
            self.box.addWidget(area)
            self.box = QVBoxLayout(inside)
        self.box.setContentsMargins(Space.XXL, Space.XL, Space.XXL, Space.L)
        self.box.setSpacing(Space.M)
        self.title_, self.intro = Text("", "title"), Text("", tone=2)
        self.box.addWidget(self.title_)
        self.box.addWidget(self.intro)
        self.box.addSpacing(Space.S)
        self.set_title(title, intro)

    def set_title(self, title, intro=""):
        self.setAccessibleName(title)
        self.title_.setText(title)
        self.intro.setText(intro)
        self.intro.setVisible(bool(intro))

    @property
    def target(self):
        return self.wizard().target


class StatusThread(QThread):
    result = Signal(object)
    leaving = []        # still reading after their window closed: a silent dongle takes seconds to give up on

    def __init__(self, read, parent=None, failed=dongle.Status(False)):
        super().__init__(parent)
        self.read, self.failed = read, failed

    def run(self):
        try:
            self.result.emit(self.read())
        except Exception:       # an unreadable device is just "not connected yet"
            self.result.emit(self.failed)


class WatchPage(Page):
    """A page that asks the chosen device about itself, now and then, while it is the current one."""

    def __init__(self, read, read_controller, *texts, **options):
        super().__init__(*texts, **options)
        self.readers = {DONGLE: (read, dongle.Status(False)), CONTROLLER: (read_controller, ControllerStatus(False))}
        self.thread_ = None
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
            read, failed = self.readers[self.target]
            self.thread_ = StatusThread(read, self, failed)
            self.thread_.result.connect(self._show)
            self.thread_.finished.connect(self._finished)
            self.thread_.start()

    def _finished(self):
        self.thread_ = None


class StartPage(WatchPage):
    """Which device, what to install with which patches, and what the device has now.

    The patches are in sight, by device, all off by default. Below them, the image that will be written and, when it is the
    one this program last wrote on that device (or, for the dongle, the one its reading shows), a note that it is already
    there. The note never stops the writing: writing again can be useful."""

    def __init__(self, read, read_controller):
        super().__init__(read, read_controller, tr("Escolha o firmware"), scroll=True)
        self.device_choice = Segmented(tr("Aparelho"), ((tr("Dongle"), DONGLE), (tr("Controle"), CONTROLLER)), DONGLE)
        self.box.addWidget(self.device_choice, 0, Qt.AlignmentFlag.AlignLeft)
        self.device = Status("busy", "", keep=True)
        self.box.addWidget(self.device)
        self.box.addSpacing(Space.M)
        self.online, self.local = Option("", ""), Option(tr("Arquivo do meu computador"), "")
        self.online.setChecked(True)
        self.picker = FilePicker(tr("Arquivo do meu computador"), self._choose_file)
        self.result, self.source_about, self.abouts = Status(), Text("", "caption", 2), {}
        row = QHBoxLayout()
        row.setSpacing(Space.S)
        for option in (self.online, self.local):
            row.addWidget(option, 1)
        self.box.addLayout(row)
        for widget in (self.source_about, self.picker, self.result):
            self.box.addWidget(widget)
        self.box.addSpacing(Space.L)
        self.box.addWidget(Text(tr("Patches"), "strong"))
        self._build_patches()
        self.box.addSpacing(Space.L)
        summary = QVBoxLayout()
        summary.setSpacing(2)
        self.summary_title, self.summary = Text(tr("Será gravado"), "caption", 2), Text("", "strong")
        for widget in (self.summary_title, self.summary):
            summary.addWidget(widget)
        self.box.addLayout(summary)
        self.already = Status()
        self.box.addWidget(self.already)
        self.box.addStretch()
        self.notice = Banner("info")
        self.box.addWidget(self.notice)
        self.local.toggled.connect(self._choose)
        self.picker.changed.connect(self._load)
        self.file, self.status, self.last = None, None, None

    def _build_patches(self):
        """One block for each device; only the chosen device's is shown."""
        battery = catalog.BATTERY_V2
        self.battery = Switch(tr(battery.title))
        self.dongle_patches = Row(tr(battery.title), self.battery, tr(battery.description))
        self.turbo = Switch(tr("Bloquear o atalho do turbo"))
        turbo = Row(tr("Bloquear o atalho do turbo"), self.turbo,
                    tr("Tira os atalhos do turbo (M + botão e M duas vezes). O turbo continua na aba Controle, pelo cabo."))
        self.modes = catalog.led_modes()         # empty while the LED images are out of the catalog: no LED option
        self.led = Segmented(tr("LED pela bateria"), ((tr("Original"), None), *((tr(m.title), m.id) for m in self.modes)),
                             None)
        self.led_about = Text("", "caption", 2)
        self.led_box = QWidget()
        column = QVBoxLayout(self.led_box)
        column.setContentsMargins(0, Space.M, 0, Space.M)
        column.setSpacing(Space.S)
        column.addWidget(Text(tr("LED pela bateria")))
        column.addWidget(self.led, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self.led_about)
        show_if(self.led_box, bool(self.modes))
        self.controller_patches = QWidget()
        column = QVBoxLayout(self.controller_patches)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(turbo)
        column.addWidget(self.led_box)
        for block in (self.dongle_patches, self.controller_patches):
            self.box.addWidget(block)

    def _choose_file(self, parent):
        title = tr("Firmware do dongle") if self.target == DONGLE else tr("Firmware do controle")
        return QFileDialog.getOpenFileName(parent, title, "", "Firmware (*.ufw)")[0]

    def set_target(self, target):
        """Called by the wizard. Forgets the chosen file and what the other device said."""
        if target == DONGLE:
            self.online.setText(tr("Firmware oficial V16"))
            self.abouts[self.local] = tr("Um firmware oficial do dongle (.ufw), versão V16, que você já tem.")
            self.device.set("busy", tr("Procurando o dongle…"))
        else:
            self.online.setText(tr("Firmware oficial V70"))
            self.abouts[self.local] = tr("Um firmware oficial do controle (.ufw), versão V70, que você já tem.")
            self.device.set("busy", tr("Procurando o controle pelo cabo…"))
        self.abouts[self.online] = tr("O instalador baixa do site da GameSir e confere antes de gravar.")
        for option in (self.online, self.local):
            option.setAccessibleDescription(self.abouts[option])
            option.updateGeometry()
            option.update()
        self.file = self.status = None
        self.picker.edit.clear()
        self.result.clear()
        self.dongle_patches.setVisible(target == DONGLE)
        self.controller_patches.setVisible(target == CONTROLLER)
        self.last = history.last_written(target, data_dir() / "gravacoes")
        if self.thread_ or self.timer.isActive():       # a reading of the other device is of no use now
            self.stop()
            self.watch(True)
        self._choose()
        self.explain()

    def _choose(self, *_):
        self.source_about.setText(self.abouts[self.local if self.local.isChecked() else self.online])
        for widget in (self.picker, self.result):
            widget.setVisible(self.local.isChecked() and (widget is self.picker or bool(self.result.text())))
        self.completeChanged.emit()

    def _load(self, path):
        self.file = None
        try:
            data = Path(path).read_bytes()
            builder.check_source(data, ORIGINAL[self.target])
            self.file = data
            self.result.set("success", tr("Firmware original V16 reconhecido.") if self.target == DONGLE else
                            tr("Firmware original V70 reconhecido."))
        except (OSError, UfwError) as e:
            self.result.set("error", str(e))
        self._choose()

    def _show(self, status):
        self.status = status
        if self.target == CONTROLLER:
            self._show_controller(status)
        elif not status.connected:
            self.device.set("info", tr("Dongle não conectado. Você pode preparar os arquivos mesmo assim."))
        else:
            kind = {dongle.PATCHED: tr("com o patch de bateria"), dongle.ORIGINAL: tr("firmware original")}.get(status.patch)
            if status.identity:
                version = f"V{status.identity.version}"
                self.device.set("success", tr("Dongle conectado: {about}", about=", ".join(filter(None, (version, kind)))))
            else:
                self.device.set("success", tr("Dongle conectado. Ligue o controle para ver a versão."))
        self.explain()

    def _show_controller(self, status):
        if not status.connected:
            self.device.set("info", tr("Controle não conectado pelo cabo. Você pode preparar os arquivos mesmo assim."))
        elif status.identity:
            self.wizard().note_controller(status.identity)
            version = f"V{status.identity.version}"
            if is_v70(status.identity):
                self.device.set("success", tr("Controle conectado pelo cabo: {version}", version=version))
            else:
                self.device.set("warning", tr("Controle conectado pelo cabo: {version}. O instalador só grava o controle "
                                              "que tem a V70.", version=version))
        else:
            self.device.set("success", tr("Controle conectado pelo cabo."))

    def explain(self):
        """The image that will be written, whether it is already there, and a warning when the dongle would lose its patch."""
        image = self.wizard().image() if self.wizard() else ORIGINAL[DONGLE]
        self.summary.setText(tr(image.title))
        self.summary.setToolTip(tr(image.description))
        mode = next((m for m in self.modes if m.id == image.led), None)
        self.led_about.setText(tr(mode.description) if mode else tr("O LED fica como no firmware oficial."))
        if note := self._already(image):
            self.already.set("info", note)
        else:
            self.already.clear()
        if image.target == CONTROLLER:
            # No query tells whether the controller has a patch (t80b, 3.3): nothing to warn about it.
            self.notice.hide()
            return
        has = self.status.patch if self.status and self.status.connected else dongle.ORIGINAL
        removes = not image.edits and has != dongle.ORIGINAL
        if removes:
            self.notice.set("warning", tr("O patch de bateria será removido") if has == dongle.PATCHED else
                            tr("Se o dongle tiver o patch de bateria, ele será removido"),
                            tr("Para continuar vendo a bateria no painel, ative o patch de bateria acima."))
        self.notice.setVisible(removes)

    def _already(self, image):
        """A note when the chosen image is the one the device has. Empty otherwise.

        The dongle's reading, when there is one, says it for sure and wins over the records. For the controller there is
        only the record of what this program wrote: it is said as that, never as checked."""
        s = self.status
        if image.target == DONGLE and s and s.connected and s.identity and s.patch != dongle.UNKNOWN:
            if s.identity.version != DONGLE_VERSION or (s.patch == dongle.PATCHED) != bool(image.edits):
                return ""
            return (tr("O dongle já está com o patch de bateria. Você pode gravar de novo, se quiser.") if image.edits else
                    tr("O dongle já está com o firmware oficial V16. Você pode gravar de novo, se quiser."))
        last = self.last
        if last is None or last.target != image.target or last.sha256 != image.result_sha256:
            return ""
        date = last.when.strftime(tr("%d/%m"))
        return (tr("Esta escolha já foi gravada por este app no controle em {date}. Você pode gravar de novo, se quiser.",
                   date=date) if image.target == CONTROLLER else
                tr("Esta escolha já foi gravada por este app no dongle em {date}. Você pode gravar de novo, se quiser.",
                   date=date))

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
                source = download.firmware(lambda percent: say("progress", percent), target=image.target)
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
    """Gets every file ready. Nothing is written to the device here."""

    def __init__(self, settings):
        super().__init__(tr("Preparar os arquivos"))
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
        self.set_title(tr("Preparar os arquivos"), tr("Nada é gravado no dongle nesta etapa.") if self.target == DONGLE
                       else tr("Nada é gravado no controle nesta etapa."))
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
            image = self.wizard().image()
            self.firmware.set("success", tr("{name}: criado e conferido.", name=tr(image.title)) if image.edits else
                              tr("Firmware oficial V16 conferido.") if self.target == DONGLE else
                              tr("Firmware oficial V70 conferido."))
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
    """Waits for the chosen device in update mode. Before writing the controller, says what can go wrong.

    The controller is first checked by cable, switched on as usual: it must say V70 (E2), or nothing is written. Only then
    the page asks for M + B + X: in update mode it can no longer be asked. A V70 already read on the first page counts."""

    def __init__(self, find, read_controller):
        super().__init__()
        self.find, self.read_controller, self.thread_ = find, read_controller, None
        layout = self.box
        self.first = Instructions(tr("Ligue o controle e conecte-o ao computador pelo cabo, direto numa porta USB, sem hub. "
                                     "O instalador confere a versão dele antes de pedir o modo de atualização."))
        layout.addWidget(self.first)
        self.steps = {
            DONGLE: Instructions(tr("Desconecte o dongle do computador."),
                                 tr("Segure o botão do dongle e conecte-o de novo, sem soltar."),
                                 tr("Solte quando a luz apagar.")),
            CONTROLLER: Instructions(tr("Desligue o controle e desconecte o cabo dele do computador."),
                                     tr("Segure M + B + X (o M fica abaixo do direcional) e conecte o cabo direto numa "
                                        "porta USB do computador, sem hub."),
                                     tr("Solte quando a luz apagar.")),
        }
        for steps in self.steps.values():
            layout.addWidget(steps)
        layout.addSpacing(Space.XS)
        self.no_format = Banner("warning", tr("Não formate o disco"), tr("Se o Windows oferecer para formatar, clique em Cancelar."))
        layout.addWidget(self.no_format)
        # t71a 6.6 and t70d: one installation, replaced in place, and no proven way back without opening the controller.
        self.risk = Banner("warning", tr("Antes de gravar no controle"), tr(
            "A gravação substitui o firmware do controle. Se ela falhar, não há garantia de recuperar o controle sem "
            "abri-lo. Carregue a bateria antes, use o cabo direto no computador e não mexa no controle até o fim."))
        layout.addWidget(self.risk)
        layout.addSpacing(Space.XS)
        self.version, self.status = Status(), Status()      # the controller's version, then the update mode
        layout.addWidget(self.version)
        layout.addWidget(self.status)
        layout.addStretch()
        self.understood = CheckBox("")
        self.understood.toggled.connect(lambda _: self.completeChanged.emit())
        layout.addWidget(self.understood)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)
        self.ready = False

    def initializePage(self):
        controller = self.target == CONTROLLER
        self.set_title(tr("Controle em modo de atualização") if controller else tr("Dongle em modo de atualização"))
        self.risk.setVisible(controller)
        self.status.clear()
        self.version.clear()
        if controller and not self.checking:
            self.version.set("success", tr("V70 informada pelo firmware."))
        self._stage()
        self.understood.setText(tr("Entendo que gravar firmware tem risco e que não devo desconectar nem mexer no controle "
                                   "durante a gravação") if controller else
                                tr("Entendo que gravar firmware tem risco e que não devo desconectar o dongle durante a "
                                   "gravação"))
        self.understood.setChecked(False)
        self.setCommitPage(True)
        self.setButtonText(QWizard.WizardButton.CommitButton, tr("Gravar"))
        self._look()
        self.timer.start()

    def cleanupPage(self):
        self.timer.stop()
        self._stop_reading()

    def _stop_reading(self):
        if self.thread_:
            self.thread_.result.disconnect(self._checked)
            self.thread_.finished.disconnect(self._read)
            self.thread_.setParent(None)
            StatusThread.leaving[:] = [t for t in StatusThread.leaving if not t.isFinished()] + [self.thread_]
            self.thread_ = None

    @property
    def checking(self):
        """The controller still has to say V70 before the update mode is asked for."""
        return self.target == CONTROLLER and not self.wizard().controller_v70

    def _stage(self):
        for target, steps in self.steps.items():
            steps.setVisible(target == self.target and not self.checking)
        self.first.setVisible(self.checking)
        self.no_format.setVisible(not self.checking)

    def validatePage(self):
        self._look()
        if self.isComplete():
            self.timer.stop()
        return self.isComplete()

    def _look(self):
        self._stage()
        if self.checking:
            return self._check_version()
        devices = self.find()
        try:
            letter = flash.pick_device(devices, self.target).letter
            text = (tr("Controle em modo de atualização (unidade {letter}:).", letter=letter) if self.target == CONTROLLER
                    else tr("Dongle em modo de atualização (unidade {letter}:).", letter=letter))
            self.ready, tone = True, "success"
        except flash.FlashRefused as e:
            waiting = tr("Aguardando o controle…") if self.target == CONTROLLER else tr("Aguardando o dongle…")
            self.ready, tone, text = False, *(("error", str(e)) if devices else ("busy", waiting))
        self.status.set(tone, text)
        self.completeChanged.emit()

    def _check_version(self):
        self.ready = False
        if any(d.chip == CONTROLLER for d in self.find()):
            self.version.set("error", tr("O controle já está no modo de atualização, e a versão dele não foi conferida antes. "
                                        "Nada será gravado. Para sair desse modo, segure o HOME por uns 10 segundos; "
                                        "depois ligue-o normalmente pelo cabo e volte a esta etapa."))
        elif self.thread_ is None:
            self.thread_ = StatusThread(self.read_controller, self, ControllerStatus(False))
            self.thread_.result.connect(self._checked)
            self.thread_.finished.connect(self._read)
            self.thread_.start()
            if not self.version.text():
                self.version.set("busy", tr("Aguardando o controle pelo cabo…"))
        self.completeChanged.emit()

    def _read(self):
        self.thread_ = None

    def _checked(self, s):
        if not self.checking:       # a reading of the first page, finished meanwhile, already said V70
            return
        if not s.connected:
            self.version.set("busy", tr("Aguardando o controle pelo cabo…"))
        elif s.identity is None:
            self.version.set("error", tr("O controle não respondeu pelo cabo. Nada será gravado. Conecte-o ligado, com um cabo "
                                        "de dados, direto no computador."))
        else:
            self.wizard().note_controller(s.identity)
            if self.checking:
                self.version.set("error", tr("O controle informa {version}, não a V70. O instalador só grava a V70, e gravar "
                                            "trocaria a versão dele. Nada será gravado.", version=f"V{s.identity.version}"))

    def noted(self):
        """The wizard learned what the controller is, from this page or from a reading of the first one."""
        if self.checking:
            return
        self.version.set("success", tr("V70 informada pelo firmware."))
        self._look()

    def isComplete(self):
        return self.ready and self.understood.isChecked()


class WritePage(Page):
    """Starts the elevated worker and follows it. The window cannot be closed while it writes."""

    def __init__(self, job_factory):
        super().__init__()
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
        self.set_title(tr("Gravar no controle") if self.target == CONTROLLER else tr("Gravar no dongle"))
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
            job = self.job_factory(ufw, self.wizard().page(PAGE_PREPARE).dll, events, self.target)
            job.start()
        except (Cancelled, OSError) as e:
            self._remove_copies()
            self._stopped("error", str(e), retry=True)
            return
        self.job = job
        self.timer.start()

    def _poll(self):
        controller = self.target == CONTROLLER
        for event in self.job.poll():
            if "progress" in event:
                self.bar.setValue(event["progress"])
            state, message = event.get("state"), event.get("message", "")
            if state == "checking":
                self.status.set("busy", tr("Conferindo o arquivo e o aparelho…"))
            elif state == "writing":
                self.status.set("busy", tr("Gravando…"))
                self._warn("warning", tr("Não desconecte nem mexa no controle") if controller else
                           tr("Não desconecte o dongle"), tr("A gravação leva alguns instantes."))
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
                    "Clique em Tentar de novo, sem desconectar o controle. Se ele não for mais encontrado, ponha-o de novo "
                    "no modo de atualização (M + B + X). Se ele não entrar, a gravação não pode ser refeita por aqui.")
                    if controller else tr(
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
    """Confirms, after the restart, what the device can tell about the firmware it runs."""

    def __init__(self, read, read_controller):
        super().__init__(read, read_controller, tr("Conferir"))
        self.text = StatusList()
        self.box.addWidget(self.text)
        self.box.addStretch()

    def initializePage(self):
        if self.target == CONTROLLER:
            self.set_title(tr("Conferir"), tr("O controle reinicia sozinho depois da gravação. Deixe o cabo conectado; se "
                                              "ele não aparecer em alguns segundos, ligue-o pelo botão HOME."))
            self.text.set(("busy", tr("Aguardando o controle pelo cabo…")))
        else:
            self.set_title(tr("Conferir"), tr("Desconecte o dongle e conecte-o de novo, sem segurar o botão. Depois ligue o "
                                              "controle."))
            self.text.set(("busy", tr("Aguardando o dongle…")))

    def _show(self, s):
        if self.target == CONTROLLER:
            return self._show_controller(s)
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

    def _show_controller(self, s):
        """E2 tells the version only: the same with or without a patch (t80b, 3.3). A patch is never called confirmed."""
        if not s.connected:
            self.text.set(("busy", tr("Aguardando o controle pelo cabo…")))
            return
        i = s.identity
        if i is None:
            lines = [("warning", tr("Controle conectado, mas a versão não foi confirmada."))]
        elif is_v70(i):
            lines = [("success", tr("V70 informada pelo firmware."))]
        else:
            lines = [("error", tr("O controle informa {version} ({name}), não a V70 gravada. Grave de novo.",
                                  version=f"V{i.version}", name=i.name))]
        image = self.wizard().image()
        if image.turbo_lock:
            lines.append(("info", tr("O bloqueio do atalho do turbo foi gravado, mas o controle não tem como informar isso. "
                                     "Para testar: com um botão sem turbo, segure M, toque no botão, solte-o e só depois "
                                     "solte o M. O botão deve continuar sem turbo.")))
        if mode := next((m for m in catalog.led_modes() if m.id == image.led), None):
            lines.append(("info", tr("O LED novo ({mode}) foi gravado, mas o controle não tem como informar isso. Confira "
                                     "pela cor e pelos avisos conforme a bateria descer.", mode=tr(mode.title))))
        self.text.set(*lines)


class Installer(QWizard):
    def __init__(self, parent=None, patch=False, settings=None, find=uboot.find_update_devices, read=dongle.read_status,
                 job_factory=ElevatedJob, read_controller=controller_status, target=DONGLE):
        super().__init__(parent)
        settings = settings or QSettings(str(data_dir() / "settings.ini"), QSettings.Format.IniFormat)
        self.target, self.patch, self.turbo_lock, self.led = target, False, False, None
        self.controller_v70 = False         # the controller by cable said V70, in this window
        self.setWindowTitle(tr("Instalar firmware"))
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnLastPage)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(760, 580)
        kind, self._buttons = QWizard.WizardButton, []
        for which, text, look in ((kind.BackButton, tr("Voltar"), "standard"), (kind.NextButton, tr("Avançar"), "primary"),
                                  (kind.CommitButton, tr("Gravar"), "primary"), (kind.FinishButton, tr("Concluir"), "primary"),
                                  (kind.CancelButton, tr("Fechar"), "quiet")):
            self._buttons.append(Button(text, kind=look))      # QWizard does not keep the Python object alive
            self.setButton(which, self._buttons[-1])
            self.setButtonText(which, text)
        self.setButtonLayout([kind.Stretch, kind.CancelButton, kind.BackButton, kind.NextButton, kind.CommitButton,
                              kind.FinishButton])
        self._steps = Steps([tr(name) for name in STEPS])
        self.setSideWidget(self._steps)
        for number, page in ((PAGE_START, StartPage(read, read_controller)), (PAGE_PREPARE, PreparePage(settings)),
                             (PAGE_CONNECT, ConnectPage(find, read_controller)), (PAGE_WRITE, WritePage(job_factory)),
                             (PAGE_VERIFY, VerifyPage(read, read_controller))):
            self.setPage(number, page)
        start = self.page(PAGE_START)
        start.device_choice.changed.connect(self.set_target)
        start.battery.toggled.connect(self.set_patch)
        start.turbo.toggled.connect(self.set_turbo_lock)
        start.led.changed.connect(self.set_led)
        self.set_target(target)
        self.set_patch(patch)
        self.currentIdChanged.connect(self._moved)
        self._fit(parent)
        QTimer.singleShot(0, start, lambda: start.device_choice.group.checkedButton().setFocus())

    def _fit(self, parent):
        """Tall enough for the first page without scrolling, if the screen has the room. Below that, the page scrolls."""
        screen = parent.screen() if parent else QGuiApplication.primaryScreen()
        room = screen.availableGeometry().height() - 80 if screen else HEIGHT
        self.resize(self.minimumWidth(), max(self.minimumHeight(), min(HEIGHT, room)))

    def image(self):
        if self.target == CONTROLLER:
            return catalog.controller_image(self.turbo_lock, self.led)
        return catalog.BATTERY_V2 if self.patch else catalog.ORIGINAL_V16

    def note_controller(self, identity):
        """What the controller by cable said it is. Another version, or another controller, undoes an earlier V70."""
        self.controller_v70 = is_v70(identity)
        if self.currentId() == PAGE_CONNECT:
            self.page(PAGE_CONNECT).noted()

    def set_target(self, target):
        """Dongle or controller. Each keeps its own patches while the window is open."""
        start = self.page(PAGE_START)
        if start.device_choice.value() != target:      # its signal comes back here
            start.device_choice.group.button(start.device_choice.values.index(target)).setChecked(True)
            return
        self.target = target
        start.set_target(target)

    def set_patch(self, on):
        """The battery patch of the dongle."""
        self.patch = bool(on)
        self.page(PAGE_START).battery.setChecked(self.patch)        # no signal if it already is
        self.page(PAGE_START).explain()

    def set_turbo_lock(self, on):
        """The turbo lock of the controller: M + button and M twice no longer change the turbo."""
        self.turbo_lock = bool(on)
        self.page(PAGE_START).turbo.setChecked(self.turbo_lock)
        self.page(PAGE_START).explain()

    def set_led(self, mode):
        """The LED of the controller by the battery level: None (as it is), or a catalog.LedMode id."""
        led = self.page(PAGE_START).led
        if mode not in led.values:
            raise ValueError(f"No LED mode {mode!r} in the catalog")
        self.led = mode
        if led.value() != mode:
            led.group.button(led.values.index(mode)).setChecked(True)
        self.page(PAGE_START).explain()

    def _moved(self, number):
        self._steps.set_current(number)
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
        self.page(PAGE_CONNECT)._stop_reading()
        for page in (PAGE_START, PAGE_VERIFY):
            self.page(page).stop()
        super().done(result)
