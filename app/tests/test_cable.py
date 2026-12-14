"""The controller by cable has the dongle's USB identity and vendor interface: one D3 tells them apart, and the controller
is never asked the dongle's queries (re/perfil_controle/aparelho/RESULTADO.md, 5)."""
import logging
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from novalite.device import a5, dongle, link
from novalite.device.hid import DeviceInfo
from novalite.ui_painel.app import Window
from novalite.ui_painel.pages.device import state
from test_device import frame
from test_painel import FakeXinput, NoRegistry

D3, E2, FA, BATTERY = 0xD3, 0xE2, 0xFA, 0x04
CONTROLLER = {D3: [frame(D3, bytes.fromhex("8403f0009402"))]}       # as measured by cable, in XInput
DONGLE = {D3: [frame(0xFF, b"\xd3")], E2: [frame(E2, b"\x16\0\0ZJ-T4N_DO")], FA: [frame(FA, b"\x11\x06\x01")],
          BATTERY: [frame(BATTERY, bytes([59, 0]))]}
WAITING = {}                                                        # the dongle without its controller: silence


class Device:
    """One fake vendor interface: what it was sent, and its replies to each command."""

    def __init__(self, path, replies, ids=(0x3537, 0x1040)):
        self.info = DeviceInfo(path, *ids)
        self.replies, self.queue, self.sent = replies, [], []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def drain(self):
        self.queue.clear()

    def write(self, packet):
        self.sent.append(packet[2])
        self.queue += self.replies.get(packet[2], [])

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else None


class Bus:
    """The USB as `read_status` sees it: the interfaces present, opened by path."""

    def __init__(self, *devices):
        self.devices = list(devices)
        self.kinds = dongle.Kinds()

    def find(self):
        return tuple(d.info for d in self.devices)

    def open(self, path):
        return next(d for d in self.devices if d.info.path == path)

    def read(self):
        return dongle.read_status(self.find, self.open, self.kinds)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    ticks = iter(range(10 ** 6))
    monkeypatch.setattr(dongle, "time", SimpleNamespace(monotonic=lambda: next(ticks) * 0.05))


def test_the_controller_by_cable_is_only_asked_the_d3():
    cable = Device("cable", CONTROLLER)
    bus = Bus(cable)
    first, second = bus.read(), bus.read()
    assert first == second == dongle.Status(False, cable=True)
    assert cable.sent == [D3]           # once: what it is stays known while it stays on the USB


def test_the_dongle_is_read_as_before_and_asked_the_d3_once():
    usb = Device("dongle", DONGLE, (0x045E, 0x028E))
    bus = Bus(usb)
    s = bus.read()
    assert (s.connected, s.cable, s.patch, s.battery, s.identity.version, s.mode) == \
           (True, False, dongle.PATCHED, a5.Battery(59, False), 16, 6)
    assert (s.vid, s.pid) == (0x045E, 0x028E)
    assert usb.sent == [D3, E2, FA, BATTERY]
    bus.read()
    assert usb.sent == [D3, E2, FA, BATTERY, E2, FA, BATTERY]


def test_silence_sends_no_query_and_asks_again_next_time():
    waiting = Device("waiting", WAITING, dongle.WAITING)
    bus = Bus(waiting)
    assert bus.read() == dongle.Status(True, vid=0x3537, pid=0x2106)        # as a dongle without its controller
    assert bus.read() == dongle.Status(True, vid=0x3537, pid=0x2106)
    assert waiting.sent == [D3, D3]


def test_a_dongle_that_starts_answering_is_read():
    usb = Device("x", WAITING)
    bus = Bus(usb)
    bus.read()
    usb.replies = DONGLE
    assert bus.read().battery == a5.Battery(59, False)
    assert usb.sent == [D3, D3, E2, FA, BATTERY]


def test_frames_that_do_not_answer_the_d3_are_skipped():
    cable = Device("cable", {D3: [frame(BATTERY, bytes([59, 0])), frame(0xFF, b"\x04"), *CONTROLLER[D3]]})
    assert Bus(cable).read() == dongle.Status(False, cable=True)
    assert cable.sent == [D3]


