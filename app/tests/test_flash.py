import json
import subprocess
import sys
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
CONTROLLER_IDS = (b"AC695X_TRANS" + b"\xff" * 4, b"T4NE")


class FakeDll:
    """`writes=False`: any call to upgrade fails the test, even inside a pytest.raises(FlashRefused)."""

    def __init__(self, device_ids=IDS, error=None, package_ids=None, writes=True):
        self.ids, self.error, self.writes, self.written = device_ids, error, writes, []
        self.package_ids = device_ids if package_ids is None else package_ids

    def __call__(self, _path):
        return self

    def load(self, data):
        self.data = data
        return self.package_ids

    def device_ids(self, _letter):
        if isinstance(self.ids, Exception):
            raise self.ids
        return self.ids

    def upgrade(self, letter, on_progress):
        assert self.writes, "upgrade was called"
        self.written.append(letter)
        on_progress(40)
        if self.error:
            raise self.error
        on_progress(100)


def refusing(**kwargs):
    return FakeDll(writes=False, **kwargs)


@pytest.fixture
def patched(original):
    return builder.build(original, catalog.BATTERY_V2).data


@pytest.fixture(scope="module", params=[catalog.ORIGINAL_V70, catalog.TURBO_LOCK], ids=lambda i: i.id)
def controller_image(request, controller_original):
    return request.param, builder.build(controller_original, request.param).data


@pytest.fixture
def turbo(controller_original):
    return builder.build(controller_original, catalog.TURBO_LOCK).data


def run(data, devices, dll, target=catalog.DONGLE):
    events = []
    finds = iter(devices) if isinstance(devices, list) else devices
    flash.run(target, data, "x.dll", events.append, lambda: next(finds), dll)
    return events


def refused(data, devices, dll, target, match=None):
    with pytest.raises(flash.FlashRefused, match=match):
        run(data, devices, dll, target)
    assert dll.written == []


# --- dongle: as before ---

def test_success(patched):
    dll = FakeDll()
    events = run(patched, [[DONGLE], [DONGLE]], dll)
    assert dll.written == ["E"]
    assert [e for e in events if "progress" in e] == [{"progress": 40}, {"progress": 100}]
    assert events[0] == {"state": "checking", "target": "BD19", "image": "dongle-battery-v2",
                         "sha256": catalog.BATTERY_V2.result_sha256}


@pytest.mark.parametrize("devices", [[], [CONTROLLER], [DONGLE, CONTROLLER], [DONGLE, UpdateDevice("G", "BD19")],
                                     [UpdateDevice("E", "")], [UpdateDevice("E", "BD29")]])
def test_wrong_devices_are_refused(patched, devices):
    refused(patched, [devices] * 2, refusing(), catalog.DONGLE)


def test_the_controller_is_not_the_dongle(patched):
    refused(patched, [[CONTROLLER]] * 2, refusing(), catalog.DONGLE, "é o controle, não o dongle")


def test_unknown_firmware_is_refused(patched):
    refused(patched[:-1] + bytes([patched[-1] ^ 1]), [[DONGLE]] * 2, refusing(), catalog.DONGLE, "não é um dos")


def test_controller_firmware_is_refused_on_the_dongle(turbo):
    refused(turbo, [[DONGLE]] * 2, refusing(), catalog.DONGLE, "é do controle, não do dongle")


@pytest.mark.parametrize("ids", [(b"AC695X", b"T4NE"), (b"AC632N_TRANS", b"T4NE"), (b"", b""), (b"\xff" * 31, b"\xff" * 31)])
def test_firmware_of_another_device_is_refused(patched, ids):
    refused(patched, [[DONGLE]] * 2, refusing(device_ids=ids, package_ids=IDS), catalog.DONGLE)


def test_device_swapped_during_the_checks(patched):
    refused(patched, [[DONGLE], [CONTROLLER]], refusing(), catalog.DONGLE)


def test_failure_while_writing_is_not_a_refusal(patched):
    with pytest.raises(flash.FlashFailed):
        run(patched, [[DONGLE]] * 2, FakeDll(error=DllError("JL_upgradeDevice devolveu o erro 5")))


