"""JieLi UFW package reading, in memory only. Nothing here talks to hardware or writes files.

Layout: 64-byte header, then `count` directory entries of 80 bytes, then the file bodies. Header and entries are
ENC-scrambled with key 0xFFFF. Each flash*.bin body holds a JLFS directory and an application area scrambled in 32-byte
blocks with a key that is stored, also scrambled, inside the same flash image.
"""
import binascii
import struct
from dataclasses import dataclass

HEADER_SIZE, ENTRY_SIZE, BLOCK = 64, 80, 32
DIRECTORY_LIMIT = 4096


class UfwError(ValueError):
    """The file is not a UFW package this program understands, or it is damaged."""


def crc16(data):
    return binascii.crc_hqx(bytes(data), 0)


def enc(data, key):
    """JieLi ENC stream (its own inverse)."""
    out = bytearray(data)
    for i in range(len(out)):
        out[i] ^= key & 0xFF
        key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF
    return bytes(out)


def require(ok, message):
    if not ok:
        raise UfwError(message)


def _name(raw):
    try:
        name = bytes(raw).split(b"\0")[0].decode("ascii")
    except UnicodeDecodeError:
        raise UfwError("Nome de arquivo inválido no pacote") from None
    require(bool(name), "Nome de arquivo vazio no pacote")
    return name


@dataclass(frozen=True)
class JlfsEntry:
    name: str
    header_offset: int
    data_offset: int
    size: int
    data_crc: int
    last: int


def jlfs_entry(data, offset):
    header = bytes(data[offset:offset + BLOCK])
    require(len(header) == BLOCK, "Cabeçalho JLFS truncado")
    header_crc, data_crc, pos, size, _attr, _res, last, name = struct.unpack("<HHIIBBH16s", header)
    require(crc16(header[2:]) == header_crc, f"CRC do cabeçalho JLFS em {offset:#x}")
    return JlfsEntry(_name(name), offset, pos, size, data_crc, last)


def seal_jlfs_header(header, data_crc):
    """The same 32-byte header with a new data CRC and a matching header CRC."""
    h = bytearray(header)
    struct.pack_into("<H", h, 2, data_crc)
    struct.pack_into("<H", h, 0, crc16(h[2:]))
    return bytes(h)


def read_chip_key(blob):
    require(len(blob) >= 34 and crc16(blob[:32]) == int.from_bytes(blob[32:34], "little"), "CRC da chave do chip")
    threshold = sum(blob[:16]) & 0xFF
    threshold = 0xAA if threshold >= 0xE0 else 0x55 if threshold <= 0x10 else threshold
    return sum(1 << i for i in range(16) if (blob[16 + i] ^ blob[15 - i]) < threshold)


class FlashImage:
    """One flash*.bin: locates the application area and app.bin, and can write a changed area back."""

    def __init__(self, raw):
        self.raw = bytes(raw)
        require(len(self.raw) >= DIRECTORY_LIMIT, "Imagem de flash pequena demais")
        top = {}
        for offset in range(BLOCK, DIRECTORY_LIMIT, BLOCK):
            entry = jlfs_entry(enc(self.raw[offset:offset + BLOCK], 0xFFFF), 0)
            top[entry.name] = entry
            if entry.last:
                break
        else:
            raise UfwError("Diretório da flash sem fim")
        require("isd_config.ini" in top and "app_dir_head" in top, "Imagem de flash sem as áreas esperadas")
        cfg = top["isd_config.ini"]
        self.key = read_chip_key(self.raw[cfg.data_offset:cfg.data_offset + cfg.size])
        self.base = top["app_dir_head"].data_offset
        require(0 < self.base < len(self.raw), "Início da área do aplicativo inválido")
        self.area = b"".join(enc(self.raw[self.base + rel:self.base + rel + BLOCK], self._block_key(rel))
                             for rel in range(0, len(self.raw) - self.base, BLOCK))
        head = jlfs_entry(self.area, 0)
        require(head.name == "app_area_head", "Área do aplicativo inesperada")
        require(BLOCK <= head.size <= len(self.area), "Tamanho da área do aplicativo inválido")
        require(crc16(self.area[BLOCK:head.size]) == head.data_crc, "CRC da área do aplicativo")
        self.area_size = head.size
        self.app = self._find_app()
        require(self.app.data_offset + self.app.size <= self.area_size, "app.bin fora da área")
        require(crc16(self.app_bytes()) == self.app.data_crc, "CRC do app.bin")

    def _block_key(self, rel):
        return self.key ^ ((rel >> 2) & 0xFFFF)

    def _find_app(self):
        for offset in range(BLOCK, min(DIRECTORY_LIMIT, self.area_size), BLOCK):
            entry = jlfs_entry(self.area, offset)
            if entry.name == "app.bin":
                return entry
            if entry.last:
                break
        raise UfwError("app.bin não encontrado")

    def app_bytes(self):
        return self.area[self.app.data_offset:self.app.data_offset + self.app.size]

    def with_app(self, new_app):
        """The raw flash image with app.bin replaced (same size) and every CRC above it updated."""
        require(len(new_app) == self.app.size, "O app.bin novo precisa ter o mesmo tamanho")
        area = bytearray(self.area)
        area[self.app.data_offset:self.app.data_offset + self.app.size] = new_app
        h = self.app.header_offset
        area[h:h + BLOCK] = seal_jlfs_header(area[h:h + BLOCK], crc16(new_app))
        area[:BLOCK] = seal_jlfs_header(area[:BLOCK], crc16(area[BLOCK:self.area_size]))
        raw = bytearray(self.raw)
        for rel in range(0, len(area), BLOCK):
            block = bytes(area[rel:rel + BLOCK])
            if block != self.area[rel:rel + BLOCK]:
                raw[self.base + rel:self.base + rel + len(block)] = enc(block, self._block_key(rel))
        return bytes(raw)


