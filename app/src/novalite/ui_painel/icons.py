"""The icon near the clock, and the pictures of the notifications."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

from novalite.i18n import tr
from novalite.ui import theme
from novalite.ui.icons import app_icon, paint
from novalite.ui.tokens import DARK, LIGHT

from .controller import DISCONNECTED, PANEL
from .pages.battery import charge_text, duration

TILE = "#17191a"         # as in the program's icon (ui/icons.py)
BOLT = [QPointF(17, 8), QPointF(12, 18), QPointF(16, 18), QPointF(14, 25), QPointF(21, 14), QPointF(17, 14)]


def tooltip(status, estimate=None, charge=None):
    b = status.battery
    if b is None:
        return "Nova Lite: " + (tr("pelo cabo, sem a bateria") if status.cable else
                                tr("sem resposta (controle desligado?)") if status.connected else tr("dongle não conectado"))
    if b.charging:
        full = charge_text(b, charge)
        return f"Nova Lite: {b.text} ({tr('carregando')})" + (f"\n{full}" if full else "")
    left = "\n" + tr("Cerca de {time} restantes", time=duration(estimate.seconds)) if estimate and b.exact else ""
    return f"Nova Lite: {b.text}{left}"


def number(battery):
    """The level in up to three characters. By Bluetooth, only its tens are known."""
    if battery.exact or battery.percent >= 100:
        return str(battery.percent)
    return f"{battery.percent}+" if battery.percent else "<10"


def number_icon(battery, light=True):
    c, text = LIGHT if light else DARK, number(battery)
    ink = c.charge if battery.charging else c.danger if battery.percent <= 20 else "#252525" if light else "#ffffff"
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        with QPainter(pix) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = theme.font("strong")
            font.setPixelSize(round(size * (0.58 if len(text) > 2 else 0.84)))
            p.setFont(font)
            p.setPen(QColor(ink))
            p.drawText(QRectF(-size, 0, 3 * size, size), Qt.AlignmentFlag.AlignCenter, text)
        icon.addPixmap(pix)
    return icon


def battery_icon(battery, light=True):
    c = LIGHT if light else DARK
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        with QPainter(pix) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.scale(size / 32, size / 32)
            outline = QColor("#252525" if light else "#ffffff")
            p.setPen(QPen(outline, 2))
            p.drawRoundedRect(QRectF(7, 5, 18, 24), 3, 3)
            p.fillRect(QRectF(12, 2, 8, 3), outline)
            if battery is None:
                p.setPen(QColor("#888888"))
                font = p.font()
                font.setBold(True)
                font.setPixelSize(18)
                p.setFont(font)
                p.drawText(QRectF(7, 6, 18, 22), Qt.AlignmentFlag.AlignCenter, "?")
            else:
                color = c.charge if battery.percent > 50 else c.caution if battery.percent > 20 else c.danger
                height = 20 * max(0, min(100, battery.percent)) / 100
                p.fillRect(QRectF(9, 27 - height, 14, height), QColor(color))
                if battery.charging:
                    p.setPen(QPen(QColor("#202020"), 1))
                    p.setBrush(QColor("#ffffff"))
                    p.drawPolygon(QPolygonF(BOLT))
        icon.addPixmap(pix)
    return icon


NOTICE_SIZES = (16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 256)     # Windows shows it large, at the scale of the screen


def notice_icon(notice):
    """The picture of a notification: the battery at its level on the dark tile of the program's icon, the controller
    when it left, and the program's icon for the rest. The tile keeps it the same on light and dark notifications."""
    if notice.kind == PANEL:
        return app_icon()
    icon = QIcon()
    for size in NOTICE_SIZES:
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        with QPainter(pix) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.scale(size / 64, size / 64)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TILE))
            p.drawRoundedRect(QRectF(0, 0, 64, 64), 14, 14)
            if notice.kind == DISCONNECTED or notice.battery is None:
                paint(p, "pad", QRectF(12, 12, 40, 40), DARK.ink_2)
            else:
                _big_battery(p, notice.battery)
        icon.addPixmap(pix)
    return icon


def _big_battery(p, battery):
    """Lying down, in a 64 x 64 square."""
    c = DARK
    color = c.charge if battery.percent > 50 else c.caution if battery.percent > 20 else c.danger
    p.setPen(QPen(QColor(c.ink), 3.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(9, 20, 42, 24), 5, 5)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c.ink))
    p.drawRoundedRect(QRectF(53, 27, 4, 10), 1.5, 1.5)
    width = 34 * max(0, min(100, battery.percent)) / 100
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(13, 24, max(width, 2), 16), 2, 2)
    if battery.charging:
        p.translate(31, 32)
        p.scale(1.3, 1.3)
        p.translate(-16.5, -16.5)
        p.setPen(QPen(QColor(TILE), 1.5))
        p.setBrush(QColor("#ffffff"))
        p.drawPolygon(QPolygonF(BOLT))