def test_a_dll_that_hangs_is_given_up_before_writing(patched, monkeypatch):
    monkeypatch.setattr(flash, "CHECK_SECONDS", 0.05)
    release, dll = threading.Event(), refusing()
    dll.device_ids = lambda letter: release.wait(5) and IDS
    with pytest.raises(flash.FlashRefused, match="não respondeu"):
        run(patched, [[DONGLE]] * 2, dll)
    release.set()               # even if it comes back later
    assert dll.written == []


# --- controller ---

def test_controller_success(controller_image):
    image, data = controller_image
    dll = FakeDll(CONTROLLER_IDS)
    events = run(data, [[CONTROLLER], [CONTROLLER]], dll, catalog.CONTROLLER)
    assert dll.written == ["F"] and events[-1] == {"progress": 100}
    assert events[0] == {"state": "checking", "target": "BR23", "image": image.id, "sha256": image.result_sha256}


@pytest.mark.parametrize("devices", [[], [DONGLE], [CONTROLLER, DONGLE], [CONTROLLER, UpdateDevice("G", "BR23")],
                                     [UpdateDevice("F", "")], [UpdateDevice("F", "BR25")], [UpdateDevice("F", "br23")]])
def test_wrong_devices_are_refused_for_the_controller(turbo, devices):
    refused(turbo, [devices] * 2, refusing(device_ids=CONTROLLER_IDS), catalog.CONTROLLER)


def test_the_dongle_is_not_the_controller(turbo):
    refused(turbo, [[DONGLE]] * 2, refusing(device_ids=CONTROLLER_IDS), catalog.CONTROLLER, "é o dongle, não o controle")


@pytest.mark.parametrize("image", [catalog.BATTERY_V2, catalog.ORIGINAL_V16], ids=lambda i: i.id)
def test_dongle_firmware_is_refused_on_the_controller(original, image):
    data = builder.build(original, image).data
    refused(data, [[CONTROLLER]] * 2, refusing(device_ids=CONTROLLER_IDS), catalog.CONTROLLER, "é do dongle, não do controle")


def test_unknown_firmware_is_refused_on_the_controller(turbo):
    data = turbo[:-1] + bytes([turbo[-1] ^ 1])
    refused(data, [[CONTROLLER]] * 2, refusing(device_ids=CONTROLLER_IDS), catalog.CONTROLLER, "não é um dos")


@pytest.mark.parametrize("ids", [(b"", b""), (b"AC695X_TRANS", b""), (b"", b"T4NE"), (b"AC695X", b"T4NE"),
                                 (b"AC695X_TRANS", b"T4ND"), (b"AC632N_TRANS", b"T4NE"), (b"ac695x_trans", b"t4ne"),
                                 (b"AC695X_TRANS2", b"T4NE"), (b"\xff" * 31, b"\xff" * 31)])
def test_controller_ids_must_be_the_expected_ones(turbo, ids):
    refused(turbo, [[CONTROLLER]] * 2, refusing(device_ids=ids, package_ids=CONTROLLER_IDS), catalog.CONTROLLER)


@pytest.mark.parametrize("ids", [IDS, (b"", b""), (b"AC695X", b"T4NE")])
def test_package_and_device_agreeing_is_not_enough_for_the_controller(turbo, ids):
    refused(turbo, [[CONTROLLER]] * 2, refusing(device_ids=ids, package_ids=ids), catalog.CONTROLLER, "não é deste")


@pytest.mark.parametrize("error", [DllError("JL_queryDevicePidVid devolveu o erro 3"), OSError("sem acesso")])
def test_an_error_reading_the_ids_is_refused_not_a_recovery(turbo, error):
    refused(turbo, [[CONTROLLER]] * 2, refusing(device_ids=error, package_ids=CONTROLLER_IDS), catalog.CONTROLLER,
            "verificação do aparelho falhou")


