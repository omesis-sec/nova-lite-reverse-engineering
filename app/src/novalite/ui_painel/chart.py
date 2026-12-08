"""Battery history: one line, broken where there are no readings, with the charging periods shaded."""
import math
import time
from bisect import bisect_left
from datetime import datetime, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from novalite.battery.model import segments
from novalite.i18n import tr
from novalite.ui import icons, theme
from novalite.ui.controls import KeyboardFocus, alpha, box, repainted_by
from novalite.ui.tokens import Radius

MAX_GAP = 120.0
LEFT, TOP, AXIS, LEGEND = 40, 8, 26, 24     # margins of the plot


def ticks(start, end, days):
    """(timestamp, label) at round local times."""
    at = datetime.fromtimestamp(start).replace(minute=0, second=0, microsecond=0)
    if days > 1:
        at = at.replace(hour=0)
    out, day, weekdays = [], tr("%d/%m"), tr("seg ter qua qui sex sáb dom").split()
    while at.timestamp() <= end:
        if at.timestamp() >= start:
            if days == 1 and at.hour % 4 == 0:
                out.append((at.timestamp(), at.strftime("%H:%M")))
            elif 1 < days <= 7:
                out.append((at.timestamp(), f"{weekdays[at.weekday()]} {at.strftime(day)}"))
            elif days > 7 and at.toordinal() % 5 == 0:
                out.append((at.timestamp(), at.strftime(day)))
        at += timedelta(hours=1) if days == 1 else timedelta(days=1)
    return out


def thin(readings, column):
    """At most two readings (lowest and highest) per pixel column, in time order."""
    out, low, high, current = [], None, None, None

    def flush():
        if low is not None:
            out.extend([low] if low is high else sorted((low, high), key=lambda q: q.ts))
    for r in readings:
        c = column(r.ts)
        if c != current:
            flush()
            low = high = r
            current = c
        else:
            low, high = min(low, r, key=lambda q: q.percent), max(high, r, key=lambda q: q.percent)
    flush()
    return out


