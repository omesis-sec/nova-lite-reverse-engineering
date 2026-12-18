"""The Firmware page: the dongle and the controller side by side, each with its version, its patches, the last writing of
this program on it and the button that opens the installer on it.

The dongle says its version and whether it has the battery patch to the panel's reading. The controller is asked only by
cable, and only its version (E2): once each time the cable appears, while this page is in sight (CableReading). No query
tells the controller's patches (t80b, 3.3): they come only from the records of this program's writings
(firmware/history.py), said as "written by this app", never as checked.
"""
import logging
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QBoxLayout, QVBoxLayout, QWidget

from novalite.device import a5, dongle
from novalite.firmware import catalog, history
from novalite.i18n import tr
from novalite.ui import theme
from novalite.ui.controls import Button, Page, Status, Text, painter
from novalite.ui.tokens import Size, Space
from novalite.ui_instalador.app import CONTROLLER_VERSION, ControllerStatus, controller_status, data_dir

events = logging.getLogger(__name__)

BUSY_MS = 400           # a dongle that is not there answers at once, and the click must still be noticed
SIDE_BY_SIDE = 600      # narrower pages put the controller below the dongle
DONGLE, CONTROLLER = catalog.DONGLE, catalog.CONTROLLER


def read_controller():
    """The controller by cable and its E2 (ui_instalador.app.controller_status). The tests replace it."""
    return controller_status()


def last_written(target):
    """What this program last wrote on `target` (history.last_written), in the installer's folder. The tests replace it."""
    return history.last_written(target, data_dir() / "gravacoes")


def date(when):
    return when.strftime(tr("%d/%m"))


# --- what each section says ----------------------------------------------------------------------------------------

def device_rows(s):
    """(name, value, tone) of each line about the dongle, from the panel's reading."""
    if s is None or not s.connected:
        return []
    unknown = tr("Não informado")
    patch = {dongle.PATCHED: (tr("Instalado"), "success"), dongle.ORIGINAL: (tr("Não instalado (firmware original)"), "warning")}
    silent = s.identity is None and s.mode is None and s.patch == dongle.UNKNOWN       # the controller is off
    rows = [] if silent else [
        (tr("Versão"), f"V{s.identity.version}" if s.identity else unknown, ""),
        (tr("Patch de bateria"), *patch.get(s.patch, (unknown, ""))),
        (tr("Modo USB"), unknown if s.mode is None else tr(a5.USB_MODES.get(s.mode, f"0x{s.mode:02X}")), "")]
    return rows + ([(tr("Identificação USB"), f"{s.vid:04X}:{s.pid:04X}", "")] if s.vid is not None else [])


def state(s):
    """(tone, what the dongle is doing, what to do about it)."""
    if s is None:
        return "busy", tr("Procurando o dongle…"), ""
    if not s.connected:
        return "", tr("Dongle não conectado"), "" if s.bluetooth or s.cable else tr("Conecte o dongle USB ao computador.")
    # By cable, the controller is not on the dongle: the controller's section says where it is.
    return "success", tr("Dongle conectado"), "" if s.identity or s.cable else \
        tr("Ligue o controle para ler os dados do dongle.")


def on_dongle(s):
    """Whether the controller is on and answering through the dongle (the opposite of app.controller_off)."""
    return bool(s and s.connected and not s.cable and not (
        s.battery is None and (s.patch != dongle.ORIGINAL or (s.vid, s.pid) == dongle.WAITING)))


def controller_state(s):
    """(tone, how the controller is connected, what to do to read its version)."""
    if s is None:
        return "busy", tr("Procurando o controle…"), ""
    if s.cable:
        return "success", tr("Controle conectado pelo cabo"), ""
    hint = tr("Para ler a versão, conecte o controle ao computador pelo cabo USB.")
    if s.bluetooth:
        return "success", tr("Controle conectado por Bluetooth"), hint
    if on_dongle(s):
        return "success", tr("Controle conectado pelo dongle"), hint
    return "", tr("Controle não conectado"), hint


