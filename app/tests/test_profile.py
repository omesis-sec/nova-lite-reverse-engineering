"""The controller's profile and its session by cable, against a fake controller. No hardware."""
import inspect
import os
from pathlib import Path

import pytest

from novalite.device import a5, dongle
from novalite.device import profile as prof
from novalite.device.profile import Deadzone, Profile, ProfileError, SessionError



def sample():
    """A whole valid profile made here: the factory dead zones (10 and 6 on the sticks, 5 and 5 on the triggers), no turbo,
    speed 0, and every other byte set to a pattern, so the tests see whether it is kept. The factory profile itself is rebuilt from the firmware, and the one read
    from the controller is the user's, so neither is copied into this project."""
    data = bytearray((i * 37 + 11) & 0xFF for i in range(prof.SIZE))
    data[2:4] = prof.SIZE.to_bytes(2, "big")
    data[0x0A:0x0E] = bytes([5, 5, 5, 5])
    data[0x10:0x14] = bytes([10, 6, 10, 6])
    data[prof.TURBO_SPEED:prof.TURBO_MASK + 4] = bytes(5)
    data[:2] = a5.profile_crc(data[2:]).to_bytes(2, "big")
    return bytes(data)


SAMPLE = sample()


def research(name):
    """A file of the research next to the app (re/perfil_controle), only read. A test that needs one is skipped without it."""
    for folder in Path(__file__).resolve().parents:     # app/tests, or app/.worktrees/<id>/tests
        if (folder / "re" / "perfil_controle").is_dir():
            return folder / "re" / "perfil_controle" / name
    return Path(name)


def real_profile():
    """The profile read from the user's controller, from NOVALITE_PROFILE or from re/perfil_controle/aparelho."""
    if os.environ.get("NOVALITE_PROFILE"):
        return Path(os.environ["NOVALITE_PROFILE"])
    return research("aparelho/perfil_real.bin")


def frags(command, data, size=59):
    """A4 fragments built here independently of a5.py, as the firmware does (re/protocolo/A5_SPEC.md, 2.2)."""
    out, index, start = [], 1, 0
    while True:
        chunk = data[start:start + size]
        body = bytes([0xA4, len(chunk) + 5, command, index]) + chunk
        out.append(body + bytes([sum(body) & 0xFF]))
        if len(chunk) < size:
            return out
        index, start = index + 1, start + size


def frame(command, data=b""):
    body = bytes([0xA5, len(data) + 4, command]) + data
    return body + bytes([sum(body) & 0xFF])


def changed(a, b):
    return [i for i in range(len(a)) if a[i] != b[i]]


# The profile

def test_the_crc_is_crc16_modbus():
    assert a5.profile_crc(b"123456789") == 0x4B37      # the CRC-16/MODBUS check value
    assert a5.valid_profile(SAMPLE)


def test_the_factory_profile_of_the_research_is_valid_and_survives_a_change():
    path = research("t70a_padrao_reconstruido.bin")
    if not path.is_file():
        pytest.skip(f"No factory profile at {path}")
    data = path.read_bytes()
    assert data[:4] == bytes.fromhex("9cf400f0")
    p = Profile(data)
    assert (p.left, p.right, p.turbo, p.turbo_speed) == (Deadzone(10, 6), Deadzone(10, 6), frozenset(), 0)
    assert (p.lt, p.rt) == (Deadzone(5, 5), Deadzone(5, 5))
    new = p.with_changes(left=Deadzone(0, 0))
    assert set(changed(data, new.data)) <= {0, 1, 0x10, 0x11}
    assert Profile(new.data) == new and new.with_changes(left=p.left) == p
    new = p.with_changes(lt=Deadzone(20, 0), rt=Deadzone(0, 30))
    assert set(changed(data, new.data)) == {0, 1, 0x0A, 0x0B, 0x0C, 0x0D}
    assert new.with_changes(lt=p.lt, rt=p.rt) == p