def test_a_dll_that_hangs_is_given_up_before_writing_the_controller(turbo, monkeypatch):
    monkeypatch.setattr(flash, "CHECK_SECONDS", 0.05)
    release, dll = threading.Event(), refusing()
    dll.device_ids = lambda letter: release.wait(5) and CONTROLLER_IDS
    with pytest.raises(flash.FlashRefused, match="não respondeu"):
        run(turbo, [[CONTROLLER]] * 2, dll, catalog.CONTROLLER)
    release.set()
    assert dll.written == []


@pytest.mark.parametrize("later", [[], [UpdateDevice("G", "BR23")], [UpdateDevice("F", "BD19")], [CONTROLLER, DONGLE]])
def test_controller_swapped_during_the_checks(turbo, later):
    refused(turbo, [[CONTROLLER], later], refusing(device_ids=CONTROLLER_IDS), catalog.CONTROLLER, "mudou")


@pytest.mark.parametrize("target", ["", "XX", "bd19", "br23", None, "controle", "dongle"])
def test_unknown_target_is_refused_and_recorded(patched, target):
    dll = refusing()
    with pytest.raises(flash.FlashRefused, match="destino desconhecido"):
        events = []
        flash.run(target, patched, "x.dll", events.append, lambda: [DONGLE], dll)
    assert events[0]["target"] == target and dll.written == []
    with pytest.raises(flash.FlashRefused, match="destino desconhecido"):
        flash.pick_device([DONGLE], target)


def test_pick_device_without_a_target_is_the_dongle():
    """Only for the window, until it says the target (task 04). The elevated process always passes one."""
    assert flash.pick_device([DONGLE]) == DONGLE
    with pytest.raises(flash.FlashRefused):
        flash.pick_device([CONTROLLER])


# --- the real DLL wrapper ---

def fake_wrapper(monkeypatch, log):
    def call(name):
        return lambda *args: log.append((name, args)) or 0
    monkeypatch.setattr(jl_dll.time, "sleep", lambda s: log.append(s))
    dll = jl_dll.JieliUpgrader.__new__(jl_dll.JieliUpgrader)
    names = ("JL_loadUfwData", "JL_getUfwPidVid", "JL_queryDevicePidVid", "JL_upgradeDevice")
    dll._dll = SimpleNamespace(**{n: call(n) for n in names})
    return dll, names


def test_the_dll_gets_time_between_calls(monkeypatch):
    log = []
    dll, names = fake_wrapper(monkeypatch, log)
    dll.load(b"x")
    dll.device_ids("E")
    dll.upgrade("E", lambda percent: None)
    assert [x if x == jl_dll.SETTLE else x[0] for x in log] == [x for n in names for x in (jl_dll.SETTLE, n)]


def test_the_write_never_erases_everything(monkeypatch, turbo):
    """Controller with everything right: the DLL gets erase_all=False (and reset=True, as for the dongle)."""
    log = []
    dll, _ = fake_wrapper(monkeypatch, log)
    dll.load = lambda data: CONTROLLER_IDS
    dll.device_ids = lambda letter: CONTROLLER_IDS
    events = run(turbo, [[CONTROLLER]] * 2, lambda _path: dll, catalog.CONTROLLER)
    [(name, (letter, erase_all, reset, _callback))] = [x for x in log if x != jl_dll.SETTLE]
    assert (name, letter, erase_all, reset) == ("JL_upgradeDevice", b"F", False, True)
    assert events[-1] == {"state": "writing"}


# --- worker process ---

@pytest.fixture(autouse=True)
def own_mutex(monkeypatch):
    """So that a real write going on in this computer does not interfere."""
    monkeypatch.setattr(worker, "MUTEX", f"Local\\NovaLiteTeste-{uuid.uuid4()}")


def work(tmp_path, run_, *target, data=b"data"):
    ufw = tmp_path / "a.ufw"
    ufw.write_bytes(data)
    events = tmp_path / "events.jsonl"
    code = worker.worker_main([ufw, "x.dll", events, "pt", *target], run_)
    return code, [json.loads(x) for x in events.read_text("utf-8").splitlines()]