@dataclass(frozen=True)
class UfwEntry:
    name: str
    entry_offset: int
    offset: int
    size: int
    crc: int

    @property
    def is_flash(self):
        return self.name.startswith("flash") and self.name.endswith(".bin")


class UfwPackage:
    """A UFW file whose header, directory and flash image CRCs were all checked."""

    def __init__(self, data):
        self.data = bytes(data)
        require(len(self.data) > HEADER_SIZE, "Arquivo pequeno demais para ser um UFW")
        self.header = enc(self.data[:HEADER_SIZE], 0xFFFF)
        require(crc16(self.header[2:]) == int.from_bytes(self.header[:2], "little"), "CRC do cabeçalho do UFW")
        count = struct.unpack_from("<H", self.header, 8)[0]
        self.chip = self.header[16:32].split(b"\0")[0].decode("ascii", "replace")
        self.directory_end = HEADER_SIZE + count * ENTRY_SIZE
        require(0 < count <= 64 and self.directory_end <= len(self.data), "Diretório do UFW inválido")
        require(crc16(self.data[HEADER_SIZE:self.directory_end]) == int.from_bytes(self.header[2:4], "little"),
                "CRC do diretório do UFW")
        self.entries = [self._entry(HEADER_SIZE + i * ENTRY_SIZE) for i in range(count)]
        for e in self.flashes():
            require(crc16(self.body(e)) == e.crc, f"CRC de {e.name}")
        require(bool(self.flashes()), "Nenhuma imagem de flash no pacote")

    def _entry(self, at):
        raw = enc(self.data[at:at + ENTRY_SIZE], 0xFFFF)
        _typ, _index, crc, _res, offset, size, _size2 = struct.unpack_from("<HHHHIII", raw)
        require(offset + size <= len(self.data), "Arquivo do pacote fora dos limites")
        return UfwEntry(_name(raw[64:80]), at, offset, size, crc)

    def flashes(self):
        return [e for e in self.entries if e.is_flash]

    def body(self, entry):
        return self.data[entry.offset:entry.offset + entry.size]

    def with_bodies(self, bodies):
        """New package bytes with some bodies replaced ({entry: bytes}, same sizes) and the CRCs updated."""
        data = bytearray(self.data)
        for entry, body in bodies.items():
            require(len(body) == entry.size, f"Tamanho de {entry.name} mudou")
            data[entry.offset:entry.offset + entry.size] = body
            at = entry.entry_offset
            raw = bytearray(enc(data[at:at + ENTRY_SIZE], 0xFFFF))
            struct.pack_into("<H", raw, 4, crc16(body))
            data[at:at + ENTRY_SIZE] = enc(raw, 0xFFFF)
        header = bytearray(self.header)
        struct.pack_into("<H", header, 2, crc16(data[HEADER_SIZE:self.directory_end]))
        struct.pack_into("<H", header, 0, crc16(header[2:]))
        data[:HEADER_SIZE] = enc(header, 0xFFFF)
        return bytes(data)