def test_the_real_profile_is_valid_and_survives_changes():
    path = real_profile()
    if not path.is_file():
        pytest.skip(f"No profile read from the controller at {path}")
    data = path.read_bytes()
    assert len(data) == 240 and int.from_bytes(data[2:4], "big") == 240
    assert int.from_bytes(data[:2], "big") == a5.profile_crc(data[2:])
    p = Profile(data)
    assert p.data == data
    new = p.with_changes(left=Deadzone(3, 4), right=Deadzone(5, 7), turbo={"A": "A" not in p.turbo, "RT": True},
                         turbo_speed=(p.turbo_speed + 1) % 3 if p.turbo_speed in prof.TURBO_SPEEDS else 0)
    assert set(changed(data, new.data)) <= {0, 1, 0x10, 0x11, 0x12, 0x13, 0x50, 0x51, 0x52, 0x53, 0x54}
    assert a5.valid_profile(new.data) and a5.write_profile(new.data) == frags(0xD7, new.data)
    back = new.with_changes(left=p.left, right=p.right, turbo={"A": "A" in p.turbo, "RT": "RT" in p.turbo},
                            turbo_speed=p.turbo_speed if p.turbo_speed in prof.TURBO_SPEEDS else None)
    if p.turbo_speed in prof.TURBO_SPEEDS:
        assert back.data == data
    else:
        assert set(changed(data, back.data)) <= {0, 1, 0x50}


def test_the_real_profile_keeps_its_other_236_bytes_when_the_triggers_change():
    path = real_profile()
    if not path.is_file():
        pytest.skip(f"No profile read from the controller at {path}")
    data = path.read_bytes()
    p = Profile(data)
    new = p.with_changes(lt=Deadzone(20, 3), rt=Deadzone(1, 40))
    assert (new.lt, new.rt) == (Deadzone(20, 3), Deadzone(1, 40))
    assert set(changed(data, new.data)) == {0, 1, 0x0A, 0x0B, 0x0C, 0x0D}
    assert [i for i in range(240) if i not in range(0x0A, 0x0E) and new.data[i] != data[i]] == [0, 1]   # the CRC only
    assert a5.valid_profile(new.data) and new.with_changes(lt=p.lt, rt=p.rt).data == data


def test_reads_the_fields():
    p = Profile(SAMPLE)
    assert (p.left, p.right) == (Deadzone(10, 6), Deadzone(10, 6))
    assert (p.lt, p.rt) == (Deadzone(5, 5), Deadzone(5, 5)) == (p.deadzone("lt"), p.deadzone("rt"))
    assert p.turbo == frozenset() and p.turbo_speed == 0


@pytest.mark.parametrize("data", [SAMPLE[:239], SAMPLE + b"\0", b"", bytes(240)])
def test_wrong_size_is_refused(data):
    with pytest.raises(ProfileError):
        Profile(data)


def test_wrong_length_field_is_refused_even_with_its_crc():
    data = bytearray(SAMPLE)
    data[2:4] = (200).to_bytes(2, "big")
    data[:2] = a5.profile_crc(data[2:200]).to_bytes(2, "big")
    with pytest.raises(ProfileError):
        Profile(bytes(data))


@pytest.mark.parametrize("offset", [0, 1, 0x10, 0x60, 239])
def test_wrong_crc_is_refused(offset):
    data = bytearray(SAMPLE)
    data[offset] ^= 0x01
    with pytest.raises(ProfileError):
        Profile(bytes(data))


def test_profile_is_immutable():
    p = Profile(bytearray(SAMPLE))
    assert isinstance(p.data, bytes)
    with pytest.raises(AttributeError):
        p.data = bytes(240)


@pytest.mark.parametrize("change, fields", [
    (dict(left=Deadzone(5, 6)), {0x10}),
    (dict(left=Deadzone(10, 0)), {0x11}),
    (dict(right=Deadzone(0, 20)), {0x12, 0x13}),
    (dict(lt=Deadzone(20, 5)), {0x0A}),
    (dict(lt=Deadzone(5, 0)), {0x0B}),
    (dict(rt=Deadzone(30, 40)), {0x0C, 0x0D}),
    (dict(lt=Deadzone(0, 0), rt=Deadzone(0, 0)), {0x0A, 0x0B, 0x0C, 0x0D}),
    (dict(turbo={"A": True}), {0x54}),
    (dict(turbo={"LT": True, "RT": True}), {0x53}),
    (dict(turbo_speed=2), {0x50}),
])
def test_a_change_touches_only_its_field_and_the_crc(change, fields):
    new = Profile(SAMPLE).with_changes(**change)
    assert set(changed(SAMPLE, new.data)) - {0, 1} == fields
    assert a5.valid_profile(new.data) and new.data[:2] != SAMPLE[:2]