def test_worker_reports_success(tmp_path):
    code, events = work(tmp_path, lambda target, data, dll, emit: emit({"progress": 100}), "BD19")
    assert code == 0 and [e.get("state") for e in events] == [None, "done"]


@pytest.mark.parametrize("target", ["BD19", "BR23"])
def test_worker_passes_the_target(tmp_path, target):
    seen = []
    code, _ = work(tmp_path, lambda target, *_: seen.append(target), target)
    assert code == 0 and seen == [target]


def test_worker_without_a_target_refuses(tmp_path):
    def never(*_):
        raise AssertionError("run was called")
    code, events = work(tmp_path, never)
    assert code == 1 and events[-1]["state"] == "refused" and "não diz o aparelho" in events[-1]["message"]


@pytest.mark.parametrize("target", [[], ["XX"]])
def test_command_line_without_a_known_target_refuses(tmp_path, target):
    """The real entry point, as the elevated process is started (without elevation): refused before any device lookup."""
    ufw, events = tmp_path / "a.ufw", tmp_path / "e.jsonl"
    ufw.write_bytes(b"data")
    args = [sys.executable, "-B", "-m", "novalite.ui_painel", worker.WORKER_FLAG, ufw, "x.dll", events, "pt", *target]
    assert subprocess.run(args, timeout=60).returncode == 1
    last = json.loads(events.read_text("utf-8").splitlines()[-1])
    assert last["state"] == "refused" and ("não diz o aparelho" if not target else "destino desconhecido") in last["message"]


@pytest.mark.parametrize("target", ["", "XX", "pt", "controle"])
def test_worker_with_an_unknown_target_refuses(tmp_path, target):
    code, events = work(tmp_path, flash.run, target)
    assert code == 1 and events[-1]["state"] == "refused" and "destino desconhecido" in events[-1]["message"]
    assert events[0]["target"] == target


def test_worker_records_target_image_and_refusal(tmp_path, turbo):
    def run_(*args):
        flash.run(*args, find=lambda: [DONGLE], upgrader=refusing())
    code, events = work(tmp_path, run_, "BR23", data=turbo)
    assert code == 1
    assert events[0]["target"] == "BR23" and events[0]["image"] == "controller-turbo-lock"
    assert events[0]["sha256"] == catalog.TURBO_LOCK.result_sha256
    assert events[-1]["state"] == "refused" and "é o dongle, não o controle" in events[-1]["message"]


def test_worker_flashes_the_controller_end_to_end(tmp_path, turbo):
    dll = FakeDll(CONTROLLER_IDS)

    def run_(*args):
        flash.run(*args, find=lambda: [CONTROLLER], upgrader=dll)
    code, events = work(tmp_path, run_, "BR23", data=turbo)
    assert code == 0 and dll.written == ["F"] and events[-1]["state"] == "done"


@pytest.mark.parametrize("error,state", [(flash.FlashRefused("não"), "refused"), (flash.FlashFailed("ops"), "failed"),
                                         (ZeroDivisionError(), "failed")])
def test_worker_always_says_how_it_ended(tmp_path, error, state):
    def boom(*_):
        raise error
    code, events = work(tmp_path, boom, "BD19")
    assert code != 0 and events[-1]["state"] == state and events[-1]["message"]


def test_worker_never_overwrites_a_file(tmp_path):
    events = tmp_path / "e"
    events.write_text("keep")
    with pytest.raises(FileExistsError):
        worker.worker_main([tmp_path / "a", "b", events, "pt", "BD19"])
    assert events.read_text() == "keep"


def test_job_says_the_target(monkeypatch):
    assert worker.ElevatedJob("a", "b", "c")._args[-1] == catalog.DONGLE
    assert worker.ElevatedJob("a", "b", "c", catalog.CONTROLLER)._args[-1] == catalog.CONTROLLER
    exe, params = worker.command(worker.ElevatedJob("a", "b", "c", catalog.CONTROLLER)._args)
    assert params.endswith(" c pt BR23")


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
