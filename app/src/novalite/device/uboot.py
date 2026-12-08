"""Finds a JieLi device in USB update mode ("UBOOT1.00" disk).

Reads only the description Windows already cached for each drive letter: no access rights, no command to any disk.
"""
import ctypes
import ctypes.wintypes as w
import string
import struct
from dataclasses import dataclass

DONGLE_CHIP, CONTROLLER_CHIP = "BD19", "BR23"
IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
DRIVE_REMOVABLE, DRIVE_FIXED = 2, 3
INVALID_HANDLE = ctypes.c_void_p(-1).value

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = w.HANDLE
_k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
_k32.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, w.DWORD,
                                 ctypes.c_void_p, ctypes.c_void_p]
_k32.CloseHandle.argtypes = [w.HANDLE]
_k32.GetDriveTypeW.argtypes = [w.LPCWSTR]


@dataclass(frozen=True)
class UpdateDevice:
    letter: str
    chip: str       # "BD19" = dongle, "BR23" = controller


def parse_descriptor(buf):
    """(vendor, product) from a STORAGE_DEVICE_DESCRIPTOR."""
    if len(buf) < 20:
        return "", ""

    def text(offset):
        raw = buf[offset:].split(b"\0")[0] if 0 < offset < len(buf) else b""
        return raw.decode("ascii", "replace").strip()
    vendor, product = struct.unpack_from("<II", buf, 12)
    return text(vendor), text(product)


def _describe(letter):
    h = _k32.CreateFileW(f"\\\\.\\{letter}:", 0, 3, None, 3, 0, None)
    if h in (None, INVALID_HANDLE):
        return "", ""
    try:
        query = struct.pack("<III", 0, 0, 0)        # StorageDeviceProperty, PropertyStandardQuery
        out, n = ctypes.create_string_buffer(1024), w.DWORD()
        ok = _k32.DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY, query, len(query), out, len(out), ctypes.byref(n), None)
        return parse_descriptor(out.raw[:n.value]) if ok else ("", "")
    finally:
        _k32.CloseHandle(h)


def find_update_devices():
    found = []
    for letter in string.ascii_uppercase:
        if _k32.GetDriveTypeW(f"{letter}:\\") in (DRIVE_REMOVABLE, DRIVE_FIXED):
            vendor, product = _describe(letter)
            if product.upper().startswith("UBOOT"):
                found.append(UpdateDevice(letter, vendor.upper()))
    return found
