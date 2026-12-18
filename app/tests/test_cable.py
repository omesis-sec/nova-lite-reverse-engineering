"""The controller by cable has the dongle's USB identity and vendor interface: one D3 tells them apart, and the controller
is never asked the dongle's queries (re/perfil_controle/aparelho/RESULTADO.md, 5). It is asked its battery (04), the only
other packet, when no dongle tells it."""
import logging
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from novalite.device import a5, dongle, link
from novalite.device.hid import DeviceInfo
from novalite.ui_painel.app import Window
from novalite.ui_painel.pages.firmware import state
from novalite.ui_painel.pages import battery as page
from test_device import frame
from test_painel import FakeXinput, NoRegistry, wait

D3, E2, FA, BATTERY = 0xD3, 0xE2, 0xFA, 0x04
CONTROLLER = {D3: [frame(D3, bytes.fromhex("8403f0009402"))],       # as measured by cable, in XInput
              BATTERY: [frame(BATTERY, bytes([60, 1]))]}
BY_CABLE = a5.Battery(60, True)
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


def test_the_controller_by_cable_is_asked_the_d3_once_and_then_only_its_battery():
    cable = Device("cable", CONTROLLER)
    bus = Bus(cable)
    first, second = bus.read(), bus.read()
    assert first == second == dongle.Status(False, battery=BY_CABLE, cable=True, wired=True)
    assert cable.sent == [D3, BATTERY, BATTERY]     # the D3 once: what it is stays known while it stays on the USB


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
    assert Bus(cable).read() == dongle.Status(False, cable=True)        # and then its 04 is not answered
    assert cable.sent == [D3, BATTERY, BATTERY]


def test_an_interface_that_leaves_the_usb_is_asked_again():
    usb = Device("x", DONGLE)
    bus = Bus(usb)
    bus.read()
    bus.devices = []
    assert bus.read() == dongle.Status(False)
    bus.devices = [usb]
    usb.replies = CONTROLLER            # the controller by cable, at the same path
    assert bus.read() == dongle.Status(False, battery=BY_CABLE, cable=True, wired=True)
    assert usb.sent == [D3, E2, FA, BATTERY, D3, BATTERY]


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
    assert bus.read() == dongle.Status(False, battery=BY_CABLE, cable=True, wired=True)
    assert usb.sent == [D3, E2, FA, BATTERY, D3, BATTERY]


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
    assert bus.read() == bus.read() == dongle.Status(True, vid=0x3537, pid=0x2106, battery=BY_CABLE, cable=True,
                                                     wired=True)
    assert cable.sent == [D3, BATTERY, BATTERY] and waiting.sent == [D3, D3]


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
    # The controller's section of the Firmware page says it is by cable; the dongle's only says the dongle.
    assert state(dongle.Status(False, cable=True)) == ("", "Dongle não conectado", "")
    assert state(dongle.Status(True, vid=0x3537, pid=0x2106, cable=True)) == ("success", "Dongle conectado", "")
    QApplication.instance() or QApplication([])
    caplog.set_level(logging.INFO, logger="novalite")
    w = Window(tmp_path, reader=lambda: dongle.Status(False), xinput_api=FakeXinput(), startup=NoRegistry())
    for s, text, on in ((dongle.Status(False, cable=True), "Controle pelo cabo", True),
                        (dongle.Status(True, cable=True), "Controle pelo cabo", True),
                        (dongle.Status(False, battery=BY_CABLE, cable=True, wired=True), "Controle pelo cabo", True),
                        (dongle.Status(True, battery=BY_CABLE, cable=True, wired=True), "Controle pelo cabo", True),
                        (dongle.Status(True, battery=a5.Battery(59, False), cable=True), "Dongle conectado", True),
                        (dongle.Status(False), "Dongle não conectado", False)):
        w.set_status(s)
        assert (w.sidebar.connection.label, w.sidebar.connection.on) == (text, on)
    w.shutdown()
    lines = [r.getMessage() for r in caplog.records if r.name == "novalite.ui_painel.app"]
    assert [line for line in lines if "cable" in line] == ["Controller by cable plugged in",
                                                           "Controller by cable removed"]


# The battery by cable (04).

def test_a_04_it_sends_unasked_is_read_as_well():
    # It came ~0.5 s after a D3 (RESULTADO.md, 3): here, after the classifying D3 was answered, with no answer to the 04.
    cable = Device("cable", {D3: [*CONTROLLER[D3], frame(BATTERY, bytes([61, 1]))]})
    assert Bus(cable).read() == dongle.Status(False, battery=a5.Battery(61, True), cable=True, wired=True)
    assert cable.sent == [D3, BATTERY]