def test_an_interface_that_leaves_the_usb_is_asked_again():
    usb = Device("x", DONGLE)
    bus = Bus(usb)
    bus.read()
    bus.devices = []
    assert bus.read() == dongle.Status(False)
    bus.devices = [usb]
    usb.replies = CONTROLLER            # the controller by cable, at the same path
    assert bus.read() == dongle.Status(False, cable=True)
    assert usb.sent == [D3, E2, FA, BATTERY, D3]


def test_looking_for_devices_forgets_those_that_left(monkeypatch):
    usb = Device("x", DONGLE)
    bus = Bus(usb)
    bus.read()
    found = [()]
    monkeypatch.setattr(link.hid, "candidates", lambda: found[0])
    monkeypatch.setattr(link.ds4, "find", lambda: None)
    monkeypatch.setattr(link.xinput, "connected_slots", lambda: [])
    link.present(bus.kinds)             # between two readings, it left the USB...
    found[0] = bus.find()
    assert link.present(bus.kinds) == ((usb.info,), None, ())
    usb.replies = CONTROLLER            # ...and what came back at the same path is the controller
    assert bus.read() == dongle.Status(False, cable=True)
    assert usb.sent == [D3, E2, FA, BATTERY, D3]


@pytest.mark.parametrize("cable_first", [True, False])
def test_with_both_the_dongle_is_read(cable_first):
    cable, usb = Device("cable", CONTROLLER), Device("dongle", DONGLE)
    bus = Bus(*((cable, usb) if cable_first else (usb, cable)))
    for _ in range(3):
        s = bus.read()
        assert (s.connected, s.cable, s.battery) == (True, True, a5.Battery(59, False))
    assert cable.sent == [D3]
    assert usb.sent == [D3] + [E2, FA, BATTERY] * 3


def test_with_the_cable_and_a_dongle_without_its_controller():
    cable, waiting = Device("cable", CONTROLLER), Device("waiting", WAITING, dongle.WAITING)
    bus = Bus(cable, waiting)
    assert bus.read() == bus.read() == dongle.Status(True, vid=0x3537, pid=0x2106, cable=True)
    assert cable.sent == [D3]


def test_one_that_leaves_while_asked_does_not_stop_the_dongle():
    usb = Device("dongle", DONGLE)
    bus = Bus(Device("gone", CONTROLLER), usb)
    opened = bus.open

    def open_(path):
        if path == "gone":
            raise OSError(1167, "gone")
        return opened(path)
    bus.open = open_
    s = bus.read()
    assert (s.connected, s.cable, s.battery) == (True, False, a5.Battery(59, False))


def test_find_controller():
    cable, usb = Device("cable", CONTROLLER), Device("dongle", DONGLE)
    bus = Bus(usb, cable)
    assert dongle.find_controller(bus.find, bus.open, bus.kinds) == cable.info
    bus.devices = [usb]
    assert dongle.find_controller(bus.find, bus.open, bus.kinds) is None
    assert (cable.sent, usb.sent) == ([D3], [D3])


def test_the_dongle_page_and_the_sidebar_say_it(tmp_path, caplog):
    assert state(dongle.Status(False, cable=True)) == ("Dongle não conectado", "O controle está conectado pelo cabo.")
    assert state(dongle.Status(True, vid=0x3537, pid=0x2106, cable=True)) == \
           ("Dongle conectado", "O controle está conectado pelo cabo.")
    QApplication.instance() or QApplication([])
    caplog.set_level(logging.INFO, logger="novalite")
    w = Window(tmp_path, reader=lambda: dongle.Status(False), xinput_api=FakeXinput(), startup=NoRegistry())
    for s, text, on in ((dongle.Status(False, cable=True), "Controle pelo cabo", True),
                        (dongle.Status(True, cable=True), "Controle pelo cabo", True),
                        (dongle.Status(True, battery=a5.Battery(59, False), cable=True), "Dongle conectado", True),
                        (dongle.Status(False), "Dongle não conectado", False)):
        w.set_status(s)
        assert (w.sidebar.connection.label, w.sidebar.connection.on) == (text, on)
    w.shutdown()
    lines = [r.getMessage() for r in caplog.records if r.name == "novalite.ui_painel.app"]
    assert [line for line in lines if "cable" in line] == ["Controller by cable plugged in",
                                                           "Controller by cable removed"]
