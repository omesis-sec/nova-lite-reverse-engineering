"""The flashing job: every safety check, then the write. Runs in the elevated process and reports events."""
import queue
import threading

from ..device import jl_dll, uboot
from ..i18n import tr
from .builder import sha256
from .catalog import FLASHABLE_SHA256

CHECK_SECONDS = 15


class FlashRefused(RuntimeError):
    """A check failed before anything was written."""


class FlashFailed(RuntimeError):
    """The write started and did not finish."""


def pick_device(devices):
    """The one dongle in update mode. Anything else is refused."""
    if not devices:
        raise FlashRefused(tr("Nenhum dongle em modo de atualização foi encontrado."))
    if len(devices) > 1:
        raise FlashRefused(tr("Há mais de um aparelho em modo de atualização. Deixe só o dongle conectado."))
    device = devices[0]
    if device.chip == uboot.CONTROLLER_CHIP:
        raise FlashRefused(tr("O aparelho em modo de atualização é o controle, não o dongle. Nada foi gravado."))
    if device.chip != uboot.DONGLE_CHIP:
        raise FlashRefused(tr("Aparelho desconhecido em modo de atualização ({chip}). Nada foi gravado.", chip=device.chip))
    return device


def normalize_ids(ids):
    return tuple(x.rstrip(b"\xff\0 ") for x in ids)


def _in_time(work):
    """work(), or DllError if the DLL does not come back. Never for the write itself, which must not be abandoned."""
    result = queue.Queue()

    def target():
        try:
            result.put((work(), None))
        except Exception as e:
            result.put((None, e))
    threading.Thread(target=target, daemon=True).start()
    try:
        value, error = result.get(timeout=CHECK_SECONDS)
    except queue.Empty:
        raise jl_dll.DllError(tr("a ferramenta de gravação não respondeu")) from None
    if error:
        raise error
    return value


def run(data, dll_path, emit, find=uboot.find_update_devices, upgrader=jl_dll.JieliUpgrader):
    """Flashes `data`. `emit(dict)` receives {"state": "checking" | "writing"} and {"progress": 0..100}."""
    emit({"state": "checking"})
    if sha256(data) not in FLASHABLE_SHA256:
        raise FlashRefused(tr("Este arquivo não é um dos firmwares conhecidos. Nada foi gravado."))
    device = pick_device(find())

    def check():
        dll = upgrader(dll_path)
        return dll, normalize_ids(dll.load(data)), normalize_ids(dll.device_ids(device.letter))
    try:
        dll, wanted, actual = _in_time(check)
    except (jl_dll.DllError, OSError) as e:
        raise FlashRefused(tr("A verificação do aparelho falhou: {error}. Nada foi gravado.", error=e)) from e
    if not all(wanted) or wanted != actual:
        raise FlashRefused(tr("O firmware ({wanted}) não é deste aparelho ({actual}). Nada foi gravado.", wanted=wanted, actual=actual))
    if find() != [device]:
        raise FlashRefused(tr("O aparelho mudou durante a verificação. Nada foi gravado."))
    emit({"state": "writing"})
    try:
        dll.upgrade(device.letter, lambda percent: emit({"progress": min(int(percent), 100)}))
    except (jl_dll.DllError, OSError) as e:
        raise FlashFailed(str(e)) from e
