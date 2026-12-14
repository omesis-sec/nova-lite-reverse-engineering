"""Downloads GameSir's own files from where GameSir publishes them. Nothing is kept unless its SHA-256 is the known one."""
import hashlib
import struct
import zlib
from urllib.request import Request, urlopen

from ..device import jl_dll
from ..i18n import tr
from .catalog import CONTROLLER, CONTROLLER_V70_SHA256, DONGLE, DONGLE_V16_SHA256

FIRMWARE_URL = "https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_dog_V16_update_2025-07-16.ufw"
CONTROLLER_FIRMWARE_URL = "https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_lite_V70_2025-07-16.ufw"
TOOL_URL = "https://doc.xiaoji.com/ueditor/php/upload/file/20231208/1702035432333431.zip"      # the manual updater
TIMEOUT, CHUNK, LIMIT = 20, 32 * 1024, 8 * 1024 * 1024
ZIP_ENTRY = struct.Struct("<IHHHHHIIIHH")


class DownloadError(RuntimeError):
    pass


def _open(url):
    return urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=TIMEOUT)


def _read(response, size, progress):
    if not 0 < size <= LIMIT:
        raise DownloadError(tr("O servidor enviou um arquivo inesperado."))
    data = bytearray()
    while len(data) < size:
        chunk = response.read(min(CHUNK, size - len(data)))
        if not chunk:
            raise DownloadError(tr("O download foi interrompido."))
        data += chunk
        progress(len(data) * 100 // size)
    return bytes(data)


def _check(data, sha256):
    if hashlib.sha256(data).hexdigest() != sha256:
        raise DownloadError(tr("O arquivo baixado não é o esperado e foi descartado."))
    return data


def _fetch(url, open_, use):
    try:
        with open_(url) as response:
            return use(response)
    except DownloadError:
        raise
    except (OSError, ValueError, struct.error, zlib.error) as e:
        raise DownloadError(tr("Não foi possível baixar do site da GameSir: {error}", error=e)) from e


def firmware(progress=lambda percent: None, open_=_open, target=DONGLE):
    """The bytes of the official firmware of `target`: V16 for the dongle, V70 for the controller."""
    url, sha256 = {DONGLE: (FIRMWARE_URL, DONGLE_V16_SHA256),
                   CONTROLLER: (CONTROLLER_FIRMWARE_URL, CONTROLLER_V70_SHA256)}[target]
    return _check(_fetch(url, open_, lambda r: _read(r, int(r.headers["Content-Length"]), progress)), sha256)


def tool(folder, progress=lambda percent: None, open_=_open):
    """Path of the writing DLL, saved in `folder`. It is the first file of a 35 MB zip; the download stops after it."""
    def read_first_file(response):
        mark, _, _, method, _, _, _, packed, _, name, extra = ZIP_ENTRY.unpack(response.read(ZIP_ENTRY.size))
        if mark != 0x04034B50 or method != 8 or response.read(name) != jl_dll.DLL_NAME.encode():
            raise DownloadError(tr("O servidor enviou um arquivo inesperado."))
        response.read(extra)
        return zlib.decompressobj(-15).decompress(_read(response, packed, progress), LIMIT)
    data = _check(_fetch(TOOL_URL, open_, read_first_file), jl_dll.DLL_SHA256)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / jl_dll.DLL_NAME
    path.write_bytes(data)
    return path
