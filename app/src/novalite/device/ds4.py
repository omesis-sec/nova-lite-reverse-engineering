"""The Nova Lite paired by Bluetooth. It presents itself as a DualShock 4 and sends its buttons and battery without being
asked: this module only listens."""
import threading
import time
import zlib

from . import hid
from .a5 import Battery
from .xinput import PadState

IDS = {(0x054C, 0x09CC), (0x054C, 0x05C4)}
BLUETOOTH = "{00001124-0000-1000-8000-00805f9b34fb}"       # in the path of every Bluetooth HID device
REPORT, FULL, FULL_SIZE = 547, 0x11, 78
SILENCE = 1.5           # seconds; it reports about 60 times per second, even at rest
HAT = ({"up"}, {"up", "right"}, {"right"}, {"right", "down"}, {"down"}, {"down", "left"}, {"left"}, {"left", "up"})
BUTTONS = {"x": 0x0010, "a": 0x0020, "b": 0x0040, "y": 0x0080, "lb": 0x0100, "rb": 0x0200, "back": 0x1000, "start": 0x2000,
           "l3": 0x4000, "r3": 0x8000, "guide": 0x10000}


def find():
    for path in hid.paths():
        if BLUETOOTH in path.lower() and (info := hid.describe(path)) and info[:2] in IDS and info[3] == REPORT:
            return hid.DeviceInfo(path, info[0], info[1])
    return None


def _open(path):
    return hid.HidDevice(path, REPORT, hid.GENERIC_READ)


def _valid(r):
    return len(r) >= FULL_SIZE and r[0] == FULL and zlib.crc32(b"\xa1" + r[:74]) == int.from_bytes(r[74:78], "little")


def is_nova(r):
    """Whether a full report is the Nova Lite's. A real DualShock 4 has a gyroscope, that never reads exactly zero."""
    return _valid(r) and not any(r[15:21])


def battery(r):
    """The level in steps of 10%, or None."""
    level = r[32] & 0x0F if is_nova(r) else 15
    return Battery(level * 10, bool(r[32] & 0x10), exact=False) if level <= 10 else None


def controls(r):
    """The bytes of sticks, buttons and triggers, or None."""
    if r[:1] == b"\x01" and len(r) >= 10:
        data = r[1:10]
    elif _valid(r):
        data = r[3:12]
    else:
        return None
    return data[:6] + bytes([data[6] & 3]) + data[7:]      # without the counter


def pad_state(data, packet=0):
    x, y, rx, ry, *low, lt, rt = data
    bits = int.from_bytes(bytes(low), "little")
    hat = bits & 0x0F
    pressed = {name for name, bit in BUTTONS.items() if bits & bit} | (HAT[hat] if hat < 8 else set())

    def axis(v, flip=1):
        return max(-1.0, min(1.0, flip * (v - (128 if flip > 0 else 127)) / 127))
    return PadState(frozenset(pressed), lt / 255, rt / 255, (axis(x), axis(y, -1)), (axis(rx), axis(ry, -1)), packet)


def read_battery(timeout=0.8, find=find, open_=_open):
    """The battery of a Nova Lite paired by Bluetooth, or None."""
    info = find()
    if info is None:
        return None
    try:
        with open_(info.path) as device:
            end = time.monotonic() + timeout
            while (left := end - time.monotonic()) > 0:
                report = device.read_report(left)
                if report and (level := battery(report)):
                    return level
    except OSError:
        pass
    return None


class Stream:
    """Follows the controller in a thread of its own, until closed or disconnected."""

    def __init__(self, path, open_=_open):
        self.alive, self.nova, self.state = True, False, None
        self._heard, self._path, self._open = time.monotonic(), path, open_
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        last, count = None, 0
        try:
            with self._open(self._path) as device:
                while self.alive:
                    report = device.read_report(0.3)
                    data = controls(report) if report else None
                    if data is None:
                        continue
                    self._heard, self.nova = time.monotonic(), is_nova(report)
                    if data != last:
                        last, count = data, count + 1
                        self.state = pad_state(data, count)
        except OSError:
            pass
        self.alive = False

    @property
    def heard(self):
        """Whether it is still sending (or had no time to start)."""
        return self.alive and time.monotonic() - self._heard < SILENCE

    def close(self):
        self.alive = False
