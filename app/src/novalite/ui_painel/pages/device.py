import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from novalite.device import a5, dongle
from novalite.i18n import tr
from novalite.ui.controls import Button, Page, Row, Status, Text
from novalite.ui.tokens import Size, Space

BUSY_MS = 400           # a dongle that is not there answers at once, and the click must still be noticed


def device_rows(s):
    """(name, value, tone) of each line."""
    if s is None or not s.connected:
        return []
    unknown = tr("Não informado")
    patch = {dongle.PATCHED: (tr("Instalado"), "success"), dongle.ORIGINAL: (tr("Não instalado (firmware original)"), "warning")}
    silent = s.identity is None and s.mode is None and s.patch == dongle.UNKNOWN       # the controller is off
    rows = [] if silent else [
        (tr("Firmware"), f"V{s.identity.version}" if s.identity else unknown, ""),
        (tr("Patch de bateria"), *patch.get(s.patch, (unknown, ""))),
        (tr("Modo USB"), unknown if s.mode is None else tr(a5.USB_MODES.get(s.mode, f"0x{s.mode:02X}")), "")]
    return rows + ([(tr("Identificação USB"), f"{s.vid:04X}:{s.pid:04X}", "")] if s.vid is not None else [])


def state(s):
    """What the dongle is doing, and what to do about it."""
    if s is None:
        return tr("Procurando o dongle…"), ""
    cable = tr("O controle está conectado pelo cabo.") if s.cable else ""     # then the dongle has no controller
    if not s.connected:
        if s.bluetooth:
            return tr("Dongle não conectado"), tr("O controle está conectado por Bluetooth.")
        return tr("Dongle não conectado"), cable or tr("Conecte o dongle USB ao computador.")
    return tr("Dongle conectado"), "" if s.identity else cable or tr("Ligue o controle para ler os dados do dongle.")


class Fact(Row):
    def __init__(self, name, value, tone=""):
        super().__init__(name)
        self.title.setProperty("tone", "2")
        self.title.setFixedWidth(176)
        self.setMinimumHeight(44)
        row = self.layout()
        row.setStretch(0, 0)
        status = Status(tone, value)
        status.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(status, 1)


class DevicePage(Page):
    def __init__(self, refresh, open_installer):
        super().__init__(tr("Dongle"), Size.MEASURE)
        self._rows, self._pending, self._started, self._poll = None, False, 0.0, refresh
        self.updated = Text("", "caption", 3, wrap=False)
        self.refresh = Button(tr("Atualizar"), self._refresh, "refresh")
        self.header.addWidget(self.updated)
        self.header.addSpacing(Space.XS)
        self.header.addWidget(self.refresh)

        row = QHBoxLayout()
        row.setSpacing(Space.L)
        column = QVBoxLayout()
        column.setSpacing(2)
        self.state, self.hint = Text("", "subtitle"), Text("", tone=2)
        column.addWidget(self.state)
        column.addWidget(self.hint)
        column.addWidget(Text(tr("Instale o firmware oficial, com ou sem o patch de bateria."), tone=2))
        row.addLayout(column, 1)
        row.addWidget(Button(tr("Instalar firmware"), open_installer, "usb", "primary"), 0, Qt.AlignmentFlag.AlignTop)
        self.box.addLayout(row)
        self.box.addSpacing(Space.L)
        facts = QWidget()
        self.facts = QVBoxLayout(facts)
        self.facts.setContentsMargins(0, 0, 0, 0)
        self.facts.setSpacing(0)
        self.box.addWidget(facts)

        self.box.addStretch()
        self.set_status(None)

    def _refresh(self):
        self._pending, self._started = True, time.monotonic()
        self.refresh.set_busy(True)
        self._poll()

    def set_status(self, status):
        """None: not known yet."""
        if status is not None:
            self.updated.setText(tr("Lido às {time}", time=time.strftime("%H:%M:%S")))
        if self._pending:
            self._pending = False
            left = BUSY_MS - (time.monotonic() - self._started) * 1000
            QTimer.singleShot(max(0, int(left)), self, lambda: self.refresh.set_busy(False))
        title, hint = state(status)
        self.state.setText(title)
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        rows = device_rows(status)
        if rows == self._rows:
            return
        self._rows = rows
        while item := self.facts.takeAt(0):
            item.widget().deleteLater()
        for line in rows:
            self.facts.addWidget(Fact(*line))
