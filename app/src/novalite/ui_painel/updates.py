"""Looks for a new version on GitHub, only when asked to."""
import re
import threading
from urllib.request import urlopen

from PySide6.QtCore import QObject, Signal

from novalite import VERSION

PAGE = "https://github.com/omesis-sec/nova-lite-reverse-engineering/releases/latest"
TIMEOUT = 15
IDLE, BUSY, LATEST, AVAILABLE, FAILED = range(5)


def latest(open_=urlopen):
    """The version of the latest release. The page redirects to it; GitHub's API would refuse people who share an address."""
    with open_(PAGE, timeout=TIMEOUT) as response:
        found = re.search(r"/releases/tag/v(\d+(?:\.\d+)+)$", response.geturl())
    if not found:
        raise ValueError("not a release of this program")
    return found[1]


def is_newer(version, than=VERSION):
    return [int(n) for n in version.split(".")] > [int(n) for n in than.split(".")]


class Updates(QObject):
    changed = Signal()
    _answered = Signal(object)

    def __init__(self, find=latest):
        super().__init__()
        self._find, self.state, self.version = find, IDLE, ""
        self._answered.connect(self._show)

    def check(self):
        if self.state != BUSY:
            self._set(BUSY)
            threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            version = self._find()
            answer = (AVAILABLE if is_newer(version) else LATEST), version
        except Exception:       # no internet, or a page that is not what it was
            answer = FAILED, ""
        try:
            self._answered.emit(answer)
        except RuntimeError:    # the program closed meanwhile
            pass

    def _show(self, answer):
        self._set(*answer)

    def _set(self, state, version=""):
        self.state, self.version = state, version
        self.changed.emit()