class HistoryChart(KeyboardFocus, QWidget):
    def __init__(self):
        super().__init__()
        self.readings, self.days, self.hover, self.loaded = [], 1, None, False
        self._shape = self._picture = None
        self.setMinimumHeight(190)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFont(theme.font("caption"))
        self.setAccessibleName(tr("Gráfico do histórico da bateria"))
        self.setAccessibleDescription(tr("Use as setas para a esquerda e para a direita para ler os valores."))

    def set_data(self, readings):
        self.readings, self.loaded = list(readings), True
        self._changed()

    def set_days(self, days):
        self.days, self.hover = days, None
        self._changed()

    def resizeEvent(self, _):
        self._changed()

    def changeEvent(self, event):
        super().changeEvent(event)
        if repainted_by(event):
            self._changed()

    def mouseMoveEvent(self, event):
        self.hover = event.position().x()
        self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.leaveEvent(None)

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if event.key() == Qt.Key.Key_Escape and self.hover is not None:
            self.leaveEvent(None)
        elif step and self._shape and self._shape[2]:
            self._move(step)
        else:
            super().keyPressEvent(event)

    def _move(self, step):
        """To the next reading at least 4 pixels away."""
        data, x = self._shape[2], self._shape[4]
        ordered = data if step > 0 else data[::-1]
        if self.hover is None:
            self.hover = x(data[-1].ts)
        else:
            self.hover = next((x(r.ts) for r in ordered if (x(r.ts) - self.hover) * step >= 4), self.hover)
        self.update()

    def _changed(self):
        self._shape = self._picture = None
        self.update()

    def _build(self):
        """Everything that does not depend on the mouse, computed once per change of data, range or size."""
        end = time.time()
        start = end - self.days * 86400
        data = self.readings[bisect_left(self.readings, start, key=lambda r: r.ts):]
        below = AXIS + (LEGEND if any(r.charging for r in data) else 0)
        plot = QRectF(LEFT, TOP, max(1, self.width() - LEFT - 8), max(1, self.height() - TOP - below))

        def x(ts):
            return plot.left() + (ts - start) / (end - start) * plot.width()

        def y(percent):
            return plot.bottom() - percent / 100 * plot.height()
        lines, charges, last = [], [], None
        for s in segments(data, MAX_GAP):
            points = [QPointF(x(r.ts), y(r.percent)) for r in thin(s.readings, lambda ts: int(x(ts)))]
            if last is not None and 0 <= s.start - last <= MAX_GAP:     # only the charging state changed
                lines[-1] += points
            else:
                lines.append(points)
            if s.charging:
                charges.append((x(s.start), x(s.end)))
            last = s.end
        self._shape = (start, end, data, plot, x, y, lines, charges)

    def paintEvent(self, _):
        ratio = self.devicePixelRatioF()
        if self._picture is None or self._picture.devicePixelRatio() != ratio:
            self._build()
            self._picture = QPixmap(self.size() * ratio)
            self._picture.setDevicePixelRatio(ratio)
            self._picture.fill(Qt.GlobalColor.transparent)
            with QPainter(self._picture) as p:
                p.setFont(self.font())
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                self._paint_history(p)
        start, end, data, plot = self._shape[:4]
        with QPainter(self) as p:
            p.drawPixmap(0, 0, self._picture)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.ring:
                box(p, self.rect(), Radius.CONTROL, None, theme.colors().charge, 2)
            if data and self.hover is not None and plot.left() <= self.hover <= plot.right() + 1:
                self._paint_hover(p, start + (self.hover - plot.left()) / plot.width() * (end - start))

    def _paint_empty(self, p, c):
        if not self.loaded:
            return
        middle = self.rect().center()
        icons.paint(p, "history", QRectF(middle.x() - 12, middle.y() - 44, 24, 24), c.ink_3)
        for style, color, top, label in (
                ("strong", c.ink, -12, tr("Ainda não há histórico neste período")),
                ("caption", c.ink_2, 12, tr("Com o controle ligado, o painel anota uma leitura a cada 30 segundos."))):
            p.setFont(theme.font(style))
            p.setPen(QColor(color))
            p.drawText(QRectF(0, middle.y() + top, self.width(), 22), Qt.AlignmentFlag.AlignCenter, label)

    def _paint_history(self, p):
        start, end, data, plot, x, y, lines, charges = self._shape
        c = theme.colors()
        if not data:
            self._paint_empty(p, c)
            return
        metrics = p.fontMetrics()
        for a, b in charges:
            p.fillRect(QRectF(a, plot.top(), max(2.0, b - a), plot.height()), alpha(c.charge, 0.13))
        for value in (0, 25, 50, 75, 100):
            at = math.floor(y(value)) + 0.5
            p.setPen(QPen(QColor(c.line_strong if value == 0 else c.line), 1))
            p.drawLine(QPointF(plot.left(), at), QPointF(plot.right(), at))
            p.setPen(QColor(c.ink_3))
            p.drawText(QRectF(0, at - 10, plot.left() - 8, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value}%")
        used = -1e9
        for ts, label in ticks(start, end, self.days):
            width = metrics.horizontalAdvance(label) + 8
            left = min(max(x(ts) - width / 2, 0), self.width() - width)
            if left >= used:
                p.drawText(QRectF(left, plot.bottom() + 6, width, 18), Qt.AlignmentFlag.AlignCenter, label)
                used = left + width
        pen = QPen(QColor(c.charge), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        for points in lines:
            path = QPainterPath(points[0])
            for point in points[1:]:
                path.lineTo(point)
            if len(points) == 1:
                path.lineTo(points[0] + QPointF(0.1, 0))
            p.strokePath(path, pen)
        self._dot(p, c, lines[-1][-1], 4)
        if charges:
            top = self.height() - 16
            box(p, QRectF(plot.left(), top, 14, 14), 3, alpha(c.charge, 0.22))
            icons.paint(p, "bolt", QRectF(plot.left() + 2, top + 2, 10, 10), c.charge)
            p.setPen(QColor(c.ink_2))
            p.drawText(QRectF(plot.left() + 20, top - 2, 200, 18), Qt.AlignmentFlag.AlignVCenter, tr("Carregando"))

    @staticmethod
    def _dot(p, c, at, radius):
        p.setPen(QPen(QColor(c.layer), 2))
        p.setBrush(QColor(c.charge))
        p.drawEllipse(at, radius, radius)

    def _paint_hover(self, p, target):
        _, _, data, plot, x, y, _, _ = self._shape
        c = theme.colors()
        i = bisect_left(data, target, key=lambda r: r.ts)
        r = min(data[max(0, i - 1):i + 1], key=lambda q: abs(q.ts - target))
        if abs(x(r.ts) - self.hover) > 12:      # over a gap: nothing was measured here
            return
        at = QPointF(x(r.ts), y(r.percent))
        p.setPen(QPen(QColor(c.edge), 1))
        p.drawLine(QPointF(at.x(), plot.top()), QPointF(at.x(), plot.bottom()))
        self._dot(p, c, at, 5)
        strong, small = theme.font("strong"), theme.font("caption")
        value = f"{r.percent}%"
        when = datetime.fromtimestamp(r.ts).strftime(tr("%d/%m") + " %H:%M") + (f"  {tr('carregando')}" if r.charging else "")
        first = QFontMetrics(strong).horizontalAdvance(value)
        width, height = first + 10 + QFontMetrics(small).horizontalAdvance(when) + 22, 30
        left = at.x() + 12 if at.x() + 12 + width <= plot.right() else at.x() - 12 - width
        bubble = QRectF(max(0, left), max(plot.top(), min(at.y() - height - 10, plot.bottom() - height)), width, height)
        box(p, bubble, Radius.CONTROL, c.raised, c.line_strong)
        p.setFont(strong)
        p.setPen(QColor(c.ink))
        p.drawText(bubble.adjusted(11, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, value)
        p.setFont(small)
        p.setPen(QColor(c.ink_2))
        p.drawText(bubble.adjusted(11 + first + 10, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, when)
