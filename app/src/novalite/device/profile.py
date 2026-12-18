"""The controller's 240-byte profile: what the app reads and changes in it, and the session that carries it by cable.

The app only changes the dead zones of the sticks and of the triggers, the per-button turbo and the turbo speed. Every
other byte, the 66 still unknown included, goes back exactly as it was read.
Source: re/perfil_controle/RELATORIO.md, perfil.csv and t70a_notas.md (static reading of the V70 firmware; the offsets
were not yet checked against a profile read from the device).
"""
import threading
import time
from dataclasses import dataclass

from . import a5

SIZE = a5.PROFILE_SIZE

# Inner and outer dead zone of each stick, in percent. Inner: no movement up to it. Outer: the stick reaches full scale
# at 100 - outer. Certainty: high (0x01E35B4E, 0x01E396D6). Factory: 10 and 6 on both.
# The same for each trigger (lt, rt): its travel from floor(inner * 255 / 100) to trunc((100 - outer) * 255 / 100) is
# stretched linearly to the full scale. Certainty: high (0x01E35B4E, 0x01E3962C, 0x01E34852). Factory: 5 and 5 on both.
# The firmware checks none of these bytes. The byte before the triggers' (0x09, trigger inversion bits) is not used: its
# effect was not shown.
DEADZONES = {"left": (0x10, 0x11), "right": (0x12, 0x13), "lt": (0x0A, 0x0B), "rt": (0x0C, 0x0D)}

# Turbo speed, one for every button: 0, 1 and 2 all give the same nominal 50 ms period. Higher values read a byte past
# the firmware's table (118 ms), which is not a planned option, so the app does not write them. Certainty: high.
TURBO_SPEED = 0x50
TURBO_SPEEDS = range(3)

# Buttons with turbo: a big-endian u32 at 0x51, one bit per button. The firmware's M + button shortcut only touches the
# mask 0x3DB, with these bits; the names are the firmware log's (L1, R1, L2, R2 there), which match the labels on the
# controller. Certainty: high for the bits (0x01E37E16, 0x01E3A744); medium for the names, which come from the log only
# (0x01E37782). Other bits of the mask are kept as read.
TURBO_MASK = 0x51
TURBO_BUTTONS = {"A": 0, "B": 1, "X": 3, "Y": 4, "LB": 6, "RB": 7, "LT": 8, "RT": 9}


class ProfileError(ValueError):
    """Not a whole valid profile, or a change it cannot take."""


@dataclass(frozen=True)
class Deadzone:
    inner: int
    outer: int


@dataclass(frozen=True)
class Profile:
    """A whole profile as the controller keeps it. Immutable: changes make a new one, with its CRC recomputed."""
    data: bytes

    def __post_init__(self):
        data = bytes(self.data)
        if len(data) != SIZE:
            raise ProfileError(f"{len(data)} bytes instead of {SIZE}")
        if int.from_bytes(data[2:4], "big") != SIZE:
            raise ProfileError(f"Length field {int.from_bytes(data[2:4], 'big')} instead of {SIZE}")
        if not a5.valid_profile(data):
            raise ProfileError("Wrong CRC")
        object.__setattr__(self, "data", data)

    @property
    def left(self):
        return self.deadzone("left")

    @property
    def right(self):
        return self.deadzone("right")

    @property
    def lt(self):
        return self.deadzone("lt")

    @property
    def rt(self):
        return self.deadzone("rt")

    def deadzone(self, analog):
        """The dead zone of a stick or a trigger (a key of DEADZONES), as the controller has it."""
        inner, outer = DEADZONES[analog]
        return Deadzone(self.data[inner], self.data[outer])

    @property
    def turbo(self):
        """The buttons with turbo on."""
        mask = int.from_bytes(self.data[TURBO_MASK:TURBO_MASK + 4], "big")
        return frozenset(name for name, bit in TURBO_BUTTONS.items() if mask >> bit & 1)

    @property
    def turbo_speed(self):
        return self.data[TURBO_SPEED]

    def with_changes(self, *, left=None, right=None, lt=None, rt=None, turbo=None, turbo_speed=None):
        """A new profile with these changes and a new CRC.

        left, right (sticks), lt, rt (triggers): a Deadzone, each value 0 to 100 and inner + outer below 100.
        turbo: {button name: on}, for the buttons to change; the others stay as they are.
        turbo_speed: one of TURBO_SPEEDS.
        """
        data = bytearray(self.data)
        for analog, zone in (("left", left), ("right", right), ("lt", lt), ("rt", rt)):
            if zone is None:
                continue
            if not all(type(v) is int and 0 <= v <= 100 for v in (zone.inner, zone.outer)):
                raise ProfileError(f"Dead zone of {analog} out of 0..100: {zone}")
            if zone.inner + zone.outer >= 100:
                raise ProfileError(f"Inner + outer dead zone of {analog} must stay below 100: {zone}")
            data[DEADZONES[analog][0]], data[DEADZONES[analog][1]] = zone.inner, zone.outer
        if turbo:
            mask = int.from_bytes(data[TURBO_MASK:TURBO_MASK + 4], "big")
            for name, on in turbo.items():
                if name not in TURBO_BUTTONS:
                    raise ProfileError(f"No turbo for {name!r}")
                bit = 1 << TURBO_BUTTONS[name]
                mask = mask | bit if on else mask & ~bit
            data[TURBO_MASK:TURBO_MASK + 4] = mask.to_bytes(4, "big")
        if turbo_speed is not None:
            if turbo_speed not in TURBO_SPEEDS:
                raise ProfileError(f"Unknown turbo speed {turbo_speed!r}")
            data[TURBO_SPEED] = turbo_speed
        data[:2] = a5.profile_crc(data[2:]).to_bytes(2, "big")
        return Profile(bytes(data))


