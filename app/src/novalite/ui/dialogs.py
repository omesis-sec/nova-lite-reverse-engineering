"""Questions and warnings. Buttons say what they do."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from ..i18n import tr
from . import theme
from .controls import Button, Text
from .tokens import Space


class Dialog(QDialog):
    def __init__(self, parent, title, message, accept, reject=None, kind="primary"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(400)
        column = QVBoxLayout(self)
        column.setContentsMargins(Space.XL, Space.L, Space.XL, Space.XL - 4)
        column.setSpacing(Space.S)
        column.addWidget(Text(title, "subtitle"))
        body = Text(message, tone=2)
        body.setMaximumWidth(420)
        column.addWidget(body)
        column.addSpacing(Space.L)
        row = QHBoxLayout()
        row.setSpacing(Space.S)
        row.addStretch()
        self.yes = Button(accept, self.accept, kind=kind)
        self.no = Button(reject, self.reject) if reject else None
        for b in filter(None, (self.yes, self.no)):
            row.addWidget(b)
        safe = self.no or self.yes          # Enter never confirms something destructive
        safe.setDefault(True)
        safe.setFocus()
        self.yes.setAutoDefault(safe is self.yes)
        column.addLayout(row)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

    def showEvent(self, event):
        super().showEvent(event)
        theme.paint_title_bar(self)


def confirm(parent, title, message, accept, kind="danger"):
    return Dialog(parent, title, message, accept, tr("Cancelar"), kind).exec() == QDialog.DialogCode.Accepted


def warn(parent, title, message):
    Dialog(parent, title, message, tr("Entendi")).exec()