def test_unknown_bytes_are_kept():
    data = bytearray(SAMPLE)
    data[4:9] = b"\x11\x22\x33\x44\x55"                 # unknown
    data[0x5E:0x70] = bytes(range(1, 19))               # unknown
    data[0x51:0x55] = (0x80000001).to_bytes(4, "big")   # a turbo bit outside the 8 buttons, and A
    data[:2] = a5.profile_crc(data[2:]).to_bytes(2, "big")
    p = Profile(bytes(data))
    assert p.turbo == {"A"}
    new = p.with_changes(left=Deadzone(1, 2), turbo={"A": False, "B": True}, turbo_speed=1)
    assert set(changed(p.data, new.data)) == {0, 1, 0x10, 0x11, 0x50, 0x54}
    assert new.data[0x51:0x55] == (0x80000002).to_bytes(4, "big")
    assert new.turbo == {"B"} and new.left == Deadzone(1, 2) and new.turbo_speed == 1


def test_turbo_bits_follow_the_shortcut_mask():
    mask = sum(1 << bit for bit in prof.TURBO_BUTTONS.values())
    assert mask == 0x3DB
    every = Profile(SAMPLE).with_changes(turbo=dict.fromkeys(prof.TURBO_BUTTONS, True))
    assert every.data[0x51:0x55] == (0x3DB).to_bytes(4, "big") and every.turbo == set(prof.TURBO_BUTTONS)


@pytest.mark.parametrize("change", [
    dict(left=Deadzone(101, 0)), dict(left=Deadzone(-1, 0)), dict(right=Deadzone(0, 101)),
    dict(left=Deadzone(50, 50)), dict(right=Deadzone(99, 1)), dict(left=Deadzone(10.0, 6)),
    dict(left=Deadzone(True, 6)), dict(turbo={"M": True}), dict(turbo={"HOME": True}),
    dict(lt=Deadzone(101, 0)), dict(lt=Deadzone(-1, 0)), dict(rt=Deadzone(0, 101)), dict(lt=Deadzone(50, 50)),
    dict(rt=Deadzone(99, 1)), dict(rt=Deadzone(5.0, 5)), dict(lt=Deadzone(5, False)),
    dict(turbo_speed=3), dict(turbo_speed=-1), dict(turbo_speed=255),
])
def test_invalid_changes_are_refused(change):
    with pytest.raises(ProfileError):
        Profile(SAMPLE).with_changes(**change)


def test_limits_that_are_allowed():
    p = Profile(SAMPLE).with_changes(left=Deadzone(0, 99), right=Deadzone(99, 0), lt=Deadzone(99, 0), rt=Deadzone(0, 99),
                                     turbo_speed=0)
    assert (p.left, p.right, p.lt, p.rt) == (Deadzone(0, 99), Deadzone(99, 0), Deadzone(99, 0), Deadzone(0, 99))


# Packets and fragments

def test_d7_is_fragmented_as_the_controller_expects_byte_by_byte():
    reports = a5.write_profile(SAMPLE)
    assert [len(r) for r in reports] == [64, 64, 64, 64, 9]
    for i, report in enumerate(reports):
        size = 64 if i < 4 else 9
        body = bytes([0xA4, size, 0xD7, i + 1]) + SAMPLE[59 * i:59 * i + size - 5]
        assert report == body + bytes([sum(body) & 0xFF])
    assert reports[-1][4:8] == SAMPLE[236:]
    assert reports == frags(0xD7, SAMPLE)


@pytest.mark.parametrize("data", [SAMPLE[:239], bytes(240), SAMPLE[:-1] + b"\1", b""])
def test_d7_takes_only_a_whole_valid_profile(data):
    with pytest.raises(ValueError):
        a5.write_profile(data)


def test_a_payload_that_fills_the_fragments_ends_with_an_empty_one():
    assert a5._fragments(0xD7, bytes(118)) == frags(0xD7, bytes(118))
    assert [len(r) for r in a5._fragments(0xD7, bytes(118))] == [64, 64, 5]


def test_fixed_packets():
    assert a5.CONTROLLER_QUERIES == {0xD3: frame(0xD3), 0xD6: frame(0xD6), 0xE2: frame(0xE2), 0x04: frame(0x04)}
    assert a5.CONTROLLER_QUERIES[0xE2] == a5.QUERIES[0xE2] == bytes.fromhex("a504e28b")
    assert a5.CONTROLLER_QUERIES[0x04] == a5.QUERIES[0x04] == bytes.fromhex("a50404ad")
    assert a5.CONTROLLER_QUERIES[0xD6] == bytes.fromhex("a504d67f")
    assert a5.CONTROLLER_QUERIES[0xD3] == bytes.fromhex("a504d37c")
    assert a5.PERSIST == frame(0x0E) == bytes.fromhex("a5040eb7")


