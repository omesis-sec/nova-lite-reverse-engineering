"""What only the installer shows: the list of steps, numbered instructions and the list of results."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ..ui import icons, theme
from ..ui.controls import Status, Text, box, painter
from ..ui.tokens import Size, Space

ROW, DOT = 40, 22


def number(p, rect, value, fill, edge, ink):
    box(p, rect, rect.height() / 2, fill, edge, 1.5)
    p.setFont(theme.font("caption"))
    p.setPen(QColor(ink))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(value))


class Steps(QWidget):
    def __init__(self, names):
        super().__init__()
        self.names, self.current = names, 0
        self.setFixedWidth(Size.NAV_WIDE - 16)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def set_current(self, page):
        self.current = max(0, page)
        self.setAccessibleName(f"Etapa {self.current + 1} de {len(self.names)}: {self.names[self.current]}")
        self.update()

    def paintEvent(self, _):
        c = theme.colors()
        with painter(self) as p:
            for i, name in enumerate(self.names):
                top = Space.M + i * ROW        # the first one level with the title of the page
                dot = QRectF(Space.XL, top + (ROW - DOT) / 2, DOT, DOT)
                if i:                               # the stretch since the previous step
                    p.fillRect(QRectF(dot.center().x() - 0.5, dot.top() - (ROW - DOT) + 3, 1, ROW - DOT - 6),
                               QColor(c.charge if i <= self.current else c.line_strong))
                if i < self.current:
                    box(p, dot, DOT / 2, c.charge)
                    icons.paint(p, "check", dot.adjusted(4, 4, -4, -4), c.on_charge)
                elif i == self.current:
                    number(p, dot, i + 1, c.charge_quiet, c.charge, c.ink)
                else:
                    number(p, dot, i + 1, None, c.line_strong, c.ink_3)
                p.setFont(theme.font("strong" if i == self.current else "body"))
                p.setPen(QColor(c.ink if i == self.current else c.ink_2 if i < self.current else c.ink_3))
                p.drawText(QRectF(dot.right() + Space.M, top, self.width(), ROW), Qt.AlignmentFlag.AlignVCenter, name)


class _Number(QWidget):
    def __init__(self, value):
        super().__init__()
        self.value = value
        self.setFixedSize(DOT, DOT)

    def paintEvent(self, _):
        c = theme.colors()
        with painter(self) as p:
            number(p, QRectF(self.rect()), self.value, c.inset, c.line_strong, c.ink)


class Instructions(QWidget):
    def __init__(self, *lines):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(Space.S + 2)
        for i, line in enumerate(lines, 1):
            row = QHBoxLayout()
            row.setSpacing(Space.M)
            row.addWidget(_Number(i), 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(Text(line), 1)
            column.addLayout(row)


class StatusList(QWidget):
    def __init__(self):
        super().__init__()
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(Space.S + 2)
        self.lines = ()

    def set(self, *lines):
        """(tone, text) of each line. The same lines again leave the widgets alone."""
        if lines == self.lines:
            return
        self.lines = lines
        while item := self.column.takeAt(0):
            item.widget().deleteLater()
        for tone, text in lines:
            self.column.addWidget(Status(tone, text))

    def text(self):
        return "\n".join(text for _, text in self.lines)
