"""The controller's settings by cable, in the Controller page: dead zones of the sticks and triggers, turbo of each button.

The profile is read once when the cable appears (the copy "read", which Undo goes back to). Each change is written whole
(D7), read again and compared. Saving (0E) is a separate action. Everything that talks to the controller runs in a thread of
its own, one job at a time; a job that ends after the cable left is ignored.
"""
import logging

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from novalite.device import dongle, hid, profile
from novalite.device.profile import Deadzone
from novalite.i18n import tr
from novalite.log import failures
from novalite.ui.controls import Button, CheckBox, Row, Rule, SpinBox, Status, Text
from novalite.ui.tokens import Size, Space

events = logging.getLogger(__name__)

READ, APPLY, UNDO, SAVE = "read", "apply", "undo", "save"
# How a job ended, for the line beside its action.
READ_FAILED, APPLIED, UNDONE, MISMATCH, NO_ANSWER, SAVED, SAVE_FAILED = (
    "read_failed", "applied", "undone", "mismatch", "no_answer", "saved", "save_failed")
WHAT = {READ: "Reading the controller profile", APPLY: "Writing the controller profile",
        UNDO: "Writing the controller profile", SAVE: "Saving the controller profile"}
STICKS = ("left", "right")
TRIGGERS = ("lt", "rt")
TURBO_COLUMN = 64       # the widest name, "LB", and its box


def open_controller():
    """The controller's vendor interface by cable, opened. It was already told from the dongle by the panel's reading."""
    info = dongle.find_controller()
    if info is None:
        raise profile.SessionError("The controller by cable is gone")
    return hid.HidDevice(info.path)


class _Worker(QObject):
    """Runs in its own thread. Each job opens the controller, does its part and closes it."""
    finished = Signal(int, str, object)

    def __init__(self, open_):
        super().__init__()
        self.open_ = open_

    @Slot(int, str, object)
    def run(self, generation, job, wanted):
        try:
            with (self.open_ or open_controller)() as device:      # looked up now, so the tests can replace it
                result = self._write(device, wanted) if job in (APPLY, UNDO) else \
                    profile.persist(device) if job == SAVE else profile.read(device)
        except Exception as e:      # the thread must go on; the page tells what failed
            failures.failed(WHAT[job])
            result = e
        else:
            failures.worked(WHAT[job])
        self.finished.emit(generation, job, result)

    @staticmethod
    def _write(device, wanted):
        """(what the controller has afterwards, or None if it did not say; the write's error, or None)."""
        error = None
        try:
            profile.write(device, wanted)
        except OSError as e:
            error = e
        try:
            back = profile.read(device)
        except (OSError, ValueError):
            if error is None:
                raise
            back = None
        if error is not None and back != wanted:
            events.warning("Writing the controller profile failed: %s", error)
        return back, error


