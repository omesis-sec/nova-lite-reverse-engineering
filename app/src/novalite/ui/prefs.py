"""Language and theme."""
import os
from pathlib import Path

from PySide6.QtCore import QSettings

from .. import i18n
from . import theme


def folder():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NovaLitePainel"


def load(directory=None):
    return QSettings(str(Path(directory or folder()) / "settings.ini"), QSettings.Format.IniFormat)


def language(settings):
    """The chosen language, or "" to follow Windows."""
    code = settings.value("language", "")
    return code if code in i18n.LANGUAGES else ""


def theme_mode(settings):
    mode = settings.value("theme", theme.SYSTEM)
    return mode if mode in (theme.LIGHT_MODE, theme.DARK_MODE) else theme.SYSTEM


def apply(settings):
    i18n.set_language(language(settings))
    theme.set_mode(theme_mode(settings))


def set_language(settings, code):
    settings.setValue("language", code)
    settings.sync()             # the other program may read it right away
    i18n.set_language(code)


def set_theme(settings, mode):
    settings.setValue("theme", mode)
    settings.sync()
    theme.set_mode(mode)
