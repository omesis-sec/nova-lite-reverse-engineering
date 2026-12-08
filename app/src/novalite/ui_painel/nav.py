"""Navigation: the list of pages and, below it, whether the dongle is there. Narrow windows show only the icons."""
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from novalite.i18n import tr
from novalite.ui import icons, theme
from novalite.ui.controls import Fade, KeyboardFocus, box, painter
from novalite.ui.tokens import Motion, Radius, Size, Space

GAP = 2
ICON = Qt.ItemDataRole.UserRole


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(10, Size.NAV_ROW + GAP)

    def paint(self, p, option, index):
        c, nav = theme.colors(), self.parent()
        chosen = index.row() == nav.currentRow()
        row = QRectF(option.rect).adjusted(0, 0, 0, -GAP)
        p.save()
        p.setRenderHint(p.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_MouseOver and not chosen:
            box(p, row, Radius.CONTROL, c.hover)
        if chosen and nav.ring:
            box(p, row, Radius.CONTROL, None, c.charge, 2)
        name = index.data(ICON) + ("_on" if chosen else "")
        icons.paint(p, name, QRectF(row.left() + 10, row.center().y() - 10, 20, 20), c.charge if chosen else c.ink_2)
        if not nav.narrow:
            p.setFont(theme.font("strong" if chosen else "body"))
            p.setPen(QColor(c.ink if chosen else c.ink_2))
            p.drawText(row.adjusted(42, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter, index.data())
        p.restore()


class NavList(KeyboardFocus, QListWidget):
    def __init__(self):
        super().__init__()
        self.narrow = False
        self.setAccessibleName(tr("Seções"))
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setStyleSheet("background: transparent; outline: none;")
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setItemDelegate(_Delegate(self))
        self._at = Fade(self, self.viewport().update, Motion.NORMAL)
        self.currentRowChanged.connect(lambda row: self._at.to(row, self.isVisible()))

    def add(self, label, icon):
        item = QListWidgetItem(label)
        item.setData(ICON, icon)
        item.setToolTip("")
        self.addItem(item)

    def set_narrow(self, narrow):
        self.narrow = narrow
        for i in range(self.count()):
            self.item(i).setToolTip(self.item(i).text() if narrow else "")
        self.viewport().update()

    def keyPressEvent(self, event):
        self.ring = True
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self.ring = False

    def paintEvent(self, event):
        if self.currentRow() >= 0:
            with painter(self.viewport()) as p:
                top = self._at.value_ * (Size.NAV_ROW + GAP)
                box(p, QRectF(0, top, self.viewport().width(), Size.NAV_ROW), Radius.CONTROL, theme.colors().selected)
        super().paintEvent(event)


class Connection(QWidget):
    def __init__(self):
        super().__init__()
        self.narrow, self.icon, self.label, self.on = False, "unplug", "", False
        self.setFixedHeight(Size.NAV_ROW)

    def set(self, label, on):
        self.label, self.on, self.icon = label, on, "plug" if on else "unplug"
        self.setAccessibleName(label)
        self._describe()

    def set_narrow(self, narrow):
        self.narrow = narrow
        self._describe()

    def _describe(self):
        self.setToolTip(self.label if self.narrow else "")
        self.update()

    def paintEvent(self, _):
        c = theme.colors()
        with painter(self) as p:
            icons.paint(p, self.icon, QRectF(11, self.height() / 2 - 9, 18, 18), c.charge if self.on else c.ink_3)
            if not self.narrow:
                f = theme.font("caption")
                p.setFont(f)
                p.setPen(QColor(c.ink_2))
                room = self.width() - 46
                p.drawText(QRectF(42, 0, room, self.height()), Qt.AlignmentFlag.AlignVCenter,
                           QFontMetrics(f).elidedText(self.label, Qt.TextElideMode.ElideRight, room))


class Sidebar(QWidget):
    def __init__(self):
        super().__init__()
        self.list, self.connection = NavList(), Connection()
        column = QVBoxLayout(self)
        column.setContentsMargins(Space.S, Space.XS, Space.S, Space.S)
        column.addWidget(self.list, 1)
        column.addWidget(self.connection)
        self.set_narrow(False)

    def set_narrow(self, narrow):
        self.setFixedWidth(Size.NAV_NARROW if narrow else Size.NAV_WIDE)
        self.list.set_narrow(narrow)
        self.connection.set_narrow(narrow)