def test_nothing_else_can_be_built():
    """Every packet comes from a fixed constant or a builder that only takes a valid profile. A new public function
    in a5.py has to be added here on purpose."""
    public = {name for name, f in inspect.getmembers(a5, inspect.isfunction) if not name.startswith("_")
              and f.__module__ == a5.__name__}
    assert public == {"parse", "answers", "battery", "identity", "usb_mode", "profile_crc", "valid_profile",
                      "write_profile", "fragment"}
    assert set(a5.QUERIES) == {0x04, 0xE2, 0xFA}        # the dongle's list did not grow


@pytest.mark.parametrize("cmd", [0xD3, 0xD6, 0xD7, 0x0E])
def test_the_dongle_never_gets_the_controller_packets(cmd):
    with pytest.raises(KeyError):
        dongle.query(None, cmd)


def reassemble(reports, limit=240, command=0xD6):
    parts = a5.Reassembly(command, limit)
    for report in reports:
        data = parts.add(report.ljust(64, b"\0"))
        if data is not None:
            return data
    return None


def test_d6_fragments_are_joined_with_usb_padding():
    assert reassemble(frags(0xD6, SAMPLE)) == SAMPLE
    assert reassemble(frags(0xD6, bytes(118)), limit=240) == bytes(118)


def test_other_reports_are_not_part_of_the_reply():
    reports = frags(0xD6, SAMPLE)
    noise = [frame(0x04, b"\x3b\x00"), frags(0xD7, b"\1")[0], b"\0" * 64, b"\xa4"]
    assert reassemble([noise[0], reports[0], noise[1], reports[1], noise[2], *reports[2:4], noise[3], reports[4]]) \
        == SAMPLE


def test_truncated_sequence_never_completes():
    assert reassemble(frags(0xD6, SAMPLE)[:4]) is None


@pytest.mark.parametrize("broken", [
    lambda r: [r[1], r[0], *r[2:]],                     # out of order
    lambda r: [r[0], *r[2:]],                           # one missing
    lambda r: [r[0], r[0], *r[1:]],                     # repeated
    lambda r: [r[0][:-1] + bytes([r[0][-1] ^ 1]), *r[1:]],         # wrong checksum
    lambda r: [r[0][:30], *r[1:]],                      # cut short of its own length
    lambda r: [bytes([0xA4, 70]) + r[0][2:], *r[1:]],   # length above a report
])
def test_broken_sequences_are_refused(broken):
    with pytest.raises(a5.FragmentError):
        reassemble(broken(frags(0xD6, SAMPLE)))


def test_too_long_is_refused():
    with pytest.raises(a5.FragmentError):
        reassemble(frags(0xD6, SAMPLE + bytes(59)))
    with pytest.raises(a5.FragmentError):
        reassemble(frags(0xD6, SAMPLE + b"\0"))
    with pytest.raises(a5.FragmentError):
        reassemble(frags(0xD6, bytes(59 * 10)))


# The session, with a fake controller

class FakeController:
    """Answers like the V70 firmware by cable: reports of 65 bytes with ID 0; D6, D7, D3 and 0E. It joins incoming A4
    fragments the way the firmware does (its length byte, the last one shorter than 64) and applies D7 at once."""

    def __init__(self, profile=SAMPLE, noise=(), silent=False, unsupported=False, d6_reply=None):
        self.profile, self.noise, self.silent, self.unsupported = profile, list(noise), silent, unsupported
        self.d6_reply = d6_reply
        self.queue, self.written, self.persisted = list(self.noise), [], 0
        self.incoming = None

    def write_report(self, report, timeout):
        assert len(report) <= 65 and report[0] == 0
        packet = bytes(report[1:])
        self.written.append(packet)
        if self.silent:
            return
        if packet[0] == 0xA4:
            size = packet[1]
            if packet[3] == 1:
                self.incoming = bytearray()
            self.incoming += packet[4:size - 1]
            if size < 64:
                self.reply_to(packet[2], bytes(self.incoming))
        else:
            self.reply_to(packet[2], packet[3:packet[1] - 1])

    def reply_to(self, cmd, data):
        if self.unsupported:
            out = [frame(0xFF, bytes([cmd]))]
        elif cmd == 0xD6:
            out = self.d6_reply if self.d6_reply is not None else frags(0xD6, self.profile)
        elif cmd == 0xD3:
            out = [frame(0xD3, bytes.fromhex("8403f0009402"))]
        elif cmd == 0xD7:
            ok = a5.valid_profile(data)
            if ok:
                self.profile = data
            out = [frame(0xD7, b"\0" if ok else b"\1")]
        elif cmd == 0xE2:
            out = [frame(0xE2, V70_IDENTITY)]
        elif cmd == 0x0E:
            self.persisted += 1
            out = [frame(0x0E, b"\0")]
        else:
            out = [frame(0xFF, bytes([cmd]))]
        self.queue += self.noise + out

    def read_report(self, timeout):
        return (b"\0" + self.queue.pop(0)).ljust(65, b"\0") if self.queue else None


