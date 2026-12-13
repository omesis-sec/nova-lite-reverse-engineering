"""The drawings of the controller page. Like the charge scale of the battery page, all of them measure in ticks."""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from novalite.i18n import tr
from novalite.ui import theme
from novalite.ui.controls import alpha, box, mix, painter

from ..circularity import STEP

# (name in PadState.buttons, or the attribute of a trigger; label)
BUTTONS = (("a", "A"), ("b", "B"), ("x", "X"), ("y", "Y"), ("lb", "LB"), ("rb", "RB"), ("lt", "LT"), ("rt", "RT"),
           ("guide", "Home"), ("back", "Select"), ("start", "Start"), ("l3", "L3"), ("r3", "R3"), ("up", "↑"), ("down", "↓"),
           ("left", "←"), ("right", "→"))
TRIGGERS = ("lt", "rt")
REST = 0.02             # a stick nearer the center than this is at rest


def value_of(state, name):
    if state is None:
        return None
    return getattr(state, name) if name in TRIGGERS else float(name in state.buttons)


def ring(p, center, inner, outer, count, stick, off, lit):
    """A circle of ticks. The ones the stick points at light up, more of them the farther it goes."""
    x, y = stick
    force, angle = min(1.0, math.hypot(x, y)), math.atan2(-y, x)
    spread = 0.15 + 0.55 * force
    for i in range(count):
        at = 2 * math.pi * i / count
        away = abs((at - angle + math.pi) % (2 * math.pi) - math.pi)
        glow = force * max(0.0, 1 - away / spread) if force > REST else 0.0
        p.setPen(QPen(mix(off, lit, min(1.0, glow * 1.6)), p.pen().widthF()))
        direction = QPointF(math.cos(at), math.sin(at))
        p.drawLine(center + direction * inner, center + direction * outer)


# --- values ------------------------------------------------------------------------------------------------------