def test_other_frames_before_the_04_are_skipped():
    cable = Device("cable", {**CONTROLLER, BATTERY: [frame(D3, bytes.fromhex("8403f0009402")), frame(BATTERY, bytes([60, 1]))]})
    assert Bus(cable).read().battery == BY_CABLE


@pytest.mark.parametrize("data, battery", [
    (bytes([100, 0]), a5.Battery(100, False)),          # the end of a charge: forced to 100%, not charging
    (bytes([105, 1]), a5.Battery(100, True)),           # charging over 4.2 V: no limit in the firmware
    (bytes([120, 1]), a5.Battery(100, True)),
    (bytes([121, 1]), None), (bytes([105, 0]), None), (bytes([60]), None)])
def test_the_level_by_cable(data, battery):
    cable = Device("cable", {**CONTROLLER, BATTERY: [frame(BATTERY, data)]})
    assert Bus(cable).read().battery == battery


def test_a_cable_that_leaves_before_its_04_leaves_the_dongle_as_read():
    cable, waiting = Device("cable", CONTROLLER), Device("waiting", WAITING, dongle.WAITING)
    bus = Bus(cable, waiting)
    bus.read()
    opened = bus.open

    def open_(path):
        if path == "cable":
            raise OSError(1167, "gone")
        return opened(path)
    bus.open = open_
    assert bus.read() == dongle.Status(True, vid=0x3537, pid=0x2106, cable=True)


def test_with_a_dongle_with_the_original_firmware_the_cable_tells_the_battery():
    original = {**DONGLE, BATTERY: [frame(0xFF, b"\x04")]}
    cable, usb = Device("cable", CONTROLLER), Device("dongle", original)
    s = Bus(usb, cable).read()
    assert (s.patch, s.battery, s.wired, s.identity.version) == (dongle.ORIGINAL, BY_CABLE, True, 16)


@pytest.mark.parametrize("dongle_replies", [DONGLE, WAITING, {**DONGLE, BATTERY: []}, {**DONGLE, BATTERY: [frame(0xFF, b"\x04")]}])
def test_the_cable_never_gets_the_dongle_queries(dongle_replies):
    """Whatever the dongle does, the cable gets only the D3 that tells it apart and the 04: never FA nor E2."""
    cable, usb = Device("cable", CONTROLLER), Device("dongle", dongle_replies)
    bus = Bus(cable, usb)
    for _ in range(4):
        bus.read()
    assert set(cable.sent) <= {D3, BATTERY} and cable.sent.count(D3) == 1


def test_the_04_waits_for_a_profile_session(monkeypatch):
    """It never falls between the fragments of a D7."""
    import threading
    from novalite.device import profile
    cable, done = Device("cable", CONTROLLER), threading.Event()
    with profile._one_at_a_time:
        threading.Thread(target=lambda: (dongle.cable_battery(cable), done.set()), daemon=True).start()
        assert not done.wait(0.2) and cable.sent == []
    assert done.wait(2) and cable.sent == [BATTERY]


# What the panel makes of it.

def wired(percent, charging):
    return dongle.Status(False, battery=a5.Battery(percent, charging), cable=True, wired=True)


def through_dongle(percent, charging):
    return dongle.Status(True, a5.Identity(16, "x"), 6, a5.Battery(percent, charging), dongle.PATCHED, 0x045E, 0x028E)


GONE = dongle.Status(False)                 # the cable taken out of the PC: the controller turns off
FAILED = dongle.Status(False, cable=True)   # one 04 not answered


class Panel:
    """A Controller with a clock of its own, fed one status every `step` seconds. After each reading it keeps, it waits for
    the history thread, which reads the clock when it writes."""

    def __init__(self, path):
        from novalite.ui_painel.controller import Controller
        self.now = [100000.0]
        self.c = Controller(path, lambda: self.now[0])
        self.c.alerts.full_enabled = True
        self.notices, self.recorded, self.loads = [], [], [0]
        self.c.notice.connect(self.notices.append)
        self.c._record.connect(self.recorded.append)
        self.c.history.connect(lambda *_: self.loads.__setitem__(0, self.loads[0] + 1))

    def feed(self, *statuses, step=2.0):
        for status in statuses:
            if isinstance(status, (int, float)):
                self.now[0] += status
                continue
            kept, loads = len(self.recorded), self.loads[0]
            self.c.accept(status)
            if len(self.recorded) > kept:
                wait(lambda: self.loads[0] > loads)
            self.now[0] += step

    def full(self):
        return [n for n in self.notices if n.title == "Carga completa"]

    def close(self):
        self.c.close()


