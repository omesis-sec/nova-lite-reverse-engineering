import time
import zlib

import pytest

from novalite.device import ds4, link, pads
from novalite.device.a5 import Battery
from novalite.device.dongle import ORIGINAL, Status
from novalite.device.hid import DeviceInfo

# sent by a real Nova Lite, at rest
IDLE = bytes.fromhex("11 c0 00 80 7f 80 7f 08 00 4c 00 00 70 0b 00 00 00 00 00 00 00 00 00 01 f0 00 00 00 00 00 00 00 06 00 00 00 00 80 00"
                     "00 00 80 00 00 00 00 80 00 00 00 80 00 00 00 00 80 00 00 00 80 00 00 00 00 80 00 00 00 80 00 00 00 00 00 ec 16"
                     "bb be").ljust(ds4.REPORT, b"\0")


def changed(**values):
    r = bytearray(IDLE)
    for at, value in values.items():
        r[int(at[1:])] = value
    r[74:78] = zlib.crc32(b"\xa1" + r[:74]).to_bytes(4, "little")
    return bytes(r)


class Device:
    def __init__(self, reports, then=None):
        self.reports, self.then = list(reports), then

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read_report(self, timeout):
        if self.reports:
            return self.reports.pop(0)
        if self.then:
            raise self.then
        time.sleep(min(timeout, 0.01))
        return None


INFO = DeviceInfo("x", 0x054C, 0x09CC)


def state(r):
    return ds4.pad_state(ds4.controls(r))


def test_a_real_report_is_understood():
    assert ds4.is_nova(IDLE) and ds4.battery(IDLE) == Battery(60, False, exact=False)
    s = state(IDLE)
    assert not s.buttons and s.left == s.right == (0.0, 0.0) and s.lt == s.rt == 0


def test_damaged_reports_are_ignored():
    r = bytearray(IDLE)
    r[32] = 9
    assert ds4.battery(bytes(r)) is None and ds4.controls(bytes(r)) is None
    assert ds4.controls(b"") is None and ds4.battery(b"\x11") is None


def test_the_battery_of_a_real_dualshock_is_not_ours():
    assert ds4.battery(changed(_15=3)) is None and ds4.controls(changed(_15=3)) is not None


@pytest.mark.parametrize("value,expected", [(0x0A, Battery(100, False, False)), (0x13, Battery(30, True, False)), (0x00, Battery(0, False, False)),
                                            (0x0B, None)])
def test_battery_levels(value, expected):
    assert ds4.battery(changed(_32=value)) == expected


def test_battery_text():
    assert Battery(60, False, False).text == "60–69%" and Battery(100, False, False).text == "100%" and Battery(61, False).text == "61%"


def test_buttons_sticks_and_triggers():
    s = state(changed(_3=255, _4=0, _5=0, _6=255, _7=0x20 | 1, _8=0x81, _9=0x4D, _10=255, _11=51))
    assert s.buttons == {"a", "up", "right", "lb", "r3", "guide"} and s.left == (1.0, 1.0) and s.right == (-1.0, -1.0)
    assert s.lt == 1 and s.rt == pytest.approx(0.2)


def test_the_counter_is_not_a_change():
    assert ds4.controls(changed(_9=0x50)) == ds4.controls(IDLE)


def test_read_battery():
    assert ds4.read_battery(find=lambda: None) is None
    assert ds4.read_battery(find=lambda: INFO, open_=lambda p: Device([b"\x01", IDLE])).percent == 60
    assert ds4.read_battery(0.05, lambda: INFO, lambda p: Device([])) is None
    assert ds4.read_battery(find=lambda: INFO, open_=lambda p: Device([], OSError())) is None


def wait(until):
    end = time.monotonic() + 3
    while not until() and time.monotonic() < end:
        time.sleep(0.005)
    assert until()


def test_stream_follows_until_the_controller_is_gone():
    stream = ds4.Stream("x", lambda p: Device([IDLE, IDLE, changed(_7=0x28)], OSError()))
    wait(lambda: not stream.alive)
    assert stream.nova and stream.state.buttons == {"a"} and stream.state.packet == 2 and not stream.heard


def test_vibration_report():
    r = ds4.vibration(1, 0.2)
    assert len(r) == 78 and r[:8] == bytes([0x11, 0xC0, 0, 0x01, 0, 0, 51, 255]) and not any(r[8:74])
    assert zlib.crc32(b"\xa2" + r[:74]) == int.from_bytes(r[74:], "little")


def test_only_the_nova_lite_vibrates():
    def stream(report, send):
        s = ds4.Stream("x", lambda p: Device([report]), send)
        wait(lambda: s.state)
        s.close()
        return s

    def gone(path, report):
        raise OSError
    sent = []
    assert stream(IDLE, lambda path, r: sent.append((path, r))).vibrate(1, 0.2) and sent == [("x", ds4.vibration(1, 0.2))]
    assert not stream(IDLE, gone).vibrate(1, 1)
    assert not stream(changed(_15=3), lambda *_: pytest.fail("a real DualShock 4")).vibrate(1, 1)


def test_pads(monkeypatch):
    monkeypatch.setattr(pads.xinput, "connected_slots", lambda: [1])
    monkeypatch.setattr(pads.ds4, "find", lambda: INFO)
    real = ds4.Stream
    monkeypatch.setattr(pads.ds4, "Stream", lambda path: real(path, lambda p: Device([IDLE])))
    p = pads.Pads()
    wait(lambda: p.connected_slots() == [1, pads.BLUETOOTH])
    assert p.describe(pads.BLUETOOTH) == ("GameSir Nova Lite", "Bluetooth", "DualShock 4") and p.get_state(pads.BLUETOOTH)
    assert p.has_vibration(pads.BLUETOOTH) and p.describe(1) == ("", "2", "XInput")
    p.release()
    assert not p.has_vibration(pads.BLUETOOTH) and not p.vibrate(pads.BLUETOOTH, 1, 1)
    assert p.get_state(pads.BLUETOOTH) is None


def test_a_paired_controller_that_is_off_is_not_connected(monkeypatch):
    monkeypatch.setattr(pads.xinput, "connected_slots", lambda: [])
    monkeypatch.setattr(pads.ds4, "find", lambda: INFO)
    real = ds4.Stream
    monkeypatch.setattr(pads.ds4, "Stream", lambda path: real(path, lambda p: Device([])))
    p = pads.Pads()
    assert p.connected_slots() == []
    time.sleep(0.05)
    assert p.connected_slots() == []
    p.release()


def test_the_dongle_comes_first():
    by_dongle = Status(True, battery=Battery(59, False))
    assert link.read_status(lambda: by_dongle, lambda: pytest.fail("not needed")) is by_dongle
    off = Status(True, patch=ORIGINAL)
    assert link.read_status(lambda: off, lambda: None) is off
    both = link.read_status(lambda: off, lambda: Battery(60, False, False))
    assert both.connected and both.bluetooth and both.battery.percent == 60