class ButtonGrid(QWidget):
    """Every button and its value, each beside a small meter."""
    ROW, METER, TICKS, MIN_CELL = 54, QSize(6, 40), 7, 54

    def __init__(self):
        super().__init__()
        self.state = None
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName(tr("Botões"))

    def columns(self, width):
        return 9 if width >= 9 * self.MIN_CELL else 6

    def heightForWidth(self, width):
        return math.ceil(len(BUTTONS) / self.columns(width)) * self.ROW - (self.ROW - self.METER.height())

    def sizeHint(self):
        width = max(self.width(), 6 * self.MIN_CELL)
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self):
        return QSize(6 * self.MIN_CELL, self.heightForWidth(max(self.width(), 6 * self.MIN_CELL)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.columns(event.oldSize().width()) != self.columns(event.size().width()):
            self.updateGeometry()

    def paintEvent(self, _):
        c, columns = theme.colors(), self.columns(self.width())
        cell = min(72.0, self.width() / columns)
        with painter(self) as p:
            for i, (name, label) in enumerate(BUTTONS):
                x, y, value = (i % columns) * cell, (i // columns) * self.ROW, value_of(self.state, name)
                lit = math.ceil((value or 0) * self.TICKS)
                for k in range(self.TICKS):
                    box(p, QRectF(x, y + self.METER.height() - 4 - k * 6, self.METER.width(), 4), 1.5,
                        c.charge if k < lit else c.line_strong)
                p.setFont(theme.font("caption"))
                p.setPen(QColor(c.ink_2))
                p.drawText(QRectF(x + 12, y - 2, cell, 17), Qt.AlignmentFlag.AlignVCenter, label)
                p.setFont(theme.font("value"))
                p.setPen(QColor(c.ink if value else c.ink_2 if value is not None else c.ink_off))
                p.drawText(QRectF(x + 12, y + 16, cell, 25), Qt.AlignmentFlag.AlignVCenter,
                           "–" if value is None else f"{value:.2f}")


class StickDial(QWidget):
    """Where a stick is, with its two values. During the circularity test, also the contour it went around and its error."""
    DIAL, SMALLEST, VALUES = 148, 110, 92

    def __init__(self, name, side, click):
        super().__init__()
        self.name, self.side, self.click, self.state, self.trace = name, side, click, None, None
        self.setFixedHeight(self.DIAL)
        self.setMinimumWidth(self.SMALLEST + self.VALUES)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(name)

    def paintEvent(self, _):
        c, s = theme.colors(), self.state
        x, y = getattr(s, self.side) if s else (0.0, 0.0)
        with painter(self) as p:
            f = theme.font("caption")
            p.setFont(f)
            p.setPen(QColor(c.ink_2))
            p.drawText(QRectF(0, 0, self.VALUES - 8, 34), Qt.TextFlag.TextWordWrap, self.name)
            for i, (label, value) in enumerate((("X", x), ("Y", y))):
                self._value(p, c, 50 + i * 54, label, value if s else None)
            size = min(self.DIAL, self.width() - self.VALUES)
            center = QPointF(self.VALUES + size / 2, self.DIAL / 2)
            outer = size / 2 - 1
            inner = outer - 12
            pressed = bool(s and self.click in s.buttons)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.charge_quiet if pressed else c.layer))
            p.drawEllipse(center, inner, inner)
            p.setPen(QPen(QColor(c.line), 1))
            p.drawLine(center - QPointF(inner, 0), center + QPointF(inner, 0))
            p.drawLine(center - QPointF(0, inner), center + QPointF(0, inner))
            if self.trace is not None:
                self._contour(p, c, center, inner - 6, outer - 8)
            p.setPen(QPen(QColor(c.line_strong), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            ring(p, center, outer - 7, outer, 72, (x, y), c.line_strong, c.charge)
            far = max(1.0, math.hypot(x, y))
            dot = center + QPointF(x / far, -y / far) * (inner - 6)
            resting = math.hypot(x, y) < REST
            if not resting:
                p.setPen(QPen(alpha(c.charge, 0.55), 2))
                p.drawLine(center, dot)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.ink_off if s is None else c.ink if resting else c.charge))
            p.drawEllipse(dot, 5, 5)

    def _contour(self, p, c, center, unit, limit):
        """The farthest the stick went in each sector, over the circle of radius 1, and the error below the center."""
        def square(radius):
            return QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)

        farthest = self.trace.farthest
        path = QPainterPath()
        if all(farthest):
            path.arcMoveTo(square(min(farthest[0] * unit, limit)), math.degrees(-STEP / 2))
        else:
            path.moveTo(center)             # the sectors not reached yet are gaps
        for k, r in enumerate(farthest):
            if r is None:
                path.lineTo(center)
            else:
                path.arcTo(square(min(r * unit, limit)), math.degrees((k - 0.5) * STEP), math.degrees(STEP))
        path.closeSubpath()
        p.setPen(QPen(QColor(c.charge), 1.5))
        p.setBrush(alpha(c.charge, 0.16))
        p.drawPath(path)
        p.setPen(QPen(QColor(c.ink_2), 1, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(center, unit, unit)
        error, name, top = self.trace.error(), tr("Erro médio"), 6
        if QFontMetrics(theme.font("caption")).horizontalAdvance(name) < 2 * math.sqrt(max(0, unit ** 2 - 23 ** 2)) - 8:
            p.setFont(theme.font("caption"))
            p.setPen(QColor(c.ink_2))
            p.drawText(QRectF(center.x() - unit, center.y() + top, 2 * unit, 17), Qt.AlignmentFlag.AlignCenter, name)
            top += 16
        p.setFont(theme.font("value"))
        p.setPen(QColor(c.ink if error is not None else c.ink_2))
        p.drawText(QRectF(center.x() - unit, center.y() + top, 2 * unit, 25), Qt.AlignmentFlag.AlignCenter,
                   "–" if error is None else f"{error * 100:.1f}%")

    def _value(self, p, c, top, label, value):
        """A meter that grows up or down from its middle."""
        middle = (value or 0) * 4
        for k in range(8):
            band = k - 4 if k >= 4 else k - 3            # -3 -2 -1 0 | 0 1 2 3
            on = (k >= 4 and middle > band + 0.08) or (k < 4 and middle < band - 0.08)
            box(p, QRectF(0, top + 37 - k * 5.2, 6, 3.4), 1.5, c.charge if on else c.line_strong)
        p.setFont(theme.font("caption"))
        p.setPen(QColor(c.ink_2))
        p.drawText(QRectF(12, top - 2, 60, 17), Qt.AlignmentFlag.AlignVCenter, label)
        p.setFont(theme.font("value"))
        p.setPen(QColor(c.ink_off if value is None else c.ink))
        p.drawText(QRectF(12, top + 16, 78, 25), Qt.AlignmentFlag.AlignVCenter,
                   "–" if value is None else f"{value:+.3f}".replace("-", "−"))


# --- the controller ----------------------------------------------------------------------------------------------

WIDTH, HEIGHT, MAX_SCALE = 440, 360, 1.6
CLUSTER = 37            # radius of the ring around each stick, the directions and the letters
LETTERS = {"y": (0, -1), "x": (-1, 0), "b": (1, 0), "a": (0, 1)}
LETTERS_AT, DPAD_AT = (312, 152), (179, 224)
SMALL = {"back": (195, 152, 8.5), "start": (245, 152, 8.5), "guide": (220, 119, 12)}
DPAD = {"up": 0, "right": 90, "down": 180, "left": 270}
STICKS = {"left": (128, 152, "l3"), "right": (261, 224, "r3")}


def _body():
    path = QPainterPath(QPointF(150, 88))
    path.lineTo(290, 88)
    for points in ((326, 88, 346, 100, 357, 130), (375, 180, 400, 232, 409, 280), (416, 318, 400, 340, 376, 340),
                   (340, 340, 336, 272, 288, 272)):
        path.cubicTo(*points)
    path.lineTo(152, 272)
    for points in ((104, 272, 100, 340, 64, 340), (40, 340, 24, 318, 31, 280), (40, 232, 65, 180, 83, 130),
                   (94, 100, 114, 88, 150, 88)):
        path.cubicTo(*points)
    path.closeSubpath()
    return path


def _petal():
    """One direction, pointing up from the middle of its ring."""
    path = QPainterPath(QPointF(0, -6))
    for points in ((4, -11, 10.5, -14, 10.5, -19), (10.5, -27, 6, -29, 0, -29), (-6, -29, -10.5, -27, -10.5, -19),
                   (-10.5, -14, -4, -11, 0, -6)):
        path.cubicTo(*points)
    return path


def _grip(body):
    """The texture of the left grip: the top of each tick. It shows the vibration."""
    ticks = []
    for row in range(9):
        for column in range(12):
            x, y = 38 + column * 8, 226 + row * 13 + (column % 2) * 6
            if y > 206 + (x - 38) * 0.72 and all(body.contains(QPointF(x + dx, y + dy))
                                                 for dx, dy in ((-9, 0), (9, 0), (0, -9), (0, 17), (-6, 14), (6, 14))):
                ticks.append(QPointF(x, y))
    return ticks


class PadDrawing(QWidget):
    def __init__(self):
        super().__init__()
        self.state, self.rumble = None, (0, 0)
        self._body, self._petal = _body(), _petal()
        self._edge = self._body.translated(0, 15).subtracted(self._body)       # its thickness, seen from above
        self._grip = _grip(self._body)
        self.setMinimumSize(240, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("Desenho do controle"))

    def sizeHint(self):
        return QSize(380, 311)

    def paintEvent(self, _):
        c, s = theme.colors(), self.state
        pressed = s.buttons if s else frozenset()
        shell, ink = (c.edge, c.ink) if s else (c.line_strong, c.ink_off)
        line = QPen(QColor(ink), 2)
        font = theme.font("strong")
        font.setPixelSize(12)
        with painter(self) as p:
            scale = min(self.width() / WIDTH, self.height() / HEIGHT, MAX_SCALE)
            p.translate((self.width() - WIDTH * scale) / 2, (self.height() - HEIGHT * scale) * 0.2)
            p.scale(scale, scale)
            p.setFont(font)

            def style(on):
                p.setPen(QPen(QColor(c.charge), 2) if on else line)
                p.setBrush(QColor(c.charge) if on else Qt.BrushStyle.NoBrush)

            for middle, trigger, bumper in ((128, "lt", "lb"), (312, "rt", "rb")):
                self._trigger(p, c, line, middle, getattr(s, trigger) if s else 0.0)
                style(bumper in pressed)
                p.drawRoundedRect(QRectF(middle - 30, 60, 60, 14), 7, 7)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.line))
            p.drawPath(self._edge)
            p.setPen(QPen(QColor(shell), 2.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(self._body)
            for mirrored, force in enumerate(self.rumble):
                color = QColor(c.charge if force else c.line_strong)
                p.setPen(QPen(color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for at in self._grip:
                    x = WIDTH - at.x() if mirrored else at.x()
                    p.drawLine(QPointF(x, at.y()), QPointF(x, at.y() + 7))

            p.setPen(QPen(QColor(c.line_strong), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for at in (LETTERS_AT, DPAD_AT):
                p.drawEllipse(QPointF(*at), CLUSTER, CLUSTER)
            for name, (dx, dy) in LETTERS.items():
                on, spot = name in pressed, QPointF(LETTERS_AT[0] + dx * 20.5, LETTERS_AT[1] + dy * 20.5)
                style(on)
                p.drawEllipse(spot, 11.5, 11.5)
                p.setPen(QColor(c.on_charge if on else ink))
                p.drawText(QRectF(spot.x() - 12, spot.y() - 12, 24, 24), Qt.AlignmentFlag.AlignCenter, name.upper())
            for name, turn in DPAD.items():
                style(name in pressed)
                p.save()
                p.translate(*DPAD_AT)
                p.rotate(turn)
                p.drawPath(self._petal)
                p.restore()
            for name, (x, y, r) in SMALL.items():
                style(name in pressed)
                p.drawEllipse(QPointF(x, y), r, r)
            for side, (x, y, click) in STICKS.items():
                ax, ay = getattr(s, side) if s else (0.0, 0.0)
                p.setPen(QPen(QColor(c.line_strong), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                ring(p, QPointF(x, y), CLUSTER - 4, CLUSTER + 1, 40, (ax, ay), c.line_strong, c.charge)
                far = max(1.0, math.hypot(ax, ay))
                style(click in pressed)
                p.drawEllipse(QPointF(x + ax / far * 7, y - ay / far * 7), 24, 24)

    @staticmethod
    def _trigger(p, c, line, middle, value):
        """Fills from the bottom, tick by tick, as far as it is pulled."""
        frame, count = QRectF(middle - 17, 4, 34, 48), 6
        p.setPen(line)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(frame, 14, 14)
        for k in range(count):
            lit = k < math.ceil(value * count)
            inset = 10 if k in (0, count - 1) else 7
            box(p, QRectF(frame.left() + inset, frame.bottom() - 10.5 - k * 6.2, frame.width() - 2 * inset, 4), 2,
                c.charge if lit else c.line)
