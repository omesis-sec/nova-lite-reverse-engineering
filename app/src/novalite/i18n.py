"""Languages. The source texts are in Portuguese; `lang/<code>.py` holds each translation.

`tr(text, **values)` gives the text in the current language with its {values} filled in. `mark(text)` only tags a text that
is translated later, where it is shown. Qt is not imported here: the elevated worker uses this too.
"""
import ctypes

from . import lang

SOURCE = "pt"
LANGUAGES = {"pt": "Português (Brasil)", "en": "English", "es": "Español", "de": "Deutsch", "zh": "简体中文"}
_WINDOWS = {0x16: "pt", 0x09: "en", 0x0A: "es", 0x07: "de", 0x04: "zh"}        # primary language identifiers
_code, _texts = SOURCE, {}


def system_language():
    return _WINDOWS.get(ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF, "en")


def set_language(code):
    """A code from LANGUAGES. Anything else means the language of Windows."""
    global _code, _texts
    _code = code if code in LANGUAGES else system_language()
    _texts = {} if _code == SOURCE else texts(_code)


def texts(code):
    return getattr(lang, code).TEXTS


def language():
    return _code


def tr(text, **values):
    text = _texts.get(text, text)
    return text.format(**values) if values else text


def mark(text):
    return text
