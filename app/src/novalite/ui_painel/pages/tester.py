from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QSlider, QVBoxLayout, QWidget

from novalite.device.pads import Pads
from novalite.i18n import tr
from novalite.ui.controls import Button, ComboBox, Page, Row, Rule, Switch, Text
from novalite.ui.tokens import Space

from ..circularity import Trace
from .adjust import AdjustSection
from .pad import ButtonGrid, PadDrawing, StickDial

FRAME_MS, SCAN_MS, RUMBLE_MS = 16, 1000, 1000
SIDE_BY_SIDE = 720      # narrower pages show the drawing above the values


class Fact(QWidget):
    """A name and, below it, its value."""

    def __init__(self, name):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.value = Text("–", "value", wrap=False)
        column.addWidget(Text(name, "caption", 2, wrap=False))
        column.addWidget(self.value)


class Columns(QWidget):
    """The values and the drawing: side by side or, without the room, one above the other."""

    def __init__(self, values, drawing):
        super().__init__()
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(Space.XXL)
        self.row.addWidget(values, 4)
        self.row.addWidget(drawing, 3)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = event.size().width() >= SIDE_BY_SIDE
        self.row.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.BottomToTop)
        self.row.setSpacing(Space.XXL if wide else Space.L)


class TesterPage(Page):
    """Reads the controller only while visible. Whatever happens, vibration is turned off again. Below the test, the
    controller's settings by cable (`adjuster`, an adjust.Adjuster)."""

    def __init__(self, api=None, adjuster=None):
        super().__init__(tr("Controle"))
        self.api, self.active, self._rumbling, self._dongle = api or Pads(), False, None, False
        self.slots = ComboBox()
        self.slots.setAccessibleName(tr("Controle"))
        self.slots.setMinimumWidth(140)
        self.slots.currentIndexChanged.connect(self._slot_changed)
        self.header.addWidget(self.slots)

        values = QWidget()
        column = QVBoxLayout(values)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.hint = Text("", tone=2)
        column.addWidget(self.hint)
        column.addSpacing(Space.XL)
        self.facts = [Fact(name) for name in (tr("Posição"), tr("Conectado"), tr("Padrão"), tr("Vibração"), tr("Eventos"))]
        row = QHBoxLayout()
        row.setSpacing(Space.XL)
        for fact in self.facts:
            row.addWidget(fact)
        row.addStretch()
        column.addLayout(row)
        column.addSpacing(Space.XL)
        self.grid = ButtonGrid()
        column.addWidget(self.grid)
        column.addSpacing(Space.XL)
        self.dials = [StickDial(tr("Analógico esquerdo"), "left", "l3"), StickDial(tr("Analógico direito"), "right", "r3")]
        row = QHBoxLayout()
        row.setSpacing(Space.L)
        for dial in self.dials:
            row.addWidget(dial, 1)
        column.addLayout(row)
        column.addSpacing(Space.XL)
        column.addWidget(Rule())
        self.circularity = Switch(tr("Testar circularidade"))
        self.circularity.toggled.connect(self._restart_circularity)
        column.addWidget(Row(tr("Testar circularidade"), self.circularity,
                             tr("Gire cada analógico devagar, encostado na borda, até completar uma volta.")))
        column.addSpacing(Space.L)
        self._add_vibration(column)
        column.addStretch()

        self.drawing = PadDrawing()
        self.box.addWidget(Columns(values, self.drawing), 1)
        self.adjust = None
        if adjuster is not None:
            self.box.addSpacing(Space.XL)
            self.adjust = AdjustSection(adjuster)
            self.box.addWidget(self.adjust)

        self.frame = QTimer(self, interval=FRAME_MS)
        self.frame.timeout.connect(self._read)
        self.scan_timer = QTimer(self, interval=SCAN_MS)       # asking XInput about empty slots is slow
        self.scan_timer.timeout.connect(self.scan)
        self.rumble_timer = QTimer(self, interval=RUMBLE_MS, singleShot=True)
        self.rumble_timer.timeout.connect(self.stop_vibration)
        self.scan()

    def _add_vibration(self, column):
        self.intensity = QSlider(Qt.Orientation.Horizontal)
        self.intensity.setRange(10, 100)
        self.intensity.setValue(60)
        self.intensity.setAccessibleName(tr("Força da vibração"))
        self.intensity.setMaximumWidth(200)
        force = Text("60%", "strong", wrap=False)
        force.setFixedWidth(40)
        self.intensity.valueChanged.connect(lambda v: force.setText(f"{v}%"))
        row = QHBoxLayout()
        row.setSpacing(Space.S)
        row.addWidget(Text(tr("Vibração"), "strong", wrap=False))
        row.addStretch(1)
        row.addWidget(Text(tr("Força"), tone=2, wrap=False))
        row.addWidget(self.intensity, 2)
        row.addWidget(force)
        column.addLayout(row)
        column.addSpacing(Space.S)
        self.buttons = [Button(label, lambda a=left, b=right: self.vibrate(a, b)) for label, left, right in
                        ((tr("Motor esquerdo"), 1, 0), (tr("Motor direito"), 0, 1), (tr("Os dois"), 1, 1))]
        row = QHBoxLayout()
        row.setSpacing(Space.S)
        for b in self.buttons:
            row.addWidget(b)
        row.addStretch()
        column.addLayout(row)

    def set_dongle(self, connected):
        """With the dongle there, an only controller is the Nova Lite."""
        if connected != self._dongle:
            self._dongle = connected
            self._describe()

    def set_active(self, active):
        self.active = active
        if active:
            self.scan()
            self.scan_timer.start()
            self.frame.start()
        else:
            self.scan_timer.stop()
            self.frame.stop()
            self.stop_vibration()
            self.api.release()

    def scan(self):
        slots = self.api.connected_slots() if self.active else []
        if slots != [self.slots.itemData(i) for i in range(self.slots.count())]:
            chosen = self.slots.currentData()
            self.stop_vibration()
            self.slots.blockSignals(True)
            self.slots.clear()
            for slot in slots:
                place = self.api.describe(slot)[1]
                self.slots.addItem(tr("Controle {number}", number=place) if place.isdigit() else place, slot)
            self.slots.setCurrentIndex(max(0, self.slots.findData(chosen)) if slots else -1)
            self.slots.blockSignals(False)
            if self.slots.currentData() != chosen:
                self._restart_circularity()
        self.slots.setVisible(len(slots) > 1)
        self._describe()
        self._read()

    def _slot_changed(self, *_):
        self.stop_vibration()
        self._restart_circularity()
        self._describe()

    def _restart_circularity(self, *_):
        """Each time it is turned on, and for another controller, the contour starts again."""
        for dial in self.dials:
            dial.trace = Trace() if self.circularity.isChecked() else None
            dial.update()

    def _describe(self):
        slot = self.slots.currentData()
        found = slot is not None
        name, place, standard = self.api.describe(slot) if found else ("", "", "")
        vibrates = found and self.api.has_vibration(slot)
        for b in self.buttons:
            b.setEnabled(vibrates)
        if not name and self._dongle and standard == "XInput" and self.slots.count() == 1:
            name = "GameSir Nova Lite"
        self.heading.setText((name or tr("Controle {number}", number=standard)) if found else tr("Nenhum controle encontrado"))
        self.hint.setText(tr("Aperte os botões e mova os analógicos para testar.") if found else
                          tr("Ligue o controle no modo XInput ou por Bluetooth para testar."))
        shown = (place, tr("Sim"), standard, tr("Sim") if vibrates else tr("Não")) if found else "––––"
        for fact, value in zip(self.facts, shown):
            fact.value.setText(value)

    def _read(self):
        slot = self.slots.currentData()
        state = self.api.get_state(slot) if self.active and slot is not None else None
        if state is None:
            self.stop_vibration()
        if state != self.drawing.state:
            self.facts[-1].value.setText(f"{state.packet}" if state else "–")
            for dial in self.dials:
                if state and dial.trace is not None:
                    dial.trace.add(*getattr(state, dial.side))
            for view in (self.drawing, self.grid, *self.dials):
                view.state = state
                view.update()

    def _show_rumble(self, left, right):
        self.drawing.rumble = (left, right)
        self.drawing.update()

    def vibrate(self, left, right):
        slot = self.slots.currentData()
        if self.active and slot is not None:
            self.stop_vibration()
            self._rumbling = slot
            force = self.intensity.value() / 100
            self.api.vibrate(slot, left * force, right * force)
            self.rumble_timer.start()
            self._show_rumble(left, right)

    def stop_vibration(self, *_):
        if self._rumbling is not None:
            slot, self._rumbling = self._rumbling, None
            self.rumble_timer.stop()
            self.api.vibrate(slot, 0, 0)
            self._show_rumble(0, 0)
