"""A5 vendor protocol framing, with a fixed list of the only packets this program may send.

Frame: A5 <length> <command> <data...> <checksum>, where length counts every byte and checksum is their sum & 0xFF.
A longer message goes as A4 fragments: A4 <length> <command> <index> <data...> <checksum>, indexes 1, 2, 3..., every
fragment full but the last, which is shorter (an empty one if the data fills the last exactly).
Several commands of this protocol reset the device, change its pairing or write its flash, so there is deliberately no
"send any command" function: only the packets below, each built by its own function.
Source: re/protocolo/A5_SPEC.md (2.1, 2.2) and re/perfil_controle/t70c_caminhos.md (1).
"""
from dataclasses import dataclass

from ..i18n import mark

MARK, FRAGMENT = 0xA5, 0xA4
CMD_BATTERY, CMD_IDENTITY, CMD_MODE, CMD_UNSUPPORTED = 0x04, 0xE2, 0xFA, 0xFF
CMD_PERSIST, CMD_CAPACITY, CMD_READ_PROFILE, CMD_WRITE_PROFILE = 0x0E, 0xD3, 0xD6, 0xD7

REPORT_DATA = 64                    # bytes of one USB report, without the report ID
FRAGMENT_DATA = REPORT_DATA - 5     # 59
PROFILE_SIZE = 240

# Read-only queries to the dongle; none carries data.
QUERIES = {
    CMD_BATTERY: bytes.fromhex("a50404ad"),
    CMD_IDENTITY: bytes.fromhex("a504e28b"),
    CMD_MODE: bytes.fromhex("a504faa3"),
}

# Read-only queries to the controller by cable; none carries data. They never go to the dongle (dongle.query only
# takes QUERIES): it does not know them.
CONTROLLER_QUERIES = {
    CMD_CAPACITY: bytes.fromhex("a504d37c"),        # answers 84 03 F0 00 94 02: 900, 240 and 660, little-endian
    CMD_READ_PROFILE: bytes.fromhex("a504d67f"),    # answers the 240-byte profile in A4 fragments
    # The same packet as the dongle's. The V70 answers 70 00 00 and its name cut to nine letters, ZJ-T4N_LI: constants,
    # the same with or without a patch (re/instalador_controle/t80b_resultado.md, 3.2).
    CMD_IDENTITY: bytes.fromhex("a504e28b"),
    # The same packet as the dongle's. Answers A5 06 04 <percent> <charging> CS, charging when its state is 1; at the end
    # of a charge the firmware forces 100% and clears charging (re/protocolo/A5_SPEC.md, 5). By cable it also sends this
    # frame unasked now and then (re/perfil_controle/aparelho/RESULTADO.md, 3).
    CMD_BATTERY: bytes.fromhex("a50404ad"),
}

# Asks the controller to save its profile to flash. Writing needs the user's OK each time.
PERSIST = bytes.fromhex("a5040eb7")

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


def profile_crc(data):
    """CRC-16/MODBUS (reflected polynomial 0xA001, start 0xFFFF), as the controller checks its profile.

    The profile keeps it big-endian in its first two bytes, over bytes 2 up to the length in bytes 2..3.
    Source: re/perfil_controle/t70a_notas.md ("Padrão de fábrica e CRC").
    """
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def valid_profile(data):
    """True for a whole profile: 240 bytes, length field 240 and a matching CRC."""
    data = bytes(data)
    return (len(data) == PROFILE_SIZE and int.from_bytes(data[2:4], "big") == PROFILE_SIZE
            and int.from_bytes(data[:2], "big") == profile_crc(data[2:]))


def write_profile(profile):
    """The reports of D7, which makes the controller use `profile` at once: A4 fragments of 59 bytes, the last shorter.

    It answers A5 05 D7 <status>: 00 applied, 01 bad CRC. The change may reach flash later even without PERSIST.
    Writing needs the user's OK each time.
    """
    profile = bytes(profile)
    if not valid_profile(profile):
        raise ValueError("Not a whole profile with a valid CRC")
    return _fragments(CMD_WRITE_PROFILE, profile)


def _fragments(command, data):
    out = []
    for index, start in enumerate(range(0, len(data) + 1, FRAGMENT_DATA), 1):
        chunk = data[start:start + FRAGMENT_DATA]
        body = bytes([FRAGMENT, len(chunk) + 5, command, index]) + chunk
        out.append(body + bytes([sum(body) & 0xFF]))
    return out


class FragmentError(ValueError):
    pass


@dataclass(frozen=True)
class Fragment:
    command: int
    index: int
    data: bytes

    @property
    def last(self):
        return len(self.data) < FRAGMENT_DATA


def fragment(report):
    """The A4 fragment at the start of a HID report (padding ignored), or None if it is not a valid one."""
    report = bytes(report)
    if len(report) < 5 or report[0] != FRAGMENT:
        return None
    size = report[1]
    if not 5 <= size <= min(len(report), REPORT_DATA) or sum(report[:size - 1]) & 0xFF != report[size - 1]:
        return None
    return Fragment(report[2], report[3], report[4:size - 1])


class Reassembly:
    """Joins the A4 fragments of one reply to `command`, refusing more than `limit` bytes of data."""

    def __init__(self, command, limit):
        self.command, self.limit = command, limit
        self._data, self._next = bytearray(), 1

    def add(self, report):
        """The whole data once `report` is the last fragment; None while more are needed, or if `report` is not an A4
        fragment of this command. FragmentError for a broken one or a broken sequence."""
        report = bytes(report)
        if len(report) < 3 or report[0] != FRAGMENT or report[2] != self.command:
            return None
        part = fragment(report)
        if part is None:
            raise FragmentError("Broken fragment (length or checksum)")
        if part.index != self._next:
            raise FragmentError(f"Fragment {part.index} where {self._next} was expected")
        if len(self._data) + len(part.data) > self.limit:
            raise FragmentError(f"More than {self.limit} bytes")
        self._data += part.data
        self._next += 1
        return bytes(self._data) if part.last else None
