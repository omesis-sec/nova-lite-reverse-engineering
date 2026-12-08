"""Controller state and vibration through Windows' XInput. Reads and rumbles only; nothing is stored on the device."""
import ctypes
import ctypes.wintypes as w
from dataclasses import dataclass

BUTTONS = {"up": 0x0001, "down": 0x0002, "left": 0x0004, "right": 0x0008, "start": 0x0010, "back": 0x0020,
           "l3": 0x0040, "r3": 0x0080, "lb": 0x0100, "rb": 0x0200, "guide": 0x0400, "a": 0x1000, "b": 0x2000,
           "x": 0x4000, "y": 0x8000}


class _Gamepad(ctypes.Structure):
    _fields_ = [("buttons", w.WORD), ("lt", ctypes.c_ubyte), ("rt", ctypes.c_ubyte), ("lx", ctypes.c_short),
                ("ly", ctypes.c_short), ("rx", ctypes.c_short), ("ry", ctypes.c_short)]


class _State(ctypes.Structure):
    _fields_ = [("packet", w.DWORD), ("pad", _Gamepad), ("reserved", w.DWORD)]


class _Vibration(ctypes.Structure):
    _fields_ = [("left", w.WORD), ("right", w.WORD)]


class _Capabilities(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ubyte), ("subtype", ctypes.c_ubyte), ("flags", w.WORD), ("pad", _Gamepad),
                ("vibration", _Vibration)]


@dataclass(frozen=True)
class PadState:
    buttons: frozenset
    lt: float           # 0..1
    rt: float
    left: tuple         # (x, y), -1..1, y up
    right: tuple
    packet: int = 0     # grows each time something changes


_dll = ctypes.WinDLL("xinput1_4")
try:
    _get_state = _dll[100]          # XInputGetStateEx: the documented function leaves out the guide button
except (AttributeError, OSError):
    _get_state = _dll.XInputGetState
_get_state.argtypes = [w.DWORD, ctypes.c_void_p]
_dll.XInputGetCapabilities.argtypes = [w.DWORD, w.DWORD, ctypes.c_void_p]
_dll.XInputSetState.argtypes = [w.DWORD, ctypes.c_void_p]


def _axis(v):
    return max(-1.0, v / 32767)


def get_state(slot):
    s = _State()
    if _get_state(slot, ctypes.byref(s)):
        return None
    p = s.pad
    return PadState(frozenset(n for n, bit in BUTTONS.items() if p.buttons & bit), p.lt / 255, p.rt / 255,
                    (_axis(p.lx), _axis(p.ly)), (_axis(p.rx), _axis(p.ry)), s.packet)


def connected_slots():
    return [i for i in range(4) if get_state(i) is not None]


def has_vibration(slot):
    c = _Capabilities()
    return _dll.XInputGetCapabilities(slot, 0, ctypes.byref(c)) == 0 and bool(c.vibration.left or c.vibration.right)


def vibrate(slot, left, right):
    """Motor strengths 0..1. They keep running until set to zero."""
    v = _Vibration(*(int(max(0.0, min(1.0, x)) * 65535) for x in (left, right)))
    return _dll.XInputSetState(slot, ctypes.byref(v)) == 0