T = 0.05
V70_IDENTITY = bytes.fromhex("700000") + b"ZJ-T4N_LI"       # t80b, 3.2: the name cut to nine letters


def test_read_write_persist_round_trip():
    dev = FakeController()
    p = prof.read(dev, T)
    assert p.data == SAMPLE and dev.written == [bytes.fromhex("a504d67f")]
    new = p.with_changes(right=Deadzone(4, 3), turbo={"RB": True})
    prof.write(dev, new, T)
    assert dev.profile == new.data and dev.persisted == 0
    assert dev.written[1:] == a5.write_profile(new.data)
    prof.persist(dev, T)
    assert dev.persisted == 1 and dev.written[-1] == bytes.fromhex("a5040eb7")
    again = prof.read(dev, T)
    assert again == new and set(changed(SAMPLE, again.data)) == {0, 1, 0x12, 0x13, 0x54}


def test_stale_and_foreign_reports_are_skipped():
    dev = FakeController(noise=[frame(0x04, b"\x3b\x00"), frame(0xE2, b"\x70\0\0x")])
    assert prof.read(dev, T).data == SAMPLE
    prof.write(dev, prof.read(dev, T).with_changes(turbo_speed=1), T)
    assert dev.profile[0x50] == 1


def test_capacity():
    assert prof.capacity(FakeController(), T) == (900, 240, 660)


def test_identity():
    dev = FakeController(noise=[frame(0x04, b"\x3b\x00")])
    assert prof.identity(dev, T) == a5.Identity(70, "ZJ-T4N_LI")
    assert dev.written == [bytes.fromhex("a504e28b")]


def test_a_short_identity_is_an_error():
    dev = FakeController()
    dev.reply_to = lambda cmd, data: dev.queue.append(frame(0xE2, b"\x70"))
    with pytest.raises(SessionError, match="E2"):
        prof.identity(dev, T)


def test_write_takes_only_a_profile():
    with pytest.raises(TypeError):
        prof.write(FakeController(), SAMPLE, T)


def test_write_reports_a_refused_crc():
    dev = FakeController()
    dev.reply_to = lambda cmd, data: dev.queue.append(frame(0xD7, b"\1"))
    with pytest.raises(SessionError, match="CRC"):
        prof.write(dev, Profile(SAMPLE), T)


@pytest.mark.parametrize("call", [prof.read, prof.persist, prof.capacity, prof.identity,
                                  lambda dev, t: prof.write(dev, Profile(SAMPLE), t)])
def test_silence_is_an_error(call):
    with pytest.raises(SessionError, match="No reply"):
        call(FakeController(silent=True), T)


def test_unsupported_is_an_error():
    with pytest.raises(SessionError, match="not supported"):
        prof.read(FakeController(unsupported=True), T)


@pytest.mark.parametrize("reply, error", [
    (frags(0xD6, SAMPLE)[::-1], SessionError),
    (frags(0xD6, SAMPLE + bytes(59)), SessionError),
    (frags(0xD6, SAMPLE)[:4], SessionError),
    ([frame(0xD6, SAMPLE[:40])], ProfileError),
])
def test_a_bad_d6_reply_is_refused(reply, error):
    with pytest.raises(error):
        prof.read(FakeController(d6_reply=reply), T)


def test_a_profile_with_a_bad_crc_is_refused_on_read():
    bad = SAMPLE[:0x10] + b"\x05" + SAMPLE[0x11:]
    with pytest.raises(ProfileError):
        prof.read(FakeController(profile=bad), T)
