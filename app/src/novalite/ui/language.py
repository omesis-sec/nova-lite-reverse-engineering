from PySide6.QtCore import Signal

from .. import i18n
from ..i18n import tr
from .controls import ComboBox


class LanguageBox(ComboBox):
    """Each language under its own name."""
    chosen = Signal(str)

    def __init__(self, current):
        super().__init__()
        self.setAccessibleName(tr("Idioma"))
        self.addItem(tr("Idioma do Windows"), "")
        for code, name in i18n.LANGUAGES.items():
            self.addItem(name, code)
        self.setCurrentIndex(self.findData(current))
        self.setFixedWidth(200)
        self.activated.connect(lambda _: self.chosen.emit(self.currentData()))
