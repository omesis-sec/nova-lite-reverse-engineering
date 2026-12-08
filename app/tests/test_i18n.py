import ast
import re
from pathlib import Path

import pytest

from novalite import i18n

SOURCES = Path(i18n.__file__).parent
CODES = [c for c in i18n.LANGUAGES if c != i18n.SOURCE]


def used():
    """Every text given to tr() or mark()."""
    found = set()
    for path in SOURCES.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "mark"):
                if isinstance(node.args[0], ast.Constant):
                    found.add(node.args[0].value)
    return found


@pytest.mark.parametrize("code", CODES)
def test_every_text_is_translated_and_none_is_left_over(code):
    assert set(i18n.texts(code)) == used()


@pytest.mark.parametrize("code", CODES)
def test_translations_keep_the_values(code):
    for source, text in i18n.texts(code).items():
        assert text and sorted(re.findall(r"{\w*}", source)) == sorted(re.findall(r"{\w*}", text)), source


def test_unknown_language_follows_windows(monkeypatch):
    monkeypatch.setattr(i18n, "system_language", lambda: "de")
    i18n.set_language("xx")
    assert i18n.language() == "de" and i18n.tr("Bateria") == "Akku"
    i18n.set_language("en")
    assert i18n.tr("Aviso em {percent}%", percent=15) == "Alert at 15%"


def test_worker_speaks_the_chosen_language():
    from novalite.ui_instalador.worker import ElevatedJob
    i18n.set_language("es")
    assert ElevatedJob("a", "b", "c")._args[-1] == "es"