def controller_rows(cable, reading, last):
    """(name, value, tone, note) of each line about the controller.

    cable: whether it is by cable now. reading: the window's CableReading. last: history.Written or None.
    The version comes from E2 by cable or, without it, from the record; the patches only from the record."""
    result = reading.result
    if cable and reading.asking:
        version = (tr("Lendo…"), "busy", "")
    elif cable and result is not None:
        version = (f"V{result.identity.version}", "", "") if result.identity else \
            (tr("Não informada"), "warning", tr("O controle não respondeu. Clique em Atualizar para perguntar de novo."))
    elif not cable and last and last.title:         # every image in the catalog and in history.PAST is a V70
        version = (f"V{CONTROLLER_VERSION}", "",
                   tr("Gravada por este app em {date}. Conecte o cabo para ler a versão do controle.", date=date(last.when)))
    else:
        version = (tr("Não lida"), "", "")
    if last is None:
        patches = (tr("Não informados"), "", tr("Este app ainda não gravou o controle neste computador. O controle não "
                                                 "informa os patches."))
    else:
        what = tr("Desconhecidos") if not last.title else \
            tr("Nenhum (firmware oficial)") if not last.turbo_lock and not last.led else tr(last.title)
        patches = (what, "", tr("Gravado por este app em {date}. O controle não informa os patches.", date=date(last.when)))
    return [(tr("Versão"), *version), (tr("Patches"), *patches)]


def written_row(last):
    """(name, value, tone, note) of the last writing of this program on a device (history.Written or None)."""
    name = tr("Última gravação por este app")
    if last is None:
        return name, tr("Nenhuma neste computador"), "", ""
    return (name, tr(last.title) if last.title else tr("Imagem desconhecida"), "",
            tr("Em {date}, às {time}.", date=date(last.when), time=last.when.strftime("%H:%M")))


# --- reading the controller by cable -------------------------------------------------------------------------------

class CableReading(QObject):
    """The controller's E2 by cable: asked once each time the cable appears, and only when the page asks for it (want),
    which it does only while it is in sight. Lives in the window, so a change of language does not ask again.

    Not at each of the panel's readings: the panel reads every 2 s, and the controller's version only changes with a
    writing, which takes the cable away (the controller restarts in the update mode). A reading that failed is asked
    again only by Refresh (retry)."""
    changed = Signal()
    _done = Signal(int, object)

    def __init__(self, read=None):
        super().__init__()
        self.cable, self.result, self.asking = False, None, False
        self._read, self._generation, self._asked = read, 0, False
        self._done.connect(self._finished, Qt.ConnectionType.QueuedConnection)

    def set_cable(self, on):
        """Forgets the version when the cable leaves; nothing is asked here."""
        if on == self.cable:
            return
        self.cable = on
        self._generation += 1
        self.result, self.asking, self._asked = None, False, False
        self.changed.emit()

    def want(self):
        """Asks the version if the cable is there and it was not asked since it appeared."""
        if self.cable and not self._asked:
            self._ask()

    def retry(self):
        """Asks again after an E2 without an answer. Never on its own."""
        if self.cable and not self.asking and self.result is not None and self.result.identity is None:
            self._ask()

    def _ask(self):
        self._asked, self.asking = True, True
        generation, read = self._generation, self._read or read_controller

        def work():
            try:
                found = read()
            except Exception:       # the controller left, or it did not answer: the version is not known
                found = None
            try:
                self._done.emit(generation, found)
            except RuntimeError:    # the window was closed meanwhile
                pass
        threading.Thread(target=work, name="Controller version", daemon=True).start()
        self.changed.emit()

    def _finished(self, generation, found):
        if generation != self._generation:      # the cable left meanwhile
            return
        self.asking = False
        # None, or not connected: it left the USB between the panel's reading and this one. Either way, no version.
        self.result = found if found is not None and found.connected else ControllerStatus(True)
        if self.result.identity:
            events.info("Controller by cable says V%s", self.result.identity.version)
        else:
            events.info("Controller by cable did not say its version")
        self.changed.emit()


# --- the page ------------------------------------------------------------------------------------------------------

class Fact(QWidget):
    """A name above its value, with a note below. A line separates it from the next."""

    def __init__(self, name, value, tone="", note=""):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, Space.S, 0, Space.S)
        column.setSpacing(2)
        self.name = Text(name, "caption", 2)
        self.value = Status(tone, value)
        self.value.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.note = Text(note, "caption", 2)
        for widget in (self.name, self.value, self.note):
            column.addWidget(widget)
        self.note.setVisible(bool(note))

    def paintEvent(self, _):
        with painter(self) as p:
            p.fillRect(0, self.height() - 1, self.width(), 1, QColor(theme.colors().line))


