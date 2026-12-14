"""Windows HID access to the vendor interface (usage page 0xFF7A, 64-byte reports) of the dongle and of the controller by
cable, with real timeouts."""
import ctypes
import ctypes.wintypes as w
import time
from ctypes import byref, sizeof
from dataclasses import dataclass

USAGE_PAGE = 0xFF7A
REPORT = 65         # report ID 0 + 64 bytes
# Every identity the dongle takes, by USB mode: XInput, XInput (GameSir), DInput, Switch, detection. The controller by cable
# takes the same ones, with the same interfaces (re/perfil_controle/aparelho/RESULTADO.md).
DONGLE_IDS = {(0x045E, 0x028E), (0x3537, 0x1040), (0x3537, 0x1041), (0x057E, 0x2009), (0x3537, 0x2106)}

GENERIC_READ, GENERIC_WRITE, GENERIC_READ_WRITE, SHARE_READ_WRITE, OPEN_EXISTING, FILE_FLAG_OVERLAPPED = 0x80000000, 0x40000000, 0xC0000000, 3, 3, 0x40000000
DIGCF_PRESENT_DEVICEINTERFACE = 0x12
ERROR_IO_PENDING, WAIT_OBJECT_0 = 997, 0
INVALID_HANDLE = ctypes.c_void_p(-1).value
HIDP_STATUS_SUCCESS = 0x110000

_hid = ctypes.WinDLL("hid")
_setup = ctypes.WinDLL("setupapi", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]


class _InterfaceData(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("guid", _GUID), ("flags", w.DWORD), ("reserved", ctypes.c_void_p)]


class _Attributes(ctypes.Structure):
    _fields_ = [("size", w.ULONG), ("vid", w.USHORT), ("pid", w.USHORT), ("version", w.USHORT)]


class _Caps(ctypes.Structure):
    _fields_ = [("usage", w.USHORT), ("usage_page", w.USHORT), ("input_len", w.USHORT), ("output_len", w.USHORT),
                ("feature_len", w.USHORT), ("rest", w.USHORT * 27)]


class _Overlapped(ctypes.Structure):
    _fields_ = [("internal", ctypes.c_void_p), ("internal_high", ctypes.c_void_p), ("offset", w.DWORD),
                ("offset_high", w.DWORD), ("event", w.HANDLE)]


