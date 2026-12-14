"""The Nova Lite paired by Bluetooth. It presents itself as a DualShock 4 and sends its buttons and battery without being
asked. The only thing that this module sends is the vibration."""
import logging
import threading
import time
import zlib

from ..log import failures
from . import hid
from .a5 import Battery
from .xinput import PadState

log = logging.getLogger(__name__)

IDS = {(0x054C, 0x09CC), (0x054C, 0x05C4)}
BLUETOOTH = "{00001124-0000-1000-8000-00805f9b34fb}"       # in the path of every Bluetooth HID device
REPORT, FULL, FULL_SIZE = 547, 0x11, 78
VIBRATE_TIMEOUT = 0.3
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


def _send(path, report):
    """The length that Windows asks for is that of the longest report."""
    info = hid.describe(path)
    if info is None or info[4] < FULL_SIZE:
        raise OSError("not there")
    with hid.HidDevice(path, info[4], hid.GENERIC_WRITE) as device:
        device.write_report(report, VIBRATE_TIMEOUT)


def vibration(left, right):
    """The report that sets both motors, from 0 to 1, and nothing else (not the lights of a real DualShock 4)."""
    r = bytearray(FULL_SIZE)
    r[:4] = FULL, 0xC0, 0, 0x01
    r[6], r[7] = round(right * 255), round(left * 255)
    r[74:78] = zlib.crc32(b"\xa2" + r[:74]).to_bytes(4, "little")
    return bytes(r)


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
                    failures.worked("Reading the battery by Bluetooth")
                    return level
    except OSError:
        failures.failed("Reading the battery by Bluetooth")
        return None
    failures.worked("Reading the battery by Bluetooth")
    return None


class Stream:
    """Follows the controller in a thread of its own, until closed or disconnected."""

    def __init__(self, path, open_=_open, send=_send):
        self.alive, self.nova, self.state = True, False, None
        self._heard, self._path, self._open, self._send = time.monotonic(), path, open_, send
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
        except OSError as e:
            if self.alive:          # not closed by the panel: the controller went away, or something failed
                log.info("Bluetooth input stopped: %s", e)
        self.alive = False

    @property
    def heard(self):
        """Whether it is still sending (or had no time to start)."""
        return self.alive and time.monotonic() - self._heard < SILENCE

    def vibrate(self, left, right):
        """Only the Nova Lite. Without a new order, it stops by itself after 10 seconds."""
        if not self.nova:
            return False
        try:
            self._send(self._path, vibration(left, right))
        except OSError:
            failures.failed("Vibration by Bluetooth")
            return False
        failures.worked("Vibration by Bluetooth")
        return True

    def close(self):
        self.alive = False