class Adjuster(QObject):
    """What the panel knows of the controller's profile while it is by cable. Survives the page being built again."""
    changed = Signal()
    _run = Signal(int, str, object)

    def __init__(self, open_=None):
        """open_: opens the controller, as open_controller does."""
        super().__init__()
        self.cable, self.busy = False, None
        self.read_copy = self.current = self.saved = None       # Profiles: as read first, as it is now, as last saved
        self.message = None             # (job, tone, outcome) of the last job
        self._generation, self._sent = 0, None
        self.thread = QThread()
        self.thread.setObjectName("Controller profile")
        self.worker = _Worker(open_)
        self.worker.moveToThread(self.thread)
        self._run.connect(self.worker.run, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    def set_cable(self, on):
        """Reads the profile once when the cable appears; forgets everything when it leaves."""
        if on == self.cable:
            return
        self.cable = on
        self._generation += 1
        self.busy = self.read_copy = self.current = self.saved = self.message = None
        if on:
            self._start(READ)
        else:
            self.changed.emit()

    def retry(self):
        """Reads again after a reading that failed. Never on its own."""
        if self.cable and self.current is None and not self.busy:
            self._start(READ)

    def apply(self, wanted):
        if self._ready() and wanted != self.current:
            self._start(APPLY, wanted)

    def undo(self):
        """Back to the copy read when the cable appeared."""
        if self._ready() and self.current != self.read_copy:
            self._start(UNDO, self.read_copy)

    def save(self):
        if self._ready():
            self._start(SAVE)

    def _ready(self):
        return self.cable and self.current is not None and not self.busy

    def _start(self, job, wanted=None):
        self.busy, self.message = job, None
        self._sent = wanted
        self._run.emit(self._generation, job, wanted)
        self.changed.emit()

    @Slot(int, str, object)
    def _finished(self, generation, job, result):
        if generation != self._generation:      # the cable left meanwhile
            return
        self.busy = None
        if job == READ:
            if isinstance(result, Exception):
                self.message = (READ, "error", READ_FAILED)
            else:
                self.read_copy = self.current = self.saved = result
                events.info("Controller profile read (%s)", describe(result))
        elif job == SAVE:
            if isinstance(result, Exception):
                self.message = (SAVE, "error", SAVE_FAILED)
            else:
                self.saved = self.current
                self.message = (SAVE, "success", SAVED)
                events.info("Controller profile saved")
        else:
            back, _error = (None, result) if isinstance(result, Exception) else result
            if back is not None:
                self.current = back
            if back is None:
                outcome = NO_ANSWER
            elif back != self._sent:
                outcome = MISMATCH
                events.warning("The controller profile read back is not the one written (%s)", describe(back))
            else:
                outcome = APPLIED if job == APPLY else UNDONE
                events.info("Controller profile %s (%s)", "applied" if job == APPLY else "undone", describe(back))
            self.message = (job, "success" if outcome in (APPLIED, UNDONE) else "error", outcome)
        self.changed.emit()

    def close(self):
        """Waits for the job in progress: a write is never left halfway."""
        if self.thread.isRunning():
            self.thread.quit()
            self.thread.wait()


def describe(p):
    """The fields the app changes, for the log."""
    return (f"left {p.left.inner}/{p.left.outer}, right {p.right.inner}/{p.right.outer}, "
            f"LT {p.lt.inner}/{p.lt.outer}, RT {p.rt.inner}/{p.rt.outer}, "
            f"turbo {','.join(b for b in profile.TURBO_BUTTONS if b in p.turbo) or 'none'}")


def _percent():
    box = SpinBox()
    box.setRange(0, 99)
    box.setSuffix("%")
    box.setFixedWidth(80)
    return box


class AdjustSection(QWidget):
    """The controls. They show what the controller has now; Apply sends what they show."""

    def __init__(self, adjuster):
        super().__init__()
        self.adjuster = adjuster
        self.setMaximumWidth(Size.MEASURE)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(Rule())
        column.addSpacing(Space.L)
        column.addWidget(Text(tr("Ajustes do controle"), "strong"))
        column.addSpacing(Space.XS)
        self.absent = Text(tr("Os ajustes aparecem com o controle ligado ao PC por um cabo de dados."), tone=2)
        column.addWidget(self.absent)

        self.reading = QWidget()
        row = QHBoxLayout(self.reading)
        row.setContentsMargins(0, Space.XS, 0, 0)
        row.setSpacing(Space.M)
        self.read_status = Status()
        self.retry = Button(tr("Tentar de novo"), adjuster.retry, "refresh")
        row.addWidget(self.read_status, 1)
        row.addWidget(self.retry, 0, Qt.AlignmentFlag.AlignTop)
        column.addWidget(self.reading)

        self.editor = QWidget()
        self._shown = {}                # the dead zones as the controls first showed them
        column.addWidget(self.editor)
        self._build_editor()
        self._show()
        adjuster.changed.connect(self._show)

    def _build_editor(self):
        column = QVBoxLayout(self.editor)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.zones = {}                 # sticks and triggers: (inner, outer) boxes
        column.addSpacing(Space.S)
        column.addWidget(Text(tr("Analógicos")))
        column.addSpacing(2)
        column.addWidget(Text(tr("Zona morta: até a interna, o movimento do analógico é ignorado; com a externa, ele chega "
                                 "ao máximo antes da borda."), "caption", 2))
        for stick, name in zip(STICKS, (tr("Analógico esquerdo"), tr("Analógico direito"))):
            column.addWidget(self._zone(stick, name))
        column.addSpacing(Space.M)
        column.addWidget(Text(tr("Gatilhos")))
        column.addSpacing(2)
        column.addWidget(Text(tr("Até a interna, o gatilho não reage; com a externa, ele chega ao máximo antes do fim do "
                                 "curso."), "caption", 2))
        for trigger, name in zip(TRIGGERS, ("LT", "RT")):          # as printed on the controller and in the tester
            column.addWidget(self._zone(trigger, name))

        grid = QWidget()
        grid.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)     # the text beside it keeps its room
        buttons = QGridLayout(grid)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setHorizontalSpacing(Space.M)
        buttons.setVerticalSpacing(Space.S)
        for i in range(4):
            buttons.setColumnMinimumWidth(i, TURBO_COLUMN)
        self.turbo = {}
        for i, name in enumerate(profile.TURBO_BUTTONS):
            box = CheckBox(name)
            box.setFixedWidth(TURBO_COLUMN)
            box.setAccessibleName(tr("Turbo no {button}", button=name))
            box.toggled.connect(self._edited)
            buttons.addWidget(box, i // 4, i % 4)
            self.turbo[name] = box
        # Above the boxes, not beside them: in a Row, a long translation of the text would be cut.
        column.addSpacing(Space.M)
        column.addWidget(Text(tr("Turbo")))
        column.addSpacing(2)
        column.addWidget(Text(tr("No firmware oficial, o atalho M + botão também liga e desliga o turbo."), "caption", 2))
        column.addSpacing(Space.S)
        column.addWidget(grid, 0, Qt.AlignmentFlag.AlignLeft)
        column.addSpacing(Space.M)
        column.addWidget(Rule())

        column.addSpacing(Space.L)
        row = QHBoxLayout()
        row.setSpacing(Space.S)
        self.apply_button = Button(tr("Aplicar"), self._apply, "check", "primary")
        self.undo_button = Button(tr("Desfazer"), self._undo, "history")
        row.addWidget(self.apply_button)
        row.addWidget(self.undo_button)
        row.addStretch()
        column.addLayout(row)
        column.addSpacing(Space.S)
        self.edit_status = Status()
        column.addWidget(self.edit_status)
        column.addWidget(Text(tr("Aplicar muda o controle na hora: teste os analógicos e os gatilhos acima. Desfazer "
                                 "volta ao que ele tinha quando o cabo foi ligado. Segurar HOME + START no controle volta "
                                 "aos ajustes de fábrica."), "caption", 2))
        column.addSpacing(Space.S)
        self.save_button = Button(tr("Salvar"), self.adjuster.save, "save")
        column.addWidget(Row(tr("Salvar no controle"), self.save_button,
                             tr("Sem salvar, o controle pode voltar ao que era quando desligar, ou guardar a mudança mesmo "
                                "assim.")))
        column.addSpacing(Space.S)
        self.save_status = Status()
        column.addWidget(self.save_status)

    def _zone(self, analog, name):
        """The row of one stick or trigger, with its two boxes kept in self.zones."""
        inner, outer = _percent(), _percent()
        inner.setAccessibleName(tr("{stick}: zona morta interna", stick=name))
        outer.setAccessibleName(tr("{stick}: zona morta externa", stick=name))
        for box, other in ((inner, outer), (outer, inner)):     # inner + outer stays below 100
            box.valueChanged.connect(lambda v, other=other: other.setMaximum(99 - v))
            box.valueChanged.connect(self._edited)
        fields = QWidget()
        row = QHBoxLayout(fields)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(Space.S)
        row.addWidget(Text(tr("Interna"), tone=2, wrap=False))
        row.addWidget(inner)
        row.addSpacing(Space.M)
        row.addWidget(Text(tr("Externa"), tone=2, wrap=False))
        row.addWidget(outer)
        self.zones[analog] = (inner, outer)
        return Row(name, fields)

    def wanted(self):
        """The profile the controls show, or None before the first reading."""
        current = self.adjuster.current
        if current is None:
            return None
        # Only what differs: a value the controller has outside the app's limits is not sent back unless it was changed.
        zones = {analog: Deadzone(inner.value(), outer.value()) for analog, (inner, outer) in self.zones.items()}
        zones = {analog: zone for analog, zone in zones.items() if zone != self._shown.get(analog)}
        turbo = {name: box.isChecked() for name, box in self.turbo.items() if box.isChecked() != (name in current.turbo)}
        return current.with_changes(**zones, turbo=turbo) if zones or turbo else current

    def _fill(self, p):
        """The controls show `p`."""
        for analog, (inner, outer) in self.zones.items():
            zone = p.deadzone(analog)
            first = min(zone.inner, 99)                 # inside the app's limits, if the controller's are not
            second = min(zone.outer, 99 - first)
            self._shown[analog] = Deadzone(first, second)
            for box, value, other in ((inner, first, second), (outer, second, first)):
                box.blockSignals(True)
                box.setMaximum(99 - other)
                box.setValue(value)
                box.blockSignals(False)
        for name, box in self.turbo.items():
            box.blockSignals(True)
            box.setChecked(name in p.turbo)
            box.blockSignals(False)
            box.update()

    def _apply(self):
        self.adjuster.apply(self.wanted())

    def _undo(self):
        """Back to the copy read. When the controller still has it, only the controls go back."""
        if self.adjuster.current == self.adjuster.read_copy:
            self._fill(self.adjuster.current)
            self.edit_status.clear()
            self._edited()
        else:
            self.adjuster.undo()

    def _show(self):
        a = self.adjuster
        self.absent.setVisible(not a.cable)
        self.reading.setVisible(a.cable and a.current is None)
        self.editor.setVisible(a.cable and a.current is not None)
        job, tone, outcome = a.message or (None, "", None)
        if a.busy == READ:
            self.read_status.set("busy", tr("Lendo os ajustes do controle…"))
        else:
            self.read_status.set(tone, tr("Não foi possível ler os ajustes do controle.") if outcome == READ_FAILED else "")
        self.retry.setVisible(outcome == READ_FAILED and not a.busy)
        if a.current is not None and not a.busy:
            self._fill(a.current)
        texts = {APPLIED: tr("Aplicado. Para guardar de vez, salve no controle."),
                 UNDONE: tr("O controle voltou ao que tinha quando o cabo foi ligado."),
                 MISMATCH: tr("O controle não ficou com o que foi enviado. Os valores abaixo são os que ele tem agora."),
                 NO_ANSWER: tr("O controle não respondeu. Confira o cabo e tente de novo."),
                 SAVED: tr("Salvo no controle."),
                 SAVE_FAILED: tr("O controle não confirmou. Confira o cabo e tente de novo.")}
        if a.busy in (APPLY, UNDO):
            self.edit_status.set("busy", tr("Enviando ao controle…"))
        else:
            self.edit_status.set(tone, texts[outcome]) if job in (APPLY, UNDO) else self.edit_status.clear()
        if a.busy == SAVE:
            self.save_status.set("busy", tr("Salvando…"))
        else:
            self.save_status.set(tone, texts[outcome]) if job == SAVE else self.save_status.clear()
        for button, job_ in ((self.apply_button, APPLY), (self.undo_button, UNDO), (self.save_button, SAVE)):
            button.set_turning(a.busy == job_)
        self._edited()

    def _edited(self, *_):
        """Which actions make sense now."""
        a = self.adjuster
        free = a.current is not None and not a.busy
        for boxes in self.zones.values():
            for box in boxes:
                box.setEnabled(free)
        for box in self.turbo.values():
            box.setEnabled(free)
        wanted = self.wanted() if a.current is not None else None
        self.apply_button.setEnabled(free and wanted != a.current)
        self.undo_button.setEnabled(free and (a.current != a.read_copy or wanted != a.current))
        self.save_button.setEnabled(free and wanted == a.current and a.current != a.saved)     # Apply comes first
