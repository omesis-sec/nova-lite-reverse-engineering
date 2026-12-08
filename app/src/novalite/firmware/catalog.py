"""The firmware this program accepts and the only images it may flash, all pinned by SHA-256.

Why pinned: the dongle's boot code checks the application header but not the whole application, and the update button is
read by the application itself. A broken image with valid CRCs could leave the dongle with no way back by software.
"""
from dataclasses import dataclass

from ..i18n import mark

DONGLE_V16_SHA256 = "6fdf627ec7f55aeae97cc17312d9c11107bafdbf989fd5f28dbd23d9a34a0a33"


@dataclass(frozen=True)
class Edit:
    offset: int          # in app.bin
    old_sha256: str      # of the bytes being replaced
    new: bytes


@dataclass(frozen=True)
class Image:
    id: str
    title: str
    description: str
    source_sha256: str
    result_sha256: str
    edits: tuple = ()


# Makes the dongle relay A5 command 0x04 (battery) both ways: PC -> controller and controller -> PC.
# 0x48C0 turns an unreachable test for command 2 into a test for command 4; 0x4A44 is the dead block it jumps to:
#   r0=r7+100; if r4 eq r0 goto CTRL
#   r1=r5; r2=r6; call send_raw; goto exit                            ; from USB, to the controller
#   CTRL: r0=0; h[r7+144]=r0                                          ; select the vendor USB endpoint
#   r0=r7+136; r1=r5; r2=r6; call send_raw; goto exit                 ; from the controller, to USB
BATTERY_V2 = Image(
    id="dongle-battery-v2",
    title=mark("Patch de bateria (v2)"),
    description=mark("Firmware V16 com a leitura da bateria do controle pelo dongle."),
    source_sha256=DONGLE_V16_SHA256,
    result_sha256="35888fe507e3051f0a06532985a659047df3457fac11a4c87fce7e1558edcdde",
    edits=(
        Edit(0x48C0, "bb7208bc9b5d7c04f1236a82a0093a5e33f40423d5ba8d4266f7092c3ba43b62", bytes.fromhex("41")),
        Edit(0x4A44, "72970df8796b69b14a0e236a2c016578a98b8a2de4616544a6654c20f6263683", bytes.fromhex(
            "70fc640004f20500" "51086208bff39cf9" "fe1e007010f79070" "70fc880051086208" "bff392f9f41e")),
    ),
)

ORIGINAL_V16 = Image(
    id="dongle-original-v16",
    title=mark("Firmware oficial V16"),
    description=mark("Sem modificações."),
    source_sha256=DONGLE_V16_SHA256,
    result_sha256=DONGLE_V16_SHA256,
)

IMAGES = {i.id: i for i in (BATTERY_V2, ORIGINAL_V16)}
FLASHABLE_SHA256 = frozenset(i.result_sha256 for i in IMAGES.values())
