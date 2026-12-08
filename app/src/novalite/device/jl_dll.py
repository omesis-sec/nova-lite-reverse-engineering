"""JieLi's firmware upgrade DLL, loaded from the user's own copy of the official updater. Never distributed here."""
import ctypes
import ctypes.wintypes as w
import hashlib
import msvcrt
import os
import time
from pathlib import Path

from ..i18n import tr

DLL_NAME = "jl_firmware_upgrade_x64.dll"
DLL_SHA256 = "5e8270ba8cf3aeb38e83c72125e8dfc07bf984f259db60deb4bb274218985190"     # version 1.6
LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x800
GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING = 0x80000000, 1, 3
INVALID_HANDLE = ctypes.c_void_p(-1).value
# The DLL hands each call to a thread of its own, which clears the "new call" signal only after announcing that the previous
# call ended. A call made in between is lost, and the DLL waits for it forever.
SETTLE = 0.25

Progress = ctypes.CFUNCTYPE(None, ctypes.c_uint32)


class DllError(RuntimeError):
    pass


def open_locked(path):
    """Opens for reading while denying every other process write or delete access, so a checked file stays checked."""
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.restype = w.HANDLE
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    h = create(str(path), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0, None)
    if h in (None, INVALID_HANDLE):
        raise OSError(ctypes.get_last_error(), tr("Não foi possível abrir {path}", path=path))
    return os.fdopen(msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY), "rb")


def is_known_dll(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest() == DLL_SHA256
    except OSError:
        return False


def locate(folder):
    """The supported DLL in a folder the user picked (or one level below), or None."""
    folder = Path(folder)
    for path in (folder / DLL_NAME, *sorted(folder.glob(f"*/{DLL_NAME}"))):
        if is_known_dll(path):
            return path
    return None


class JieliUpgrader:
    """Call order: load(ufw bytes), device_ids(letter), upgrade(letter, callback)."""

    def __init__(self, path):
        path = Path(path).resolve()
        self._lock = open_locked(path)
        if hashlib.sha256(self._lock.read()).hexdigest() != DLL_SHA256:
            self._lock.close()
            raise DllError(tr("Esta não é a versão conhecida da ferramenta de gravação"))
        dll = ctypes.CDLL(str(path), winmode=LOAD_LIBRARY_SEARCH_SYSTEM32)
        c = ctypes
        for name, args in {
            "JL_loadUfwData": [c.c_char_p, c.c_uint32],
            "JL_getUfwPidVid": [c.c_char_p, c.c_uint32, c.c_char_p, c.c_uint32],
            "JL_queryDevicePidVid": [c.c_char, c.c_char_p, c.c_uint32, c.c_char_p, c.c_uint32],
            # drive letter, erase the whole flash, reset when done, progress callback
            "JL_upgradeDevice": [c.c_char, c.c_bool, c.c_bool, Progress],
        }.items():
            f = getattr(dll, name)
            f.argtypes, f.restype = args, c.c_int
        self._dll = dll
        self._data = None

    def load(self, data):
        """Loads the package and returns its (pid, vid)."""
        self._data = data       # the DLL may keep the pointer
        self._call("JL_loadUfwData", data, len(data))
        return self._ids("JL_getUfwPidVid")

    def device_ids(self, letter):
        return self._ids("JL_queryDevicePidVid", letter.encode("ascii"))

    def upgrade(self, letter, on_progress):
        """Writes the loaded package. Blocks until done; raises DllError if the DLL reports a failure."""
        callback = Progress(on_progress)
        self._call("JL_upgradeDevice", letter.encode("ascii"), False, True, callback)

    def _ids(self, name, *prefix):
        pid, vid = ctypes.create_string_buffer(32), ctypes.create_string_buffer(32)
        self._call(name, *prefix, pid, 32, vid, 32)
        return pid.value, vid.value

    def _call(self, name, *args):
        time.sleep(SETTLE)
        code = getattr(self._dll, name)(*args)
        if code != 0:
            raise DllError(tr("{name} devolveu o erro {code}", name=name, code=code))
