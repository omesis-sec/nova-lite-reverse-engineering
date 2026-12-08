import subprocess
import sys
import time
import uuid

import pytest
from PySide6.QtWidgets import QApplication

from novalite.ui_painel.single import Listener, may_start

# another process, like the real thing
CLIENT = """
import sys
from PySide6.QtCore import QCoreApplication
from novalite.ui_painel.single import may_start
app = QCoreApplication([])
print(may_start(sys.argv[1], sys.argv[2], lambda pid: pid == int(sys.argv[3])))
"""


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("version,can_leave,starts", [("1", True, False), ("2", True, True), ("2", False, False)])
def test_second_panel(qapp, version, can_leave, starts):
    import os
    name, shown, left = f"NovaLiteTeste-{uuid.uuid4()}", [], []
    listener = Listener("1", lambda: shown.append(1), lambda: can_leave and not left.append(1), name)
    client = subprocess.Popen([sys.executable, "-c", CLIENT, version, name, str(os.getpid())], stdout=subprocess.PIPE, text=True)
    end = time.monotonic() + 20
    while client.poll() is None and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)
    qapp.processEvents()
    listener.server.close()
    assert client.communicate(timeout=5)[0].strip() == str(starts)
    assert bool(shown) != starts and bool(left) == starts


def test_first_panel(qapp):
    assert may_start("1", f"NovaLiteTeste-{uuid.uuid4()}")
