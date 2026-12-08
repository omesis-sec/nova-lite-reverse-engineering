"""Only one panel at a time. Opening it again shows the one already open; opening another version replaces it."""
import ctypes
import ctypes.wintypes as w
import os

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER = "NovaLitePainel"
HERE, LEAVING = b"here", b"leaving "
ANSWER_MS, LEAVE_MS = 2000, 15000
SYNCHRONIZE, WAIT_OBJECT_0 = 0x00100000, 0


def _wait_for_end(pid):
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = w.HANDLE
    k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k32.CloseHandle.argtypes = [w.HANDLE]
    handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return True         # it has already ended
    ended = k32.WaitForSingleObject(handle, LEAVE_MS) == WAIT_OBJECT_0
    k32.CloseHandle(handle)
    return ended


def may_start(version, name=SERVER, wait_for_end=_wait_for_end):
    """False when the same version is open, and was brought to the front. Another version is asked to leave first."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(500):
        return True
    socket.write(version.encode())
    socket.waitForBytesWritten(ANSWER_MS)
    answer = socket.readAll().data() if socket.waitForReadyRead(ANSWER_MS) else b""
    socket.abort()
    return answer.startswith(LEAVING) and wait_for_end(int(answer[len(LEAVING):]))


class Listener(QObject):
    """`show()` brings the window to the front; `leave()` starts closing the program, or returns False if it cannot now."""

    def __init__(self, version, show, leave, name=SERVER):
        super().__init__()
        self.version, self.show, self.leave = version, show, leave
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.server.listen(name)

    def _connected(self):
        while connection := self.server.nextPendingConnection():
            connection.disconnected.connect(connection.deleteLater)
            connection.readyRead.connect(lambda c=connection: self._asked(c))

    def _asked(self, connection):
        other = connection.readAll().data().decode("ascii", "replace")
        leaving = other != self.version and self.leave()
        connection.write(LEAVING + str(os.getpid()).encode() if leaving else HERE)
        connection.flush()
        if not leaving:
            self.show()