@pytest.fixture
def panel(tmp_path):
    QApplication.instance() or QApplication([])
    p = Panel(tmp_path / "h.db")
    yield p
    p.close()


def test_by_cable_the_charge_ends_once(panel):
    panel.feed(*[wired(99, True)] * 6, *[wired(100, False)] * 6)
    assert len(panel.full()) == 1
    assert (panel.recorded[-1].percent, panel.recorded[-1].charging) == (100, False)
    panel.feed(*[wired(98, True)] * 3, *[wired(100, False)] * 3)       # the charger tops it up while plugged in
    assert len(panel.full()) == 1
    panel.feed(*[wired(97, False)] * 6, *[wired(96, True)] * 3, *[wired(100, False)] * 3)     # it was used: a new charge
    assert len(panel.full()) == 2


def test_one_reading_that_fails_does_not_lose_the_end(panel):
    panel.feed(*[wired(99, True)] * 3, FAILED, wired(100, False))
    assert len(panel.full()) == 1


@pytest.mark.parametrize("before, after", [(60, 59), (99, 100), (100, 100)])
def test_taking_the_cable_out_is_not_the_end_of_a_charge(tmp_path, before, after):
    """Charging by cable, the cable is taken out and the controller turned on again through the dongle: no notice, and the
    readings kept, as the estimates see them, have no completed charge. The discharge after it is kept."""
    from novalite.battery.estimate import charges
    from novalite.battery.store import Store
    QApplication.instance() or QApplication([])
    p = Panel(tmp_path / "h.db")
    try:
        p.feed(*[wired(before, True)] * 12, GONE, GONE, 3, *[through_dongle(after, False)] * 40, step=5.0)
        p.feed(*[through_dongle(after - 1, False)] * 3, step=5.0)
        assert p.full() == []
    finally:
        p.close()
    with Store(tmp_path / "h.db") as store:
        readings = store.readings()
    assert [c.end for c in charges(readings)] == [None]
    assert [r.percent for r in readings if not r.charging][-1] == after - 1
    assert any(not r.charging and r.percent == after for r in readings)


def test_a_charge_through_the_dongle_ends_as_before(panel):
    panel.feed(*[through_dongle(99, True)] * 3, *[through_dongle(100, False)] * 3)
    assert len(panel.full()) == 1


def test_the_cable_goes_into_the_history_as_the_dongle_does(tmp_path):
    """The same rule (RECORD_GAP): a level that wavers every 2 s is kept once in 10 s."""
    QApplication.instance() or QApplication([])
    kept = []
    for name, status in (("cable", wired), ("dongle", through_dongle)):
        p = Panel(tmp_path / f"{name}.db")
        try:
            p.feed(*[status(70 + i % 2, True) for i in range(20)], *[status(71 - i % 2, False) for i in range(20)])
        finally:
            p.close()
        kept.append(p.recorded)
    assert kept[0] == kept[1] and 4 <= len(kept[0]) <= 10


def test_the_time_to_a_full_charge_shows_by_cable_after_a_completed_one(tmp_path):
    """A charge by cable from 50% to the end, a point a minute; then, a day later, a new one by cable from 60%."""
    QApplication.instance() or QApplication([])
    p, emitted = Panel(tmp_path / "h.db"), []
    p.c.history.connect(lambda *args: emitted.append(args))
    try:
        for minute in range(51):
            p.feed(wired(50 + minute, True), step=60.0)
        p.feed(*[wired(100, False)] * 3, step=60.0)
        p.feed(GONE, 86400)
        p.feed(*[wired(60, True)] * 3, step=30.0)
        wait(lambda: emitted and emitted[-1][3] is not None)
        charge = emitted[-1][3]
        assert 30 * 60 <= charge.seconds <= 45 * 60 and charge.confidence == "medium"
        assert page.charge_text(a5.Battery(60, True), charge).startswith("Carga completa em cerca de")
    finally:
        p.close()


def test_the_wait_after_a_lost_charge_is_the_one_the_history_uses():
    import inspect
    from novalite.battery.estimate import charges
    from novalite.ui_painel.controller import CHARGE_END
    assert inspect.signature(charges).parameters["max_gap"].default == CHARGE_END
