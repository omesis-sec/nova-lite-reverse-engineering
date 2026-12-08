"""A5 vendor protocol framing, with a fixed list of the only packets this program may send.

Frame: A5 <length> <command> <data...> <checksum>, where length counts every byte and checksum is their sum & 0xFF.
Several commands of this protocol reset the device, change its pairing or write its flash, so there is deliberately no
"send any command" function.
"""
from dataclasses import dataclass

from ..i18n import mark

MARK = 0xA5
CMD_BATTERY, CMD_IDENTITY, CMD_MODE, CMD_UNSUPPORTED = 0x04, 0xE2, 0xFA, 0xFF

# Read-only queries; none carries data.
QUERIES = {
    CMD_BATTERY: bytes.fromhex("a50404ad"),
    CMD_IDENTITY: bytes.fromhex("a504e28b"),
    CMD_MODE: bytes.fromhex("a504faa3"),
}

USB_MODES = {0x00: "Switch", 0x06: "XInput", 0x07: "DInput", 0x11: mark("Automático")}


@dataclass(frozen=True)
class Frame:
    command: int
    data: bytes


def parse(report):
    """The frame at the start of a HID report (padding ignored), or None if it is not a valid A5 frame."""
    report = bytes(report)
    if len(report) < 4 or report[0] != MARK:
        return None
    size = report[1]
    if not 4 <= size <= len(report) or sum(report[:size - 1]) & 0xFF != report[size - 1]:
        return None
    return Frame(report[2], report[3:size - 1])


def answers(frame, command):
    """True if `frame` replies to `command`: either the same command or "unsupported" naming it."""
    return frame.command == command or (frame.command == CMD_UNSUPPORTED and frame.data[:1] == bytes([command]))


@dataclass(frozen=True)
class Battery:
    percent: int
    charging: bool
    exact: bool = True      # or it is somewhere in the ten points that start at `percent`

    @property
    def text(self):
        return f"{self.percent}%" if self.exact or self.percent >= 100 else f"{self.percent}–{self.percent + 9}%"


def battery(frame):
    if frame.command != CMD_BATTERY or len(frame.data) != 2 or frame.data[0] > 100:
        return None
    return Battery(frame.data[0], frame.data[1] == 1)


@dataclass(frozen=True)
class Identity:
    version: int        # as printed by GameSir: 0x16 -> 16
    name: str


def identity(frame):
    if frame.command != CMD_IDENTITY or len(frame.data) < 4:
        return None
    version = frame.data[0]
    return Identity((version >> 4) * 10 + (version & 0xF), frame.data[3:].split(b"\0")[0].decode("ascii", "replace"))


def usb_mode(frame):
    """Current USB mode number, or None."""
    return frame.data[1] if frame.command == CMD_MODE and len(frame.data) == 3 else None
