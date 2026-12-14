"""Builds a flashable UFW from the user's own copy of the original firmware, and proves what changed."""
import hashlib
from dataclasses import dataclass

from ..i18n import tr
from .catalog import CONTROLLER, DONGLE, FLASHABLE, SOURCE_SHA256
from .ufw import ENTRY_SIZE, HEADER_SIZE, FlashImage, UfwError, UfwPackage, require

PACKAGE_CHIPS = {DONGLE: "AC632N", CONTROLLER: "AC695X"}               # as the UFW header names them
APP_NAMES = {DONGLE: b"ZJ-T4N_DOG", CONTROLLER: b"ZJ-T4N_LITE"}         # inside each app.bin
MODIFIED_SHA256 = frozenset().union(*FLASHABLE.values()) - set(SOURCE_SHA256.values())


def sha256(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class BuildResult:
    data: bytes
    sha256: str
    changed_app_bytes: int
    flash_images: int


def explain(data, target=DONGLE):
    """Why a file cannot be used for `target`."""
    package = None
    try:
        package = UfwPackage(data)
    except UfwError:
        pass
    other = CONTROLLER if target == DONGLE else DONGLE
    if package and package.chip == PACKAGE_CHIPS[other]:
        return OTHER_DEVICE[target]()
    if sha256(data) in MODIFIED_SHA256:
        return tr("Este arquivo já foi modificado. Escolha o original: o instalador aplica o patch.")
    try:
        if package and APP_NAMES[target] in FlashImage(package.body(package.flashes()[0])).app_bytes():
            return OTHER_VERSION[target]()
    except UfwError:
        pass
    return NOT_FIRMWARE[target]()


OTHER_DEVICE = {
    DONGLE: lambda: tr("Este firmware é do controle, não do dongle."),
    CONTROLLER: lambda: tr("Este firmware é do dongle, não do controle."),
}
OTHER_VERSION = {
    DONGLE: lambda: tr("Este firmware do dongle é de outra versão ou foi modificado. Só a V16 oficial foi testada."),
    CONTROLLER: lambda: tr("Este firmware do controle é de outra versão ou foi modificado. Só a V70 oficial foi testada."),
}
NOT_FIRMWARE = {
    DONGLE: lambda: tr("Este arquivo não é o firmware do dongle do Nova Lite ou está danificado."),
    CONTROLLER: lambda: tr("Este arquivo não é o firmware do controle do Nova Lite ou está danificado."),
}


def check_source(data, image):
    if sha256(data) != image.source_sha256:
        raise UfwError(explain(data, image.target))


def apply_edits(app, edits):
    app = bytearray(app)
    for e in edits:
        old = bytes(app[e.offset:e.offset + len(e.new)])
        require(sha256(old) == e.old_sha256, f"Conteúdo inesperado no app.bin em {e.offset:#x}")
        app[e.offset:e.offset + len(e.new)] = e.new
    return bytes(app)


def build(source, image):
    """Bytes of the requested image. Raises UfwError unless every check passes, including the pinned SHA-256."""
    check_source(source, image)
    package = UfwPackage(source)
    data = package.data
    if image.edits:
        bodies = {}
        for entry in package.flashes():
            flash = FlashImage(package.body(entry))
            bodies[entry] = flash.with_app(apply_edits(flash.app_bytes(), image.edits))
        data = package.with_bodies(bodies)
    changed = verify(source, data, image)
    digest = sha256(data)
    require(digest == image.result_sha256, tr("O arquivo gerado não é o esperado. Nada foi salvo."))
    return BuildResult(data, digest, changed, len(package.flashes()))


def verify(source, result, image):
    """Re-reads the result from scratch (all CRCs) and checks that only the planned bytes differ."""
    before, after = UfwPackage(source), UfwPackage(result)
    require(len(source) == len(result), "Tamanho do pacote mudou")
    require([(e.name, e.offset, e.size) for e in before.entries] == [(e.name, e.offset, e.size) for e in after.entries],
            "A estrutura do pacote mudou")
    allowed = {e.offset + i for e in image.edits for i in range(len(e.new))}
    outside_a, outside_b = bytearray(source), bytearray(result)
    outside_a[:HEADER_SIZE] = outside_b[:HEADER_SIZE] = bytes(HEADER_SIZE)
    total = 0
    for x, y in zip(before.entries, after.entries):
        if not x.is_flash:
            continue
        for blob, e in ((outside_a, x), (outside_b, y)):        # bodies are compared decoded, below
            blob[e.offset:e.offset + e.size] = bytes(e.size)
            blob[e.entry_offset:e.entry_offset + ENTRY_SIZE] = bytes(ENTRY_SIZE)
        fa, fb = FlashImage(before.body(x)), FlashImage(after.body(y))
        require((fa.base, fa.key) == (fb.base, fb.key), "A chave ou a base da flash mudou")
        require(fa.raw[:fa.base] == fb.raw[:fb.base], "O boot ou o cabeçalho da flash mudou")
        a, b = bytearray(fa.area), bytearray(fb.area)
        start, size = fa.app.data_offset, fa.app.size
        diff = {i for i in range(size) if a[start + i] != b[start + i]}
        require(diff <= allowed, "Bytes não previstos mudaram no app.bin")
        total += len(diff)
        for area, f in ((a, fa), (b, fb)):                      # app.bin and the two CRC pairs above it
            area[start:start + size] = bytes(size)
            area[:4] = area[f.app.header_offset:f.app.header_offset + 4] = bytes(4)
        require(a == b, "Algo fora do app.bin mudou")
    require(outside_a == outside_b, "Algo fora das imagens de flash mudou")
    return total
