"""The flashing job: every safety check, then the write. Runs in the elevated process and reports events.

Every job names its target device (`catalog.DONGLE` or `catalog.CONTROLLER`, the chips of the update mode). The image must
be one of that target's, the one device in update mode must be that chip, and the package and the device must report the
same IDs (for the controller, the exact ones it is known to have).
"""
import queue
import threading

from ..device import jl_dll, uboot
from ..i18n import tr
from . import catalog
from .builder import sha256

CHECK_SECONDS = 15
TARGETS = (catalog.DONGLE, catalog.CONTROLLER)
# (pid, vid) after normalize_ids. Without an entry, the package and the device only have to agree, as the dongle always did.
EXPECTED_IDS = {catalog.CONTROLLER: (b"AC695X_TRANS", b"T4NE")}


class FlashRefused(RuntimeError):
    """A check failed before anything was written."""


class FlashFailed(RuntimeError):
    """The write started and did not finish."""


def _check_target(target):
    if target not in TARGETS:
        raise FlashRefused(tr("Aparelho de destino desconhecido ({target}). Nada foi gravado.", target=target))


def pick_device(devices, target=catalog.DONGLE):
    """The one device of `target` in update mode. Anything else is refused."""
    _check_target(target)
    controller = target == catalog.CONTROLLER
    if not devices:
        raise FlashRefused(tr("Nenhum controle em modo de atualização foi encontrado.") if controller
                           else tr("Nenhum dongle em modo de atualização foi encontrado."))
    if len(devices) > 1:
        raise FlashRefused(tr("Há mais de um aparelho em modo de atualização. Deixe só o controle conectado.") if controller
                           else tr("Há mais de um aparelho em modo de atualização. Deixe só o dongle conectado."))
    device = devices[0]
    if device.chip in TARGETS and device.chip != target:
        raise FlashRefused(tr("O aparelho em modo de atualização é o dongle, não o controle. Nada foi gravado.") if controller
                           else tr("O aparelho em modo de atualização é o controle, não o dongle. Nada foi gravado."))
    if device.chip != target:
        raise FlashRefused(tr("Aparelho desconhecido em modo de atualização ({chip}). Nada foi gravado.", chip=device.chip))
    return device


def _check_image(digest, target):
    if digest in catalog.FLASHABLE[target]:
        return
    if digest in catalog.FLASHABLE[catalog.CONTROLLER]:
        raise FlashRefused(tr("Este firmware é do controle, não do dongle. Nada foi gravado."))
    if digest in catalog.FLASHABLE[catalog.DONGLE]:
        raise FlashRefused(tr("Este firmware é do dongle, não do controle. Nada foi gravado."))
    raise FlashRefused(tr("Este arquivo não é um dos firmwares conhecidos. Nada foi gravado."))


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


def run(target, data, dll_path, emit, find=uboot.find_update_devices, upgrader=jl_dll.JieliUpgrader):
    """Flashes `data` on `target`. `emit(dict)` receives {"state": "checking" | "writing"} and {"progress": 0..100}.

    The first event also says the target and the image (catalog id, None if unknown, and SHA-256), for the record."""
    digest = sha256(data)
    image = next((i.id for i in catalog.IMAGES.values() if i.result_sha256 == digest), None)
    emit({"state": "checking", "target": target, "image": image, "sha256": digest})
    _check_target(target)
    _check_image(digest, target)
    device = pick_device(find(), target)

    def check():
        dll = upgrader(dll_path)
        return dll, normalize_ids(dll.load(data)), normalize_ids(dll.device_ids(device.letter))
    try:
        dll, wanted, actual = _in_time(check)
    except (jl_dll.DllError, OSError) as e:
        raise FlashRefused(tr("A verificação do aparelho falhou: {error}. Nada foi gravado.", error=e)) from e
    expected = EXPECTED_IDS.get(target, wanted)
    if not all(wanted) or wanted != actual or wanted != expected:
        raise FlashRefused(tr("O firmware ({wanted}) não é deste aparelho ({actual}). Nada foi gravado.", wanted=wanted, actual=actual))
    if find() != [device]:
        raise FlashRefused(tr("O aparelho mudou durante a verificação. Nada foi gravado."))
    emit({"state": "writing"})
    try:
        dll.upgrade(device.letter, lambda percent: emit({"progress": min(int(percent), 100)}))
    except (jl_dll.DllError, OSError) as e:
        raise FlashFailed(str(e)) from e
