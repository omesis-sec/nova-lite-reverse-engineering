"""Applies the tokens to Qt and to the Windows title bar, and follows the light or dark choice.

Widgets that paint themselves ask `colors()` while painting. Qt repaints them when the palette changes, so a theme change
needs nothing else from them.
"""
import ctypes
import winreg

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from .tokens import DARK, LIGHT, TYPE, Radius, Size

SYSTEM, LIGHT_MODE, DARK_MODE = "system", "light", "dark"
_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_SPI_GETCLIENTAREAANIMATION = 0x1042
_DWMWA_BORDER_COLOR, _DWMWA_CAPTION_COLOR, _DWMWA_TEXT_COLOR = 34, 35, 36
_animations = None


def taskbar_is_light():
    """The taskbar has its own light/dark setting, apart from the one for apps."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
            return bool(winreg.QueryValueEx(key, "SystemUsesLightTheme")[0])
    except OSError:
        return False


def is_dark():
    return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def colors():
    return DARK if is_dark() else LIGHT


def set_mode(mode):
    """`system`, `light` or `dark`."""
    QApplication.styleHints().setColorScheme({LIGHT_MODE: Qt.ColorScheme.Light, DARK_MODE: Qt.ColorScheme.Dark}.get(
        mode, Qt.ColorScheme.Unknown))


def duration(ms):
    """`ms`, or 0 when the user turned animations off in Windows."""
    global _animations
    if _animations is None:
        on = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(_SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(on), 0)
        _animations = bool(on.value)
    return ms if _animations else 0


def font(style="body"):
    families, size, weight = TYPE[style]
    f = QFont()
    f.setFamilies(list(families))
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setFeature(QFont.Tag("tnum"), 1)         # digits of equal width, so values do not wobble while they change
    if size >= 18:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 97.5 if size >= 48 else 99)
    return f


def setup(app):
    """Once per program, right after creating the application."""
    app.setStyle("Fusion")
    app.setFont(font())
    apply()
    app.styleHints().colorSchemeChanged.connect(lambda *_: apply())


def apply():
    app, c, role = QApplication.instance(), colors(), QPalette.ColorRole
    palette = QPalette()
    for r, color in ((role.Window, c.canvas), (role.Base, c.layer), (role.AlternateBase, c.canvas), (role.Button, c.control),
                     (role.WindowText, c.ink), (role.Text, c.ink), (role.ButtonText, c.ink), (role.Highlight, c.charge),
                     (role.Accent, c.charge), (role.HighlightedText, c.on_charge), (role.PlaceholderText, c.ink_3),
                     (role.ToolTipBase, c.raised), (role.ToolTipText, c.ink), (role.Mid, c.line_strong)):
        palette.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, r, QColor(c.ink_off))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(c))
    for window in app.topLevelWidgets():
        if window.isWindow() and window.isVisible():
            paint_title_bar(window)


def paint_title_bar(window):
    """Gives the native title bar the color of the window (Windows 11; older versions ignore it)."""
    if QApplication.platformName() != "windows":
        return
    c = colors()
    for attribute, color in ((_DWMWA_CAPTION_COLOR, c.canvas), (_DWMWA_TEXT_COLOR, c.ink_2), (_DWMWA_BORDER_COLOR, c.line_strong)):
        q = QColor(color)
        value = ctypes.c_uint32(q.red() | q.green() << 8 | q.blue() << 16)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(window.winId())), attribute, ctypes.byref(value), 4)


def stylesheet(c):
    """Only for stock Qt widgets. Widgets in `controls` paint themselves."""
    return f"""
    QLabel[tone="2"] {{ color: {c.ink_2}; }}
    QLabel[tone="3"] {{ color: {c.ink_3}; }}
    QScrollArea, QScrollArea > QWidget > #scrolled {{ background: transparent; border: none; }}

    QLineEdit, QSpinBox, QComboBox {{ background: {c.inset}; color: {c.ink}; border: 1px solid {c.line_strong};
        border-radius: {Radius.CONTROL}px; min-height: {Size.CONTROL - 2}px; padding: 0 10px;
        selection-background-color: {c.charge}; selection-color: {c.on_charge}; }}
    QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ border-color: {c.edge}; }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {c.charge}; }}
    QSpinBox:disabled, QComboBox:disabled {{ color: {c.ink_off}; border-color: {c.line}; background: transparent; }}
    QSpinBox::up-button, QSpinBox::down-button {{ background: transparent; border: none; width: 24px;
        subcontrol-origin: border; }}
    QSpinBox::up-button {{ subcontrol-position: top right; }}
    QSpinBox::down-button {{ subcontrol-position: bottom right; }}
    QSpinBox::up-arrow, QSpinBox::down-arrow, QComboBox::down-arrow {{ image: none; }}
    QComboBox::drop-down {{ border: none; width: 28px; }}
    QComboBox QAbstractItemView {{ background: {c.raised}; border: 1px solid {c.line_strong}; outline: none; padding: 4px;
        selection-background-color: {c.selected}; selection-color: {c.ink}; }}

    QSlider {{ min-height: 24px; }}
    QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {c.line_strong}; }}
    QSlider::sub-page:horizontal {{ border-radius: 2px; background: {c.charge}; }}
    QSlider::handle:horizontal {{ width: 10px; height: 10px; margin: -7px 0; border-radius: 9px; background: {c.charge};
        border: 4px solid {c.raised}; }}
    QSlider::handle:horizontal:hover {{ border-width: 3px; width: 12px; height: 12px; }}
    QSlider::handle:horizontal:focus {{ border-color: {c.line_strong}; }}

    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {c.line_strong}; border-radius: 3px; min-height: 32px; margin: 3px; }}
    QScrollBar::handle:vertical:hover {{ background: {c.edge}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none;
        height: 0; width: 0; }}

    QMenu {{ background: {c.raised}; border: 1px solid {c.line_strong}; border-radius: 8px; padding: 4px; }}
    QMenu::item {{ color: {c.ink}; padding: 7px 28px 7px 10px; border-radius: {Radius.SMALL}px; }}
    QMenu::icon {{ padding-left: 8px; }}
    QMenu::item:selected {{ background: {c.raised_hover}; }}
    QMenu::separator {{ height: 1px; background: {c.line}; margin: 4px 0; }}
    QToolTip {{ background: {c.raised}; color: {c.ink}; border: 1px solid {c.line_strong}; padding: 5px 8px; }}
    """
