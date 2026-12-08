"""One vector icon set, drawn in any color and sharp at any screen scale."""
import struct
from functools import lru_cache

from PySide6.QtCore import QBuffer, QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .icon_data import PATHS


@lru_cache(maxsize=128)
def _renderer(name, color):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path fill="{color}" d="{PATHS[name]}"/></svg>'
    return QSvgRenderer(QByteArray(svg.encode()))


def paint(painter, name, rect, color):
    _renderer(name, QColor(color).name()).render(painter, QRectF(rect))


def icon(name, color, size=16):
    """For menus, which only take a QIcon."""
    result = QIcon()
    for ratio in (1, 1.25, 1.5, 2, 3):
        pixmap = QPixmap(round(size * ratio), round(size * ratio))
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as p:
            paint(p, name, pixmap.rect(), color)
        pixmap.setDevicePixelRatio(ratio)
        result.addPixmap(pixmap)
    return result


def _app_image(size):
    """The programs' icon: the charge scale of the panel, on a dark tile."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#17191a"))
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
        bars = 3 if size < 32 else 5
        area, gap = size * 0.6, size * (0.09 if bars == 3 else 0.055)
        width = (area - gap * (bars - 1)) / bars
        left, top, height = (size - area) / 2, size * 0.25, size * 0.5
        if size < 64:                   # whole pixels, or the bars blur
            gap, width = max(1, round(gap)), max(2, round(width))
            left, top, height = round((size - bars * width - (bars - 1) * gap) / 2), round(top), round(height)
        lit = round(bars * 0.7)
        for i in range(bars):
            p.setBrush(QColor("#43c98c" if i < lit else "#4a5153"))
            p.drawRoundedRect(QRectF(left + i * (width + gap), top, width, height), width * 0.3, width * 0.3)
    return image


def app_icon():
    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 256):
        result.addPixmap(QPixmap.fromImage(_app_image(size)))
    return result


def write_ico(path):
    """Used by the build. Qt writes one size per .ico file, so the container is assembled here from PNGs."""
    pngs = []
    for size in (16, 20, 24, 32, 48, 64, 256):
        buffer = QBuffer()
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        _app_image(size).save(buffer, "PNG")
        pngs.append((size, bytes(buffer.data())))
    offset, head, body = 6 + 16 * len(pngs), struct.pack("<HHH", 0, 1, len(pngs)), b""
    for size, png in pngs:
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(body))
        body += png
    path.write_bytes(head + body)
