"""The charge scale: one tick per percentage point, with the low-battery warning marked on it."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from novalite.i18n import tr
from novalite.ui import theme
from novalite.ui.controls import Fade, mix, painter
from novalite.ui.tokens import Motion

TICKS_HEIGHT, HEIGHT = 40, 62
WAVE, FRAME_MS = 14, 50       # ticks lit ahead of the level while charging
DEFAULT_LOW = 15


def tone(battery, threshold):
    return "danger" if battery and not battery.charging and battery.percent <= (threshold or DEFAULT_LOW) else "charge"


class ChargeScale(QWidget):
    def __init__(self):
        super().__init__()
        self.battery, self.threshold, self._wave = None, None, 0
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._level = Fade(self, self.update, Motion.LEVEL)
        self._timer = QTimer(self, interval=FRAME_MS)
        self._timer.timeout.connect(self._step)

    def set_battery(self, battery):
        self.battery = battery
        self._level.to(battery.percent if battery else 0, self.isVisible())
        self.setAccessibleName(tr("Bateria em {percent}%", percent=battery.percent) if battery else tr("Nível da bateria desconhecido"))
        self._animate()

    def set_threshold(self, threshold):
        self.threshold = threshold
        self.update()

    def _animate(self):
        """The wave runs only while charging and on screen."""
        if self.battery and self.battery.charging and self.isVisible() and theme.duration(1):
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _step(self):
        if not self.window().isMinimized():
            self._wave = (self._wave + 1) % (WAVE * 3)
            self.update(0, 0, self.width(), TICKS_HEIGHT)

    def event(self, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            QTimer.singleShot(0, self._animate)
        return super().event(event)

    def paintEvent(self, _):
        c, ratio = theme.colors(), self.devicePixelRatioF()
        count = 100 if self.width() >= 520 else 50
        points = 100 / count
        pixels = int(self.width() * ratio)
        thick = max(2, round(pixels / count * 0.42))
        lit, off = QColor(getattr(c, tone(self.battery, self.threshold))), QColor(c.line_strong)
        with painter(self) as p:
            p.setRenderHint(p.RenderHint.Antialiasing, False)       # ticks sit on whole pixels
            level = self._level.value_
            for i in range(count):
                x = round(i * (pixels - thick) / (count - 1)) / ratio
                first = i * points
                color = lit if first < level else off
                if color is off and self._timer.isActive():
                    distance = abs((first - level) / points - self._wave)
                    if distance < 6:
                        color = mix(off, lit, 0.55 * (1 - distance / 6))
                tall = (i + 1) % (count // 10) == 0 or i == 0
                top = 0 if tall else 6
                p.fillRect(QRectF(x, top, thick / ratio, TICKS_HEIGHT - top), color)
            if self.threshold:
                p.setRenderHint(p.RenderHint.Antialiasing)
                self._paint_threshold(p, c)

    def _paint_threshold(self, p, c):
        x = self.width() * self.threshold / 100
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.ink_3))
        y = TICKS_HEIGHT + 5
        p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + 4, y + 6), QPointF(x - 4, y + 6)]))
        f, label = theme.font("caption"), tr("Aviso em {percent}%", percent=self.threshold)
        p.setFont(f)
        p.setPen(QColor(c.ink_3))
        p.drawText(QRectF(x + 9, y - 5, QFontMetrics(f).horizontalAdvance(label) + 4, 18), Qt.AlignmentFlag.AlignVCenter, label)
