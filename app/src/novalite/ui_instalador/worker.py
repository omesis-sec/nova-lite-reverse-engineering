"""Runs the flashing job in a separate elevated process and follows it through an events file (JSON lines).

Only this worker runs as administrator. It accepts just a UFW path, a DLL path, an events path, the language of its
messages and the target device, and repeats every check itself, so the normal process cannot make it write anything that
is not in the catalog for that device. Without a target it refuses: it never picks one.
"""
import ctypes
import ctypes.wintypes as w
import json
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .. import i18n
from ..device.jl_dll import open_locked
from ..firmware import catalog, flash
from ..i18n import tr

WORKER_FLAG = "--gravar"
MUTEX = "Global\\NovaLiteInstaladorGravacao"
SEE_MASK_NOCLOSEPROCESS, SEE_MASK_NO_CONSOLE, SW_HIDE = 0x40, 0x8000, 0
ERROR_CANCELLED, ERROR_ALREADY_EXISTS, STILL_ACTIVE = 1223, 183, 259
MAX_UFW = 16 * 1024 * 1024


# --- elevated side -----------------------------------------------------------------------------------------------

@contextmanager
def _single_instance():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = w.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, w.BOOL, w.LPCWSTR]
    handle = k32.CreateMutexW(None, True, MUTEX)
    taken = not handle or ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    try:
        if taken:
            raise flash.FlashRefused(tr("Já existe uma gravação em andamento."))
        yield
    finally:
        k32.CloseHandle(w.HANDLE(handle))


def worker_main(args, run=flash.run):
    """args: ufw, dll, events, language, target."""
    ufw, dll, events = (Path(a) for a in args[:3])
    i18n.set_language(args[3])
    target = args[4] if len(args) > 4 else None
    with open(events, "x", encoding="utf-8") as out:        # "x": never overwrites an existing file
        def emit(event):
            out.write(json.dumps({"t": time.time(), **event}, ensure_ascii=False) + "\n")
            out.flush()
        try:
            if target is None:
                raise flash.FlashRefused(tr("O pedido de gravação não diz o aparelho. Nada foi gravado."))
            with _single_instance():
                with open_locked(ufw) as f:
                    data = f.read(MAX_UFW)
                run(target, data, dll, emit)
        except flash.FlashFailed as e:
            emit({"state": "failed", "message": str(e)})
            return 2
        except (flash.FlashRefused, OSError) as e:
            emit({"state": "refused", "message": str(e)})
            return 1
        except Exception as e:      # the window must always learn how it ended
            emit({"state": "failed", "message": tr("Erro inesperado: {error}", error=repr(e))})
            return 3
        emit({"state": "done"})
        return 0


# --- normal side -------------------------------------------------------------------------------------------------

class _ExecuteInfo(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR), ("lpFile", w.LPCWSTR),
                ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR), ("nShow", ctypes.c_int),
                ("hInstApp", w.HINSTANCE), ("lpIDList", ctypes.c_void_p), ("lpClass", w.LPCWSTR),
                ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD), ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]


class Cancelled(RuntimeError):
    """The user said no to the Windows administrator prompt."""


def command(args):
    own = [] if getattr(sys, "frozen", False) else ["-B", "-m", "novalite.ui_painel"]
    exe = Path(sys.executable)
    if own and exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")
    return str(exe), subprocess.list2cmdline([*own, WORKER_FLAG, *map(str, args)])


class ElevatedJob:
    """start(), then poll() until `finished`."""

    def __init__(self, ufw, dll, events, target=catalog.DONGLE):
        self.events_path = Path(events)
        self._args = [ufw, dll, events, i18n.language(), target]
        self._process = None
        self._offset = 0
        self.finished = False

    def start(self):
        exe, params = command(self._args)
        info = _ExecuteInfo()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NO_CONSOLE
        info.lpVerb, info.lpFile, info.lpParameters, info.nShow = "runas", exe, params, SW_HIDE
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            error = ctypes.get_last_error()
            if error == ERROR_CANCELLED:
                raise Cancelled(tr("A permissão de administrador foi negada. Nada foi gravado."))
            raise OSError(error, tr("Não foi possível iniciar a gravação"))
        self._process = info.hProcess

    def _alive(self):
        k32 = ctypes.WinDLL("kernel32")
        k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.c_void_p]
        code = w.DWORD()
        return bool(k32.GetExitCodeProcess(self._process, ctypes.byref(code))) and code.value == STILL_ACTIVE

    def poll(self):
        """New events. If the process ended without saying how, the last one is a synthetic failure."""
        alive = self._alive()       # before reading: events written before the end are never missed
        events = self._read()
        if any(e.get("state") in ("done", "failed", "refused") for e in events):
            self.finished = True
        elif not alive:
            self.finished = True
            events.append({"state": "failed", "message": tr("O processo de gravação terminou sem aviso.")})
        return events

    def _read(self):
        try:
            with open(self.events_path, "rb") as f:
                f.seek(self._offset)
                chunk = f.read()
        except FileNotFoundError:
            return []
        end = chunk.rfind(b"\n") + 1
        self._offset += end
        return [json.loads(line) for line in chunk[:end].splitlines()]
