"""The controls both programs are made of."""
from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QStyle, QStyleOptionSpinBox,
                               QVBoxLayout, QWidget)

from . import icons, theme
from .tokens import Motion, Radius, Size, Space

_KEYBOARD = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
# tone: (icon, color token, background token)
TONES = {
    "success": ("success", "charge", "charge_quiet"), "info": ("info", "ink_2", "inset"),
    "warning": ("warning", "caution", "caution_quiet"), "error": ("error", "danger", "danger_quiet"),
}


# --- painting ----------------------------------------------------------------------------------------------------

def mix(a, b, amount):
    a, b = QColor(a), QColor(b)
    return QColor.fromRgbF(*(x + (y - x) * amount for x, y in zip(a.getRgbF(), b.getRgbF())))


def alpha(color, amount):
    c = QColor(color)
    c.setAlphaF(amount)
    return c


def painter(widget):
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return p


def box(p, rect, radius, fill=None, edge=None, width=1.0):
    """A rounded box whose edge is inside `rect`."""
    half = width / 2 if edge else 0
    p.setPen(QPen(QColor(edge), width) if edge else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(rect).adjusted(half, half, -half, -half), radius, radius)


def arc(p, rect, color, turn):
    p.setPen(QPen(QColor(color), max(1.5, rect.width() / 9), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    inner = QRectF(rect).adjusted(1.5, 1.5, -1.5, -1.5)
    p.drawArc(inner, int(-turn * 360 * 16), -270 * 16)


class Fade(QVariantAnimation):
    """A number that moves to a target; `on_change` runs on each step."""

    def __init__(self, parent, on_change, ms=Motion.FAST, value=0.0):
        super().__init__(parent)
        self.ms, self.value_ = ms, float(value)
        self.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.valueChanged.connect(lambda v: (setattr(self, "value_", v), on_change()))
        self._on_change = on_change

    def to(self, target, animate=True):
        self.stop()
        ms = theme.duration(self.ms) if animate else 0
        if not ms or self.value_ == target:
            self.value_ = float(target)
            self._on_change()
            return
        self.setDuration(ms)
        self.setStartValue(self.value_)
        self.setEndValue(float(target))
        self.start()


class Turning:
    """Mixin for what spins while something is in progress. The timer only runs while it can be seen."""

    def _init_turning(self):
        self._turn, self._turning = 0.0, False
        self._turn_timer = QTimer(self, interval=33)
        self._turn_timer.timeout.connect(self._step)

    def _step(self):
        if not self.window().isMinimized():
            self._turn = (self._turn + 0.04) % 1
            self.update()

    def set_turning(self, on):
        self._turning = on
        if on and self.isVisible():
            self._turn_timer.start()
        else:
            self._turn_timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._turning:
            self._turn_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._turn_timer.stop()


class KeyboardFocus:
    """Mixin: `ring` is true only when the focus came from the keyboard, as in the Windows controls."""
    ring = False

    def focusInEvent(self, event):
        self.ring = event.reason() in _KEYBOARD
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.ring = False
        super().focusOutEvent(event)


# --- text --------------------------------------------------------------------------------------------------------

class Text(QLabel):
    def __init__(self, value="", style="body", tone=1, wrap=True):
        super().__init__(value)
        self.setFont(theme.font(style))
        self.setWordWrap(wrap)
        if tone != 1:
            self.setProperty("tone", str(tone))
        self.setTextFormat(Qt.TextFormat.PlainText)


# --- buttons -----------------------------------------------------------------------------------------------------

class Button(Turning, KeyboardFocus, QPushButton):
    """`kind`: primary (one per screen), standard, quiet (no box until hovered), subtle (quiet, and dimmer) or danger."""

    def __init__(self, label="", action=None, icon=None, kind="standard"):
        super().__init__(label)
        self._init_turning()
        self.icon_name, self.kind, self.busy = icon, kind, False
        self.setFont(theme.font("body"))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._hover = Fade(self, self.update)
        if action:
            self.clicked.connect(lambda: action())

    def set_busy(self, busy):
        """Shows progress in place of the icon and ignores clicks meanwhile."""
        self.busy = busy
        self.setEnabled(not busy)
        self.set_turning(busy)

    def set_kind(self, kind):
        self.kind = kind
        self.update()

    def sizeHint(self):
        width = QFontMetrics(self.font()).horizontalAdvance(self.text()) + 28
        if self.icon_name:
            width += Size.ICON + Space.S - 2
        return QSize(max(width, 76), Size.CONTROL)

    minimumSizeHint = sizeHint

    def enterEvent(self, event):
        self._hover.to(1)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover.to(0)
        super().leaveEvent(event)

    def _colors(self):
        c, hover = theme.colors(), self._hover.value_
        off = not self.isEnabled() and not self.busy
        if self.kind == "primary":
            if off:
                return c.selected, None, c.ink_off
            fill = c.primary_press if self.isDown() else mix(c.primary, c.primary_hover, hover)
            return fill, None, c.on_primary
        text = c.ink_off if off else {"danger": c.danger, "subtle": mix(c.ink_2, c.ink, hover)}.get(self.kind, c.ink)
        if self.kind in ("quiet", "subtle"):
            return (c.selected if self.isDown() else alpha(c.selected, hover * 0.8)) if not off else None, None, text
        if off:
            return None, c.line, text
        return (c.control_press if self.isDown() else mix(c.control, c.control_hover, hover)), c.line_strong, text

    def paintEvent(self, _):
        fill, edge, ink = self._colors()
        with painter(self) as p:
            box(p, self.rect(), Radius.CONTROL, fill, edge)
            if self.isDown():
                p.setOpacity(0.82)
            width = QFontMetrics(self.font()).horizontalAdvance(self.text())
            mark = Size.ICON + Space.S - 2 if self.icon_name or self.busy else 0
            left = (self.width() - width - mark) / 2
            if mark:
                spot = QRectF(left, (self.height() - Size.ICON) / 2, Size.ICON, Size.ICON)
                if self.busy:
                    arc(p, spot, ink, self._turn)
                else:
                    icons.paint(p, self.icon_name, spot, ink)
            p.setFont(self.font())
            p.setPen(QColor(ink))
            p.drawText(QRectF(left + mark, 0, width + 2, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())
            if self.ring:
                p.setOpacity(1)
                box(p, self.rect(), Radius.CONTROL, None, theme.colors().charge, 2)


class _Segment(KeyboardFocus, QAbstractButton):
    def __init__(self, label):
        super().__init__()
        self.setText(label)
        self.setCheckable(True)
        self.setFont(theme.font("body"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self):
        return QSize(QFontMetrics(theme.font("strong")).horizontalAdvance(self.text()) + 26, Size.CONTROL - 6)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        c = theme.colors()
        with painter(self) as p:
            p.setFont(theme.font("strong" if self.isChecked() else "body"))
            p.setPen(QColor(c.ink if self.isChecked() or self.underMouse() else c.ink_2))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
            if self.ring:
                box(p, self.rect(), Radius.SMALL, None, c.charge, 2)


class Segmented(QFrame):
    """One choice out of a few, all visible."""
    changed = Signal(object)

    def __init__(self, name, options, value):
        super().__init__()
        self.setAccessibleName(name)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.group, self.values = QButtonGroup(self), []
        for i, (label, v) in enumerate(options):
            b = _Segment(label)
            b.setAccessibleName(f"{name}: {label}")
            b.setChecked(v == value)
            self.group.addButton(b, i)
            self.values.append(v)
            row.addWidget(b)
        self._at = Fade(self, self.update, Motion.NORMAL, self.group.checkedId())
        self.group.idToggled.connect(self._toggled)

    def _toggled(self, i, on):
        if on:
            self._at.to(i)
            self.changed.emit(self.values[i])

    def value(self):
        return self.values[self.group.checkedId()]

    def paintEvent(self, _):
        c, at = theme.colors(), self._at.value_
        low = min(int(at), len(self.values) - 1)
        a, b = (QRectF(self.group.button(min(i, len(self.values) - 1)).geometry()) for i in (low, low + 1))
        t = at - low
        thumb = QRectF(a.x() + (b.x() - a.x()) * t, a.y(), a.width() + (b.width() - a.width()) * t, a.height())
        with painter(self) as p:
            box(p, self.rect(), Radius.CONTROL + 1, c.inset)
            box(p, thumb, Radius.SMALL + 1, c.control, c.line_strong)


class Switch(KeyboardFocus, QCheckBox):
    """On or off, at once. The text beside it belongs to the row it is in."""

    def __init__(self, name, on=False):
        super().__init__()
        self.setAccessibleName(name)
        self.setChecked(on)
        self.setFixedSize(40, 24)
        self._at = Fade(self, self.update, Motion.NORMAL, on)
        self._hover = False
        self.toggled.connect(lambda v: self._at.to(v, self.isVisible()))

    def settle(self):
        """After a change made with the signals blocked."""
        self._at.to(self.isChecked())

    def hitButton(self, point):
        return self.rect().contains(point)

    def enterEvent(self, event):
        self._hover = True
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        super().leaveEvent(event)

    def paintEvent(self, _):
        c, at = theme.colors(), self._at.value_
        track = QRectF(0, 2, 40, 20)
        with painter(self) as p:
            if not self.isEnabled():
                p.setOpacity(0.45)
            edge = mix(c.ink_2 if self._hover else c.edge, c.charge, at)
            box(p, track, 10, mix(c.inset, c.charge, at), edge)
            r = (5.0 if at < 0.5 else 6.0) + (1.0 if self._hover else 0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(mix(edge, c.on_charge, at))
            p.drawEllipse(QPointF(10 + 20 * at, 12), r, r)
            if self.ring:
                box(p, QRectF(self.rect()), 12, None, c.ink, 2)


class _Choice(KeyboardFocus):
    """Mixin for check boxes and radio buttons with wrapped text. The whole widget is the target."""
    PAD, MARK = 0, 18
    description = ""

    def _init_choice(self):
        self.setFont(theme.font("body"))
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hitButton(self, point):
        return self.rect().contains(point)

    def hasHeightForWidth(self):
        return True

    def _text_rects(self, width):
        left = self.PAD + self.MARK + Space.M - 2
        room = max(40, width - left - self.PAD)
        wrap = int(Qt.TextFlag.TextWordWrap)
        title = QFontMetrics(theme.font("strong" if self.description else "body")).boundingRect(
            QRect(left, 0, room, 9999), wrap, self.text())
        title.moveTop(self.PAD + 1)
        title.setWidth(room)
        if not self.description:
            return title, None
        body = QFontMetrics(theme.font("body")).boundingRect(QRect(left, 0, room, 9999), wrap, self.description)
        body.moveTop(title.bottom() + 3)
        body.setWidth(room)
        return title, body

    def heightForWidth(self, width):
        title, body = self._text_rects(width)
        return max((body or title).bottom() + 2, self.PAD + self.MARK) + self.PAD

    def sizeHint(self):
        return QSize(320, self.heightForWidth(max(320, self.width())))

    def minimumSizeHint(self):
        return QSize(160, self.heightForWidth(max(160, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.updateGeometry()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _):
        c = theme.colors()
        title, body = self._text_rects(self.width())
        mark = QRectF(self.PAD, title.top() + (QFontMetrics(self.font()).height() - self.MARK) / 2, self.MARK, self.MARK)
        with painter(self) as p:
            if not self.isEnabled():
                p.setOpacity(0.5)
            self._paint_frame(p, c)
            self._paint_mark(p, c, mark, c.ink_2 if self.underMouse() else c.edge)
            p.setPen(QColor(c.ink))
            p.setFont(theme.font("strong" if body else "body"))
            p.drawText(title, Qt.TextFlag.TextWordWrap, self.text())
            if body:
                p.setPen(QColor(c.ink_2))
                p.setFont(theme.font("body"))
                p.drawText(body, Qt.TextFlag.TextWordWrap, self.description)

    def _paint_frame(self, p, c):
        pass


class CheckBox(_Choice, QCheckBox):
    def __init__(self, label):
        super().__init__(label)
        self._init_choice()

    def _paint_mark(self, p, c, rect, edge):
        if self.isChecked():
            box(p, rect, Radius.SMALL, c.charge)
            icons.paint(p, "check", rect.adjusted(2, 2, -2, -2), c.on_charge)
        else:
            box(p, rect, Radius.SMALL, c.inset, edge)
        if self.ring:
            box(p, rect.adjusted(-2, -2, 2, 2) & QRectF(self.rect()), Radius.SMALL + 1, None, c.ink, 2)


class Option(_Choice, QRadioButton):
    """A radio button with an explanation."""
    PAD = 14

    def __init__(self, label, description):
        super().__init__(label)
        self.description = description
        self.setAccessibleDescription(description)
        self._init_choice()
        self.toggled.connect(lambda _: self.update())

    def _paint_frame(self, p, c):
        on = self.isChecked()
        fill = c.charge_quiet if on else c.hover if self.underMouse() else None
        box(p, self.rect(), Radius.PANEL, fill, c.charge if on or self.ring else c.line_strong, 2 if self.ring else 1)

    def _paint_mark(self, p, c, rect, edge):
        box(p, rect, 9, c.charge if self.isChecked() else c.inset, None if self.isChecked() else edge)
        if self.isChecked():
            box(p, rect.adjusted(5.5, 5.5, -5.5, -5.5), 4, c.on_charge)


# --- fields ------------------------------------------------------------------------------------------------------

class SpinBox(QSpinBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        c = theme.colors()
        with painter(self) as p:
            for part, name, flag in ((QStyle.SubControl.SC_SpinBoxUp, "chevron_up", QSpinBox.StepEnabledFlag.StepUpEnabled),
                                     (QStyle.SubControl.SC_SpinBoxDown, "chevron_down", QSpinBox.StepEnabledFlag.StepDownEnabled)):
                r = QRectF(self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, part, self))
                on = self.isEnabled() and flag in self.stepEnabled()
                icons.paint(p, name, QRectF(r.center().x() - 5, r.center().y() - 5, 10, 10), c.ink_2 if on else c.ink_off)


class ComboBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        with painter(self) as p:
            icons.paint(p, "chevron_down", QRectF(self.width() - 24, self.height() / 2 - 6, 12, 12), theme.colors().ink_2)


class ProgressBar(QProgressBar):
    def __init__(self):
        super().__init__()
        self.setTextVisible(False)
        self.setFixedHeight(8)
        self.failed = False
        self._at = Fade(self, self.update, Motion.NORMAL)
        self.valueChanged.connect(lambda v: self._at.to(v))

    def paintEvent(self, _):
        c = theme.colors()
        with painter(self) as p:
            box(p, self.rect(), 4, c.line_strong)
            if self._at.value_ > 0:
                box(p, QRectF(0, 0, max(8, self.width() * self._at.value_ / 100), 8), 4,
                    c.danger if self.failed else c.charge)


# --- feedback ----------------------------------------------------------------------------------------------------

class _Mark(Turning, QWidget):
    """The icon of a status: a tone, or a spinner when `busy`."""

    def __init__(self, size=Size.ICON):
        super().__init__()
        self._init_turning()
        self.tone = ""
        self.size_ = size
        self.setFixedSize(size, size + 3)           # the icon sits on the middle of the first line of text

    def set_tone(self, tone):
        self.tone = tone
        show_if(self, bool(tone))
        self.set_turning(tone == "busy")

    def paintEvent(self, _):
        c, spot = theme.colors(), QRectF(0, 3, self.size_, self.size_)
        with painter(self) as p:
            if self.tone == "busy":
                arc(p, spot, c.ink_2, self._turn)
            elif self.tone:
                name, color, _bg = TONES[self.tone]
                icons.paint(p, name, spot, getattr(c, color))


class Status(QWidget):
    """One line of feedback: what is happening or how it ended. Hidden while empty."""

    def __init__(self, tone="", value="", keep=False):
        super().__init__()
        self.keep = keep
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(Space.S)
        self.mark, self.label = _Mark(), Text()
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.label, 1)
        self.set(tone, value)

    def set(self, tone, value):
        self.mark.set_tone(tone)
        self.label.setText(value)
        self.label.setAccessibleName(value)
        show_if(self, self.keep or bool(value))

    def clear(self):
        self.set("", "")

    def text(self):
        return self.label.text()


class Banner(QFrame):
    """Something the user must know before going on."""

    def __init__(self, tone, title="", value="", action=None):
        super().__init__()
        self.tone = tone
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(Space.M - 2)
        self.mark, self.title, self.label = _Mark(18), Text(title, "strong"), Text(value)
        self.mark.set_tone(tone)
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(self.title)
        column.addWidget(self.label)
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(column, 1)
        if action:
            row.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set(tone, title, value)

    def set(self, tone, title, value=""):
        self.tone = tone
        self.mark.set_tone(tone)
        self.title.setText(title)
        show_if(self.title, bool(title))
        self.label.setText(value)
        show_if(self.label, bool(value))
        self.update()

    def paintEvent(self, _):
        with painter(self) as p:
            box(p, self.rect(), Radius.PANEL - 2, getattr(theme.colors(), TONES.get(self.tone, TONES["info"])[2]))


# --- structure ---------------------------------------------------------------------------------------------------

class Layer(QFrame):
    """The content, one step above the window: it starts at a rounded corner, as in the Windows 11 programs."""

    def paintEvent(self, _):
        c, w, h = theme.colors(), self.width(), self.height()
        with painter(self) as p:
            p.setPen(QPen(QColor(c.line), 1))
            p.setBrush(QColor(c.layer))
            p.drawRoundedRect(QRectF(0.5, 0.5, w + 20, h + 20), Radius.PANEL, Radius.PANEL)


class Rule(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(1)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor(theme.colors().line))


class Row(QWidget):
    """A setting or a fact: what it is on the left, its control or value on the right. A line separates it from the next."""

    def __init__(self, title, control=None, description=""):
        super().__init__()
        self.control = control
        row = QHBoxLayout(self)
        row.setContentsMargins(0, Space.M, 0, Space.M)
        row.setSpacing(Space.XL)
        column = QVBoxLayout()
        column.setSpacing(2)
        self.title, self.description = Text(title), Text(description, "caption", 2)
        column.addWidget(self.title)
        column.addWidget(self.description)
        show_if(self.description, bool(description))
        row.addLayout(column, 1)
        if control:
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        if isinstance(control, QWidget) and description:
            control.setAccessibleDescription(description)
        self.setMinimumHeight(52)

    def mouseReleaseEvent(self, event):         # the text of a switch is part of its target
        if isinstance(self.control, Switch) and self.control.isEnabled() and event.button() == Qt.MouseButton.LeftButton \
                and self.rect().contains(event.position().toPoint()):
            self.control.toggle()
        super().mouseReleaseEvent(event)

    def mousePressEvent(self, event):
        event.accept()

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.fillRect(0, self.height() - 1, self.width(), 1, QColor(theme.colors().line))


class Page(QScrollArea):
    """A screen: title with actions on its right, then `box`. Scrolls only when the window is too short."""

    def __init__(self, title, measure=None):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.viewport().setAutoFillBackground(False)
        inside = QWidget()
        inside.setObjectName("scrolled")
        inside.setAutoFillBackground(False)
        self.setWidget(inside)
        outer = QHBoxLayout(inside)
        outer.setContentsMargins(Space.XXL, Space.XL, Space.XXL, Space.XL)
        column = QWidget()
        if measure:
            column.setMaximumWidth(measure)
        outer.addWidget(column, 100)
        if measure:
            outer.addStretch(1)
        self.box = QVBoxLayout(column)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(0)
        self.header = QHBoxLayout()
        self.header.setSpacing(Space.S)
        self.heading = Text(title, "title", wrap=False)
        self.heading.setMinimumHeight(Size.CONTROL)
        self.header.addWidget(self.heading)
        self.header.addStretch(1)
        self.box.addLayout(self.header)
        self.box.addSpacing(Space.L)

    def section(self, title):
        self.box.addSpacing(Space.L)
        label = Text(title, "strong")
        self.box.addWidget(label)
        self.box.addSpacing(Space.XS)
        return label


def repainted_by(event):
    """Whether a change event means new colors, for widgets that keep a drawing."""
    return event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange)


def show_if(widget, on):
    """Like setVisible, but a widget that has no parent yet just waits for it: shown now, it would be a window."""
    if not on or widget.parent() is not None:
        widget.setVisible(on)


def clip(p, rect, radius):
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    p.setClipPath(path, Qt.ClipOperation.IntersectClip)
