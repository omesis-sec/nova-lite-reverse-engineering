import json
import threading
import uuid
from types import SimpleNamespace

import pytest

from novalite.device import jl_dll
from novalite.device.jl_dll import DllError
from novalite.device.uboot import UpdateDevice
from novalite.firmware import builder, catalog, flash
from novalite.ui_instalador import worker

DONGLE, CONTROLLER = UpdateDevice("E", "BD19"), UpdateDevice("F", "BR23")
IDS = (b"AC632N_TRANS", b"T4ND" + b"\xff" * 27)


class FakeDll:
    def __init__(self, device_ids=IDS, error=None):
        self.ids, self.error, self.written = device_ids, error, []

    def __call__(self, _path):
        return self

    def load(self, data):
        self.data = data
        return IDS

    def device_ids(self, _letter):
        return self.ids

    def upgrade(self, letter, on_progress):
        self.written.append(letter)
        on_progress(40)
        if self.error:
            raise self.error
        on_progress(100)


@pytest.fixture
def patched(original):
    return builder.build(original, catalog.BATTERY_V2).data


def run(data, devices, dll):
    events = []
    finds = iter(devices) if isinstance(devices, list) else devices
    flash.run(data, "x.dll", events.append, lambda: next(finds), dll)
    return events


def test_success(patched):
    dll = FakeDll()
    events = run(patched, [[DONGLE], [DONGLE]], dll)
    assert dll.written == ["E"]
    assert [e for e in events if "progress" in e] == [{"progress": 40}, {"progress": 100}]


@pytest.mark.parametrize("devices", [[], [CONTROLLER], [DONGLE, CONTROLLER], [DONGLE, UpdateDevice("G", "BD19")],
                                     [UpdateDevice("E", "")], [UpdateDevice("E", "BD29")]])
def test_wrong_devices_are_refused(patched, devices):
    dll = FakeDll()
    with pytest.raises(flash.FlashRefused):
        run(patched, [devices] * 2, dll)
    assert dll.written == []


def test_unknown_firmware_is_refused(patched):
    dll = FakeDll()
    with pytest.raises(flash.FlashRefused):
        run(patched[:-1] + bytes([patched[-1] ^ 1]), [[DONGLE]] * 2, dll)
    assert dll.written == []


@pytest.mark.parametrize("ids", [(b"AC695X", b"T4NE"), (b"AC632N_TRANS", b"T4NE"), (b"", b""), (b"\xff" * 31, b"\xff" * 31)])
def test_firmware_of_another_device_is_refused(patched, ids):
    dll = FakeDll(ids)
    with pytest.raises(flash.FlashRefused):
        run(patched, [[DONGLE]] * 2, dll)
    assert dll.written == []


def test_device_swapped_during_the_checks(patched):
    dll = FakeDll()
    with pytest.raises(flash.FlashRefused):
        run(patched, [[DONGLE], [CONTROLLER]], dll)
    assert dll.written == []


def test_failure_while_writing_is_not_a_refusal(patched):
    with pytest.raises(flash.FlashFailed):
        run(patched, [[DONGLE]] * 2, FakeDll(error=DllError("JL_upgradeDevice devolveu o erro 5")))


def test_a_dll_that_hangs_is_given_up_before_writing(patched, monkeypatch):
    monkeypatch.setattr(flash, "CHECK_SECONDS", 0.05)
    release, dll = threading.Event(), FakeDll()
    dll.device_ids = lambda letter: release.wait(5) and IDS
    with pytest.raises(flash.FlashRefused, match="não respondeu"):
        run(patched, [[DONGLE]] * 2, dll)
    release.set()               # even if it comes back later
    assert dll.written == []


def test_the_dll_gets_time_between_calls(monkeypatch):
    log = []

    def call(name):
        return lambda *args: log.append(name) or 0
    monkeypatch.setattr(jl_dll.time, "sleep", lambda s: log.append(s))
    dll = jl_dll.JieliUpgrader.__new__(jl_dll.JieliUpgrader)
    names = ("JL_loadUfwData", "JL_getUfwPidVid", "JL_queryDevicePidVid", "JL_upgradeDevice")
    dll._dll = SimpleNamespace(**{n: call(n) for n in names})
    dll.load(b"x")
    dll.device_ids("E")
    dll.upgrade("E", lambda percent: None)
    assert log == [x for n in names for x in (jl_dll.SETTLE, n)]


# --- worker process ---

@pytest.fixture(autouse=True)
def own_mutex(monkeypatch):
    """So that a real write going on in this computer does not interfere."""
    monkeypatch.setattr(worker, "MUTEX", f"Local\\NovaLiteTeste-{uuid.uuid4()}")


def work(tmp_path, run_):
    ufw = tmp_path / "a.ufw"
    ufw.write_bytes(b"data")
    events = tmp_path / "events.jsonl"
    code = worker.worker_main([ufw, "x.dll", events, "pt"], run_)
    return code, [json.loads(x) for x in events.read_text("utf-8").splitlines()]


def test_worker_reports_success(tmp_path):
    code, events = work(tmp_path, lambda data, dll, emit: emit({"progress": 100}))
    assert code == 0 and [e.get("state") for e in events] == [None, "done"]


@pytest.mark.parametrize("error,state", [(flash.FlashRefused("não"), "refused"), (flash.FlashFailed("ops"), "failed"),
                                         (ZeroDivisionError(), "failed")])
def test_worker_always_says_how_it_ended(tmp_path, error, state):
    def boom(*_):
        raise error
    code, events = work(tmp_path, boom)
    assert code != 0 and events[-1]["state"] == state and events[-1]["message"]


def test_worker_never_overwrites_a_file(tmp_path):
    events = tmp_path / "e"
    events.write_text("keep")
    with pytest.raises(FileExistsError):
        worker.worker_main([tmp_path / "a", "b", events, "pt"])
    assert events.read_text() == "keep"


def test_job_reads_whole_lines_and_detects_a_dead_worker(tmp_path, monkeypatch):
    path = tmp_path / "e"
    job = worker.ElevatedJob("a", "b", path)
    alive = True
    monkeypatch.setattr(job, "_alive", lambda: alive)
    assert job.poll() == []
    path.write_bytes(b'{"progress": 1}\n{"prog')
    assert job.poll() == [{"progress": 1}]
    path.write_bytes(b'{"progress": 1}\n{"progress": 2}\n')
    assert job.poll() == [{"progress": 2}] and not job.finished
    alive = False
    assert job.poll()[-1]["state"] == "failed" and job.finished
