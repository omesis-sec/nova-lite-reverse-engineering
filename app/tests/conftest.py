import os
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# The original firmware is not part of this project. Tests that need it read a local copy and are skipped without one.
ORIGINAL = Path(os.environ.get("NOVALITE_DONGLE_UFW") or Path(__file__).parents[2] / "originais" / "dongle.ufw")
CONTROLLER_ORIGINAL = Path(os.environ.get("NOVALITE_CONTROLLER_UFW") or ORIGINAL.parent / "ctrl.ufw")


@pytest.fixture(autouse=True)
def portuguese(monkeypatch):
    """The tests read the source texts, whatever the language of this Windows."""
    from novalite import i18n
    monkeypatch.setattr(i18n, "system_language", lambda: i18n.SOURCE)
    i18n.set_language(i18n.SOURCE)


@pytest.fixture(autouse=True)
def own_folder(monkeypatch, tmp_path):
    """Nothing is read from or written to the real data of the program."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


@pytest.fixture(autouse=True)
def no_controller(monkeypatch):
    """A window shown a controller by cable never looks for the real one: each test gives its own fake."""
    from novalite.device.profile import SessionError
    from novalite.ui_painel.pages import adjust, firmware

    def refuse():
        raise SessionError("No controller in the tests")
    monkeypatch.setattr(adjust, "open_controller", refuse)
    monkeypatch.setattr(firmware, "read_controller", refuse)


@pytest.fixture(autouse=True)
def no_close_question(monkeypatch):
    """The question of the window's X waits for a person: unless a test answers it, it is closed at once (cancel)."""
    from PySide6.QtWidgets import QDialog

    from novalite.ui_painel.app import CloseQuestion
    monkeypatch.setattr(CloseQuestion, "exec", lambda self: QDialog.DialogCode.Rejected)


@pytest.fixture(scope="session")
def original():
    if not ORIGINAL.exists():
        pytest.skip("original dongle firmware not available")
    return ORIGINAL.read_bytes()


@pytest.fixture(scope="session")
def controller_original():
    if not CONTROLLER_ORIGINAL.exists():
        pytest.skip("original controller firmware not available")
    return CONTROLLER_ORIGINAL.read_bytes()