# The session by cable, over the controller's vendor HID interface (usage page 0xFF7A, 64-byte reports without an ID).
# `device` is anything with write_report(report, timeout) and read_report(timeout), reports starting with the ID byte,
# like hid.HidDevice. Finding the controller is someone else's job.

TIMEOUT = 1.0
_one_at_a_time = threading.Lock()


class SessionError(OSError):
    """The controller did not answer, or answered something else than expected."""


def read(device, timeout=TIMEOUT):
    """The profile the controller is using now (D6), changes not yet saved included."""
    return Profile(_exchange(device, [a5.CONTROLLER_QUERIES[a5.CMD_READ_PROFILE]], a5.CMD_READ_PROFILE, timeout))


def capacity(device, timeout=TIMEOUT):
    """The three sizes D3 reports, (900, 240, 660) on the V70: button map, profile and macro block."""
    data = _exchange(device, [a5.CONTROLLER_QUERIES[a5.CMD_CAPACITY]], a5.CMD_CAPACITY, timeout)
    if len(data) != 6:
        raise SessionError(f"D3 answered {len(data)} bytes instead of 6")
    return tuple(int.from_bytes(data[i:i + 2], "little") for i in range(0, 6, 2))


def identity(device, timeout=TIMEOUT):
    """The version and name the firmware reports (E2). Constants of the firmware: they do not tell a patch apart."""
    data = _exchange(device, [a5.CONTROLLER_QUERIES[a5.CMD_IDENTITY]], a5.CMD_IDENTITY, timeout)
    found = a5.identity(a5.Frame(a5.CMD_IDENTITY, data))
    if found is None:
        raise SessionError(f"E2 answered {len(data)} bytes")
    return found


def write(device, profile, timeout=TIMEOUT):
    """Makes the controller use `profile` at once (D7). Needs the user's OK each time.

    The firmware may save it to flash later even without persist(), for example when it turns off.
    """
    if not isinstance(profile, Profile):
        raise TypeError("write() takes a Profile")
    status = _exchange(device, a5.write_profile(profile.data), a5.CMD_WRITE_PROFILE, timeout)
    if status != b"\0":
        raise SessionError("The controller refused the profile (bad CRC)" if status == b"\1"
                           else f"Unexpected answer to D7: {status.hex()}")


def persist(device, timeout=TIMEOUT):
    """Asks the controller to save its profile to flash (0E). Needs the user's OK each time."""
    _exchange(device, [a5.PERSIST], a5.CMD_PERSIST, timeout)


def _exchange(device, packets, command, timeout):
    """Sends `packets` and returns the data of the reply to `command`, direct or in fragments. Other reports are skipped."""
    with _one_at_a_time:
        _drain(device)
        for packet in packets:
            device.write_report(b"\0" + packet, timeout)
        parts = a5.Reassembly(command, SIZE)
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            report = device.read_report(left)
            if not report:
                continue
            report = bytes(report[1:])
            frame = a5.parse(report)
            if frame and a5.answers(frame, command):
                if frame.command == a5.CMD_UNSUPPORTED:
                    raise SessionError(f"Command {command:02X} not supported here")
                return frame.data
            try:
                data = parts.add(report)
            except a5.FragmentError as e:
                raise SessionError(f"Reply to {command:02X}: {e}") from e
            if data is not None:
                return data
        raise SessionError(f"No reply to {command:02X}")


def _drain(device):
    """Discards reports that were already queued."""
    end = time.monotonic() + 0.2
    while time.monotonic() < end and device.read_report(0):
        pass
