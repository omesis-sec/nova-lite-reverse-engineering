"""What the programs ask the dongle: identity, USB mode, battery, and whether it has the battery patch."""
import time
from dataclasses import dataclass

from . import a5, hid

WAITING = (0x3537, 0x2106)          # its USB identity while it has no controller; it answers nothing then
PATCHED, ORIGINAL, UNKNOWN = "patched", "original", "unknown"


@dataclass(frozen=True)
class Status:
    connected: bool
    identity: a5.Identity | None = None
    mode: int | None = None
    battery: a5.Battery | None = None
    patch: str = UNKNOWN
    vid: int | None = None
    pid: int | None = None
    bluetooth: bool = False     # the battery came by Bluetooth, not through the dongle


def query(device, command, timeout=0.6, retries=1):
    """The frame answering one of the read-only queries, or None."""
    packet = a5.QUERIES[command]        # KeyError for anything that is not on the list
    for _ in range(retries + 1):
        device.drain()
        device.write(packet)
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            report = device.read(left)
            frame = a5.parse(report) if report else None
            if frame and a5.answers(frame, command):
                return frame
    return None


def read_status(find=hid.find_dongle, open_=hid.HidDevice):
    """Everything at once. A dongle that disappears halfway counts as disconnected."""
    info = find()
    if info is None:
        return Status(False)
    try:
        with open_(info.path) as dev:
            identity = query(dev, a5.CMD_IDENTITY, *((0.3, 0) if (info.vid, info.pid) == WAITING else ()))
            if identity is None:        # it would not answer the other queries either
                return Status(True, vid=info.vid, pid=info.pid)
            mode = query(dev, a5.CMD_MODE)
            battery = query(dev, a5.CMD_BATTERY)
    except OSError:
        return Status(False)
    ident = a5.identity(identity) if identity else None
    if battery is None:
        # The original firmware always refuses this query. Silence, from a dongle that answers others, means the
        # patch relayed it to a controller that is off.
        patch = PATCHED if ident else UNKNOWN
    else:
        patch = ORIGINAL if battery.command == a5.CMD_UNSUPPORTED else PATCHED
    return Status(True, ident, a5.usb_mode(mode) if mode else None, a5.battery(battery) if battery else None, patch,
                  info.vid, info.pid)