class Section(QWidget):
    """One device: its name, how it is connected, its facts and the button that installs its firmware."""

    def __init__(self, title, about, install):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addWidget(Text(title, "subtitle"))
        column.addSpacing(Space.XS)
        self.state, self.hint = Status(keep=True), Text("", tone=2)
        column.addWidget(self.state)
        column.addWidget(self.hint)
        column.addSpacing(Space.M)
        facts = QWidget()
        self.facts = QVBoxLayout(facts)
        self.facts.setContentsMargins(0, 0, 0, 0)
        self.facts.setSpacing(0)
        column.addWidget(facts)
        column.addSpacing(Space.L)
        column.addWidget(Text(about, "caption", 2))
        column.addSpacing(Space.S)
        self.install = Button(tr("Instalar firmware"), install, "usb")
        column.addWidget(self.install, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch()
        self._rows = None

    def show_state(self, tone, title, hint):
        self.state.set(tone, title)
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))

    def show_rows(self, rows):
        if rows == self._rows:
            return
        self._rows = rows
        while item := self.facts.takeAt(0):
            item.widget().deleteLater()
        for line in rows:
            self.facts.addWidget(Fact(*line))


class FirmwarePage(Page):
    def __init__(self, refresh, open_installer, reading=None):
        """refresh: reads the dongle again. open_installer(target=…): the installer on that device. reading: the window's
        CableReading."""
        super().__init__(tr("Firmware"), Size.MEASURE)
        self.reading = reading or CableReading()
        self.status, self.last = None, {DONGLE: None, CONTROLLER: None}
        self._pending, self._started, self._poll = False, 0.0, refresh
        self.updated = Text("", "caption", 3, wrap=False)
        self.refresh = Button(tr("Atualizar"), self._refresh, "refresh")
        self.header.addWidget(self.updated)
        self.header.addSpacing(Space.XS)
        self.header.addWidget(self.refresh)

        self.dongle = Section(tr("Dongle"), tr("Firmware oficial V16, com ou sem o patch de bateria."),
                              lambda: open_installer(target=DONGLE))
        self.controller = Section(tr("Controle"), tr("Firmware oficial V70, com ou sem os patches do turbo e do LED."),
                                  lambda: open_installer(target=CONTROLLER))
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(Space.XXL)
        self.columns.addWidget(self.dongle, 1)
        self.columns.addWidget(self.controller, 1)
        self.box.addLayout(self.columns)
        self.box.addStretch()
        self.reading.changed.connect(self._show_controller)
        self.load_history()
        self.set_status(None)

    def load_history(self):
        """The last writing on each device, from the records. Again when the page comes into sight and after the installer."""
        self.last = {target: last_written(target) for target in (DONGLE, CONTROLLER)}
        self._show_dongle()
        self._show_controller()

    def _refresh(self):
        self._pending, self._started = True, time.monotonic()
        self.refresh.set_busy(True)
        self.load_history()
        self.reading.retry()
        self._poll()

    def set_status(self, status):
        """None: not known yet."""
        self.status = status
        if status is not None:
            self.updated.setText(tr("Lido às {time}", time=time.strftime("%H:%M:%S")))
        if self._pending:
            self._pending = False
            left = BUSY_MS - (time.monotonic() - self._started) * 1000
            QTimer.singleShot(max(0, int(left)), self, lambda: self.refresh.set_busy(False))
        if status is not None:          # not known yet (also a page built again) says nothing of the cable
            self.reading.set_cable(status.cable)
        if self.isVisible():
            self.reading.want()
        self._show_dongle()
        self._show_controller()

    def _show_dongle(self):
        self.dongle.show_state(*state(self.status))
        self.dongle.show_rows([(*row, "") for row in device_rows(self.status)] + [written_row(self.last[DONGLE])])

    def _show_controller(self):
        s = self.status
        self.controller.show_state(*controller_state(s))
        self.controller.show_rows(controller_rows(bool(s and s.cable), self.reading, self.last[CONTROLLER]))

    def showEvent(self, event):
        super().showEvent(event)
        self.load_history()
        self.reading.want()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = self.viewport().width() - 2 * Space.XXL >= SIDE_BY_SIDE
        direction = QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        if self.columns.direction() != direction:
            self.columns.setDirection(direction)
            self.columns.setSpacing(Space.XXL if wide else Space.XL)
