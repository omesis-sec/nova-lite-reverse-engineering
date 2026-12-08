import os
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# The original firmware is not part of this project. Tests that need it read a local copy and are skipped without one.
ORIGINAL = Path(os.environ.get("NOVALITE_DONGLE_UFW") or Path(__file__).parents[2] / "originais" / "dongle.ufw")


@pytest.fixture(autouse=True)
def portuguese(monkeypatch):
    """The tests read the source texts, whatever the language of this Windows."""
    from novalite import i18n
    monkeypatch.setattr(i18n, "system_language", lambda: i18n.SOURCE)
    i18n.set_language(i18n.SOURCE)


@pytest.fixture(scope="session")
def original():
    if not ORIGINAL.exists():
        pytest.skip("original dongle firmware not available")
    return ORIGINAL.read_bytes()
