"""What the programs ask the dongle: identity, USB mode, battery, and whether it has the battery patch.

The controller by cable has the same USB identities and vendor interface as the dongle, and the dongle's queries are not
harmless to it: its FA changes RAM (re/perfil_controle/t70c_caminhos.md, 4). So each interface is first asked one D3, which
both answer safely: the controller with its data, the dongle with "unsupported" (FF D3). Only a dongle gets the queries.
Source: re/perfil_controle/aparelho/RESULTADO.md, 5. The controller by cable is asked its battery (04), and only that, when
no dongle tells it.
"""
import threading
import time
from dataclasses import dataclass, replace

from ..log import failures
from . import a5, hid, profile

WAITING = (0x3537, 0x2106)          # its USB identity while it has no controller; it answers nothing then
PATCHED, ORIGINAL, UNKNOWN = "patched", "original", "unknown"
DONGLE, CABLE = "dongle", "cable"   # what an interface turned out to be
CLASSIFY_TIMEOUT = 0.3              # both answered the D3 within 16 ms
CHARGING_OVER = 120                 # the highest level by cable taken as 100% while charging: 4.38 V on the linear scale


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
    cable: bool = False         # the controller is plugged in by cable; it is asked only the D3 that tells it apart and 04
    wired: bool = False         # the battery came by cable, not through the dongle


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


def cable_battery(device, timeout=0.6, retries=1):
    """The battery of the controller by cable (04), or None. A 04 it sends unasked is as good as the answer: it is the same
    frame. The reports already queued are read, not discarded: the handle has just been opened, so they are fresh.

    It takes the lock of the profile's session, so this 04 never falls between the fragments of a D7."""
    packet = a5.CONTROLLER_QUERIES[a5.CMD_BATTERY]
    with profile._one_at_a_time:
        for _ in range(retries + 1):
            device.write(packet)
            end = time.monotonic() + timeout
            while (left := end - time.monotonic()) > 0:
                report = device.read(left)
                frame = a5.parse(report) if report else None
                if frame and a5.answers(frame, a5.CMD_BATTERY):
                    return _charging_over(frame) or a5.battery(frame)   # None for "unsupported" or a level out of range
    return None


def _charging_over(frame):
    """While charging, the level is the voltage on the linear scale, with no limit (A5_SPEC.md, 5): over 4.2 V it passes 100.
    That is shown as 100%, charging."""
    data = frame.data
    if frame.command == a5.CMD_BATTERY and len(data) == 2 and 100 < data[0] <= CHARGING_OVER and data[1] == 1:
        return a5.Battery(100, True)
    return None


def classify(device, timeout=CLASSIFY_TIMEOUT):
    """DONGLE, CABLE or None: no answer, from a dongle without its controller or a device not ready yet. Sends one D3."""
    device.drain()
    device.write(a5.CONTROLLER_QUERIES[a5.CMD_CAPACITY])
    end = time.monotonic() + timeout
    while (left := end - time.monotonic()) > 0:
        report = device.read(left)
        frame = a5.parse(report) if report else None
        if frame and a5.answers(frame, a5.CMD_CAPACITY):      # anything else, such as a 04 the patch relays, is skipped
            return DONGLE if frame.command == a5.CMD_UNSUPPORTED else CABLE
    return None


class Kinds:
    """What each interface turned out to be, by its path, while it stays on the USB. The panel and the installer read
    from their own threads."""

    def __init__(self):
        self._known, self._lock = {}, threading.Lock()

    def keep(self, paths):
        """Forgets every interface that is not in `paths`: one that comes back is asked again."""
        paths = set(paths)
        with self._lock:
            for path in set(self._known) - paths:
                del self._known[path]

    def get(self, path):
        with self._lock:
            return self._known.get(path)

    def set(self, path, kind):
        with self._lock:
            self._known[path] = kind


KINDS = Kinds()


def classified(found, open_=hid.HidDevice, kinds=KINDS):
    """(interface, kind) for each of `found`, asking the D3 only of those not known yet. Kind None: no answer."""
    found = tuple(found or ())
    kinds.keep(info.path for info in found)
    out = []
    for info in found:
        kind = kinds.get(info.path)
        if kind is None:
            try:
                with open_(info.path) as dev:
                    kind = classify(dev)
            except OSError:         # it left the USB
                failures.failed("Telling the controller from the dongle")
                continue
            failures.worked("Telling the controller from the dongle")
            if kind:
                kinds.set(info.path, kind)
        out.append((info, kind))
    return out


def find_controller(find=hid.candidates, open_=hid.HidDevice, kinds=KINDS):
    """The controller's vendor interface by cable, or None."""
    return next((info for info, kind in classified(find(), open_, kinds) if kind == CABLE), None)


def read_status(find=hid.candidates, open_=hid.HidDevice, kinds=KINDS):
    """Everything at once. The dongle is read as always; when it gives no battery and the controller is by cable, the
    battery comes from the cable (`wired`). A dongle that disappears halfway counts as disconnected."""
    found = classified(find(), open_, kinds)
    status = _from_dongle(found, open_)
    cable = next((info for info, kind in found if kind == CABLE), None)
    if status.battery is not None or cable is None:
        return status
    try:
        with open_(cable.path) as dev:
            battery = cable_battery(dev)
    except OSError:         # it left the USB
        failures.failed("Reading the battery by cable")
        return status
    if battery is None:
        failures.failed("Reading the battery by cable", exc_info=False)
        return status
    failures.worked("Reading the battery by cable")
    return replace(status, battery=battery, wired=True)


def _from_dongle(found, open_):
    cable = any(kind == CABLE for _, kind in found)
    info = next((info for info, kind in found if kind == DONGLE), None)
    if info is None:
        # One that did not answer the D3 is a dongle without its controller, or not ready yet: it is asked again next time.
        silent = next((info for info, kind in found if kind is None), None)
        return Status(True, vid=silent.vid, pid=silent.pid, cable=cable) if silent else Status(False, cable=cable)
    try:
        with open_(info.path) as dev:
            identity = query(dev, a5.CMD_IDENTITY, *((0.3, 0) if (info.vid, info.pid) == WAITING else ()))
            if identity is None:        # it would not answer the other queries either
                return Status(True, vid=info.vid, pid=info.pid, cable=cable)
            mode = query(dev, a5.CMD_MODE)
            battery = query(dev, a5.CMD_BATTERY)
    except OSError:
        failures.failed("Reading the dongle")
        return Status(False, cable=cable)
    failures.worked("Reading the dongle")
    ident = a5.identity(identity) if identity else None
    if battery is None:
        # The original firmware always refuses this query. Silence, from a dongle that answers others, means the
        # patch relayed it to a controller that is off.
        patch = PATCHED if ident else UNKNOWN
    else:
        patch = ORIGINAL if battery.command == a5.CMD_UNSUPPORTED else PATCHED
    return Status(True, ident, a5.usb_mode(mode) if mode else None, a5.battery(battery) if battery else None, patch,
                  info.vid, info.pid, cable=cable)
