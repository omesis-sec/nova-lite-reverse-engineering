import struct
from types import SimpleNamespace

import pytest

from novalite.device import a5, dongle, uboot


def frame(cmd, data=b""):
    body = bytes([0xA5, len(data) + 4, cmd]) + data
    return (body + bytes([sum(body) & 0xFF])).ljust(64, b"\0")


def test_only_three_dataless_queries_exist():
    assert set(a5.QUERIES) == {0x04, 0xE2, 0xFA}
    for cmd, packet in a5.QUERIES.items():
        assert packet == frame(cmd)[:4]


@pytest.mark.parametrize("cmd", [0x02, 0x05, 0x0E, 0x19, 0xD7, 0xE1])
def test_other_commands_cannot_be_sent(cmd):
    with pytest.raises(KeyError):
        dongle.query(FakeDongle({}), cmd)


def test_battery_captures_from_the_real_dongle():
    assert a5.battery(a5.parse(bytes.fromhex("a506043b00ea"))) == a5.Battery(59, False)
    assert a5.battery(a5.parse(bytes.fromhex("a506044401f4"))) == a5.Battery(68, True)


@pytest.mark.parametrize("report", [b"", b"\xa5", bytes(64), bytes.fromhex("a506043b00eb"), bytes.fromhex("a5ff04ad"),
                                    bytes.fromhex("a50304ac")])
def test_bad_reports_are_ignored(report):
    assert a5.parse(report) is None


def test_percentage_above_100_is_not_a_battery():
    assert a5.battery(a5.parse(frame(0x04, bytes([200, 0])))) is None


class FakeDongle:
    def __init__(self, replies):
        self.replies, self.queue, self.sent = replies, [], []

    def __call__(self, _path):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def drain(self):
        self.queue.clear()

    def write(self, packet):
        self.sent.append(packet)
        self.queue += self.replies.get(packet[2], [])

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else None


ID = [frame(0xE2, b"\x16\0\0ZJ-T4N_DO")]
MODE = [frame(0xFA, b"\x11\x06\x01")]


def status(replies, monkeypatch):
    clock = iter(range(10 ** 6))
    monkeypatch.setattr(dongle, "time", SimpleNamespace(monotonic=lambda: next(clock) * 0.05))
    replies = {0xD3: [frame(0xFF, b"\xd3")], **replies}        # the dongle refuses the D3 that tells it from the controller
    return dongle.read_status(lambda: [SimpleNamespace(path="x", vid=0x045E, pid=0x028E)], FakeDongle(replies),
                              dongle.Kinds())


def test_patched_dongle(monkeypatch):
    s = status({0xE2: ID, 0xFA: MODE, 0x04: [frame(0x04, bytes([59, 0]))]}, monkeypatch)
    assert (s.patch, s.battery, s.identity.version, s.mode) == (dongle.PATCHED, a5.Battery(59, False), 16, 6)


def test_original_dongle(monkeypatch):
    s = status({0xE2: ID, 0xFA: MODE, 0x04: [frame(0xFF, b"\x04")]}, monkeypatch)
    assert (s.patch, s.battery) == (dongle.ORIGINAL, None)


def test_patched_dongle_with_the_controller_off(monkeypatch):
    s = status({0xE2: ID, 0xFA: MODE}, monkeypatch)
    assert (s.connected, s.patch, s.battery) == (True, dongle.PATCHED, None)


def test_silent_dongle_proves_nothing(monkeypatch):
    assert status({}, monkeypatch).patch == dongle.UNKNOWN


def test_unrelated_frames_are_skipped(monkeypatch):
    s = status({0xE2: ID, 0x04: [frame(0x19, b"\0"), frame(0xFF, b"\x1b"), frame(0x04, bytes([7, 1]))]}, monkeypatch)
    assert s.battery == a5.Battery(7, True)


def test_no_dongle():
    assert dongle.read_status(lambda: (), kinds=dongle.Kinds()) == dongle.Status(False)


def test_dongle_unplugged_halfway():
    def gone(_):
        raise OSError(1167, "gone")
    assert not dongle.read_status(lambda: [SimpleNamespace(path="x", vid=1, pid=1)], gone, dongle.Kinds()).connected


def test_storage_descriptor():
    head = struct.pack("<IIBBBBII", 1, 60, 0, 0, 1, 0, 40, 49) + bytes(20)
    assert uboot.parse_descriptor(head.ljust(40, b"\0") + b"BD19    \0UBOOT1.00       \0") == ("BD19", "UBOOT1.00")
    assert uboot.parse_descriptor(b"") == ("", "")