def _proto(lib, name, res, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = res, args


_P = ctypes.c_void_p
_proto(_hid, "HidD_GetHidGuid", None, _P)
_proto(_hid, "HidD_GetAttributes", w.BOOLEAN, w.HANDLE, _P)
_proto(_hid, "HidD_GetPreparsedData", w.BOOLEAN, w.HANDLE, _P)
_proto(_hid, "HidD_FreePreparsedData", w.BOOLEAN, _P)
_proto(_hid, "HidP_GetCaps", w.LONG, _P, _P)
_proto(_setup, "SetupDiGetClassDevsW", _P, _P, w.LPCWSTR, w.HWND, w.DWORD)
_proto(_setup, "SetupDiEnumDeviceInterfaces", w.BOOL, _P, _P, _P, w.DWORD, _P)
_proto(_setup, "SetupDiGetDeviceInterfaceDetailW", w.BOOL, _P, _P, _P, w.DWORD, _P, _P)
_proto(_setup, "SetupDiDestroyDeviceInfoList", w.BOOL, _P)
_proto(_k32, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD, _P, w.DWORD, w.DWORD, w.HANDLE)
_proto(_k32, "CloseHandle", w.BOOL, w.HANDLE)
_proto(_k32, "CreateEventW", w.HANDLE, _P, w.BOOL, w.BOOL, w.LPCWSTR)
_proto(_k32, "ResetEvent", w.BOOL, w.HANDLE)
_proto(_k32, "ReadFile", w.BOOL, w.HANDLE, _P, w.DWORD, _P, _P)
_proto(_k32, "WriteFile", w.BOOL, w.HANDLE, _P, w.DWORD, _P, _P)
_proto(_k32, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
_proto(_k32, "GetOverlappedResult", w.BOOL, w.HANDLE, _P, _P, w.BOOL)
_proto(_k32, "CancelIoEx", w.BOOL, w.HANDLE, _P)


class HidError(OSError):
    pass


@dataclass(frozen=True)
class DeviceInfo:
    path: str
    vid: int
    pid: int


def paths():
    guid = _GUID()
    _hid.HidD_GetHidGuid(byref(guid))
    devs = _setup.SetupDiGetClassDevsW(byref(guid), None, None, DIGCF_PRESENT_DEVICEINTERFACE)
    if devs in (None, INVALID_HANDLE):
        return
    try:
        index = 0
        while True:
            data = _InterfaceData()
            data.cbSize = sizeof(data)
            if not _setup.SetupDiEnumDeviceInterfaces(devs, None, byref(guid), index, byref(data)):
                return
            index += 1
            need = w.DWORD()
            _setup.SetupDiGetDeviceInterfaceDetailW(devs, byref(data), None, 0, byref(need), None)
            if need.value < 8:
                continue
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(w.DWORD))[0] = 8        # sizeof(SP_DEVICE_INTERFACE_DETAIL_DATA_W) on x64
            if _setup.SetupDiGetDeviceInterfaceDetailW(devs, byref(data), buf, need, None, None):
                yield ctypes.wstring_at(ctypes.addressof(buf) + 4)
    finally:
        _setup.SetupDiDestroyDeviceInfoList(devs)


def describe(path):
    """(vid, pid, usage page, input length, output length) without read or write access, or None."""
    h = _k32.CreateFileW(path, 0, SHARE_READ_WRITE, None, OPEN_EXISTING, 0, None)
    if h in (None, INVALID_HANDLE):
        return None
    try:
        attr = _Attributes()
        attr.size = sizeof(attr)
        pre = ctypes.c_void_p()
        if not _hid.HidD_GetAttributes(h, byref(attr)) or not _hid.HidD_GetPreparsedData(h, byref(pre)):
            return None
        caps = _Caps()
        ok = _hid.HidP_GetCaps(pre, byref(caps)) == HIDP_STATUS_SUCCESS
        _hid.HidD_FreePreparsedData(pre)
        return (attr.vid, attr.pid, caps.usage_page, caps.input_len, caps.output_len) if ok else None
    finally:
        _k32.CloseHandle(h)


def candidates():
    """Every vendor interface that may be the dongle or the controller by cable, without talking to them.

    Both the USB identity and the report layout must match. Only an answer tells the two apart (`dongle.classify`)."""
    found = []
    for path in paths():
        info = describe(path)
        if info and (info[0], info[1]) in DONGLE_IDS and info[2:] == (USAGE_PAGE, REPORT, REPORT):
            found.append(DeviceInfo(path, info[0], info[1]))
    return tuple(found)


class HidDevice:
    """One open interface. Not thread-safe: use it from a single thread."""

    def __init__(self, path, size=REPORT, access=GENERIC_READ_WRITE):
        self._size = size
        self._h = _k32.CreateFileW(path, access, SHARE_READ_WRITE, None, OPEN_EXISTING,
                                   FILE_FLAG_OVERLAPPED, None)
        if self._h in (None, INVALID_HANDLE):
            self._h = None
            raise HidError(ctypes.get_last_error(), "Não foi possível abrir o dongle ou o controle")
        self._event = _k32.CreateEventW(None, True, False, None)

    def close(self):
        if self._h is not None:
            _k32.CloseHandle(self._h)
            _k32.CloseHandle(self._event)
            self._h = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _transfer(self, func, buf, size, timeout):
        """Bytes transferred, or None on timeout. Always leaves no I/O pending on `buf`."""
        ov = _Overlapped()
        ov.event = self._event
        _k32.ResetEvent(self._event)
        done = w.DWORD()
        if not func(self._h, buf, size, None, byref(ov)):
            error = ctypes.get_last_error()
            if error != ERROR_IO_PENDING:
                raise HidError(error, "Falha na comunicação com o dongle ou o controle")
            if _k32.WaitForSingleObject(self._event, max(0, int(timeout * 1000))) != WAIT_OBJECT_0:
                _k32.CancelIoEx(self._h, byref(ov))
                # It may have completed just before the cancel; wait so the kernel is done with buf and ov.
                return done.value if _k32.GetOverlappedResult(self._h, byref(ov), byref(done), True) else None
        if not _k32.GetOverlappedResult(self._h, byref(ov), byref(done), True):
            raise HidError(ctypes.get_last_error(), "Falha na comunicação com o dongle ou o controle")
        return done.value

    def write(self, packet, timeout=1.0):
        self.write_report(b"\0" + bytes(packet), timeout)

    def write_report(self, report, timeout):
        """One report, that starts with its ID byte."""
        if self._transfer(_k32.WriteFile, bytes(report).ljust(self._size, b"\0"), self._size, timeout) is None:
            raise HidError(0, "O dongle ou o controle não aceitou o comando a tempo")

    def read(self, timeout):
        """One report without its ID byte, or None on timeout."""
        report = self.read_report(timeout)
        return report[1:] if report else None

    def read_report(self, timeout):
        """One report, or None on timeout."""
        buf = ctypes.create_string_buffer(self._size)
        n = self._transfer(_k32.ReadFile, buf, self._size, timeout)
        return buf.raw[:n] if n else None

    def drain(self):
        """Discards reports that were already queued."""
        end = time.monotonic() + 0.2
        while time.monotonic() < end and self.read(0) is not None:
            pass
