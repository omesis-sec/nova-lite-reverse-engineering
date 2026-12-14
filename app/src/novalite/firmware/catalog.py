"""The firmware this program accepts and the only images it may flash, all pinned by SHA-256.

Why pinned: the dongle's boot code checks the application header but not the whole application, and the update button is
read by the application itself. A broken image with valid CRCs could leave the dongle with no way back by software.
The controller images get the same care.

Each image belongs to one device (`target`, the chip its update mode reports), so an image is never flashed on the other one.
"""
from dataclasses import dataclass

from ..device.uboot import CONTROLLER_CHIP, DONGLE_CHIP
from ..i18n import mark

DONGLE, CONTROLLER = DONGLE_CHIP, CONTROLLER_CHIP
DONGLE_V16_SHA256 = "6fdf627ec7f55aeae97cc17312d9c11107bafdbf989fd5f28dbd23d9a34a0a33"
CONTROLLER_V70_SHA256 = "7b35ee46a792b29f2f36c9aca26b994929c7e2dec74f8077f7cabc7296d226b9"


@dataclass(frozen=True)
class Edit:
    offset: int          # in app.bin
    old_sha256: str      # of the bytes being replaced
    new: bytes


@dataclass(frozen=True)
class Image:
    id: str
    target: str          # DONGLE or CONTROLLER
    title: str
    description: str
    source_sha256: str
    result_sha256: str
    edits: tuple = ()
    turbo_lock: bool = False        # controller only: has the T patch
    led: str | None = None          # controller only: id of a LedMode, None for the original LED


@dataclass(frozen=True)
class LedMode:
    id: str
    title: str
    description: str


# Makes the dongle relay A5 command 0x04 (battery) both ways: PC -> controller and controller -> PC.
# 0x48C0 turns an unreachable test for command 2 into a test for command 4; 0x4A44 is the dead block it jumps to:
#   r0=r7+100; if r4 eq r0 goto CTRL
#   r1=r5; r2=r6; call send_raw; goto exit                            ; from USB, to the controller
#   CTRL: r0=0; h[r7+144]=r0                                          ; select the vendor USB endpoint
#   r0=r7+136; r1=r5; r2=r6; call send_raw; goto exit                 ; from the controller, to USB
BATTERY_V2 = Image(
    id="dongle-battery-v2",
    target=DONGLE,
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
    target=DONGLE,
    title=mark("Firmware oficial V16"),
    description=mark("Sem modificações."),
    source_sha256=DONGLE_V16_SHA256,
    result_sha256=DONGLE_V16_SHA256,
)

# Controller V70, one 4-byte edit in each flash variant: removes the turbo editing by buttons (M + button, and M twice
# to clear), so the turbo only changes through the profile. In gamepad_process_button_events_and_shortcuts, 0x01E38484
# (r2 = [r11+0x134]) becomes "goto 0x01E385FC", the start of the M + A long press check. Research: t70b, section 1.5.
TURBO_LOCK_EDIT = Edit(0x38364, "e1e94b35cf7e1fe2630cfd0a267e864932f276eb118d134afcf62d6fb351a4dc",
                       bytes.fromhex("c0eaba00"))
TURBO_LOCK = Image(
    id="controller-turbo-lock",
    target=CONTROLLER,
    title=mark("Patch do turbo"),
    description=mark("Firmware V70 sem os atalhos do turbo (M + botão e M duas vezes). "
                     "O turbo continua na aba Controle, pelo cabo."),
    source_sha256=CONTROLLER_V70_SHA256,
    result_sha256="ff7b9c610b2841bf62da482fa2664f585706c6125556e386cc3854897251a93d",
    edits=(TURBO_LOCK_EDIT,),
    turbo_lock=True,
)

# Controller V70, the LED by the battery level, in one of two modes (never both). Research: t80c (t80c_resultado.md
# sections 2 and 4; bytes from t80c/degraus.json and t80c/cor_bateria.json). Both modes reuse the percentage the firmware
# already keeps (RAM 0x43D9) and only change the LED policy of zikway_task, after the battery is classified: the
# low battery classification, the protection event under 3301 mV (0%) and the shutdown callback stay as they were.
# The warning is the original one (FC2000, two blinks of 500 ms), now by percentage and more often as the level drops:
# every 10 s at 16-25%, 7 s at 6-15% and 4 s at 0-5%, never while charging. Two functions with no callers hold the new code.
#   0x01E3CAF2: r0 = [r11+0x154]   -> goto 0x01E424C0   guard: charge state 0/3/4 and percentage <= 25, else no warning
#   0x01E3CB08: r1 = 10001         -> goto 0x01E47968   interval: 10001/7001/4001 ms by percentage
#   0x01E424C0 (heap_strdup_nullable, 46 bytes) and 0x01E47968 (soft_float64_is_unordered, 64 bytes): the new code
# Steps keeps the mode color between warnings. The color selector at 0x01E47982 is written in both modes, but only
# the color mode jumps to it:
#   0x01E3CAE2: r0 = 0; r1 = r3    -> goto 0x01E47982   color: green > 50%, yellow 26-50, orange 11-25, red <= 10
LED_WARNING_EDITS = (
    Edit(0x3C9D2, "129917d751cbc1ebc35fe657f91071f10a7896222d235cc336d89dc26afc8356", bytes.fromhex("c0eae52c")),
    Edit(0x3C9E8, "18b5ddbcc371d9b1c2497a53e4bc4062ecc63e99b8de62f7a4e6c8eb7c541ffa", bytes.fromhex("c0ea2e57")),
    Edit(0x423A0, "61070d2187f37109aaa8a1fde73af2a6c38f4bd6ba6b872855c84903e708c3f9", bytes.fromhex(
        "d1ecb40500fc0908" "00f8070200f80504" "784900fc0232ffea" "11d3ffea4cd30000" "0000000000000000" "000000000000")),
    Edit(0x47848, "16626875c2099b1370ea760a6095ebe92571f2e7ee77c935607324b3c4f7c81c", bytes.fromhex(
        "7a4941e0112702fc" "061e41e0591b02fc" "020a41e0a10fffea" "c5a8784960e07f1c"
        "00fc0b64e1e07f18" "00fc0732c1ff0020" "fc0000fc021460e0" "7f184020ffea9fa8")),
)
LED_COLOR_EDIT = Edit(0x3C9C2, "17f143b2f244325054fdaa4614fa00a9b1f5891c41647284b74cc1029563c9cc",
                      bytes.fromhex("c0ea4e57"))
LED_EDITS = {"steps": LED_WARNING_EDITS, "color": (LED_COLOR_EDIT,) + LED_WARNING_EDITS}

LED_STEPS = LedMode(
    id="steps",
    title=mark("Alertas em degraus"),
    description=mark("O LED fica na cor do modo. Com 25% de bateria ou menos, ele pisca duas vezes a cada 10 s; "
                     "com 15% ou menos, a cada 7 s; com 5% ou menos, a cada 4 s."),
)
LED_COLOR = LedMode(
    id="color",
    title=mark("Cor pela bateria"),
    description=mark("A cor do LED mostra a bateria no lugar da cor do modo: verde acima de 50%, amarelo até 50%, "
                     "laranja até 25% e vermelho até 10%. Os avisos são os mesmos dos alertas em degraus."),
)


def _controller(id, title, description, result_sha256, turbo_lock, led):
    edits = ((TURBO_LOCK_EDIT,) if turbo_lock else ()) + (LED_EDITS[led] if led else ())
    return Image(id, CONTROLLER, title, description, CONTROLLER_V70_SHA256, result_sha256,
                 tuple(sorted(edits, key=lambda e: e.offset)), turbo_lock, led)


LED_STEPS_IMAGE = _controller(
    "controller-led-steps", mark("Patch do LED: alertas em degraus"),
    mark("Firmware V70 com o aviso de bateria fraca em degraus: mais frequente conforme a bateria cai."),
    "0a7ac035e2a6107876683aa78d3efe25b8eae811f2e85d252dff54d55f888b8b", False, "steps")
LED_COLOR_IMAGE = _controller(
    "controller-led-color", mark("Patch do LED: cor pela bateria"),
    mark("Firmware V70 com a cor do LED pelo nível da bateria e o aviso de bateria fraca em degraus."),
    "3880b4fd7ea74a5d75a52ebd6317f3ad714250e182aef4c24990635b29a140d0", False, "color")
TURBO_LOCK_LED_STEPS = _controller(
    "controller-turbo-lock-led-steps", mark("Patch do turbo e do LED: alertas em degraus"),
    mark("Firmware V70 sem os atalhos do turbo e com o aviso de bateria fraca em degraus."),
    "ddf3b30f976d982d0bcf6da5cc1fd22d29232c0e904cd3744661c1f369aec29f", True, "steps")
TURBO_LOCK_LED_COLOR = _controller(
    "controller-turbo-lock-led-color", mark("Patch do turbo e do LED: cor pela bateria"),
    mark("Firmware V70 sem os atalhos do turbo, com a cor do LED pelo nível da bateria e o aviso em degraus."),
    "15f57674ed4f4ca95cc4d9e264269a2b4fe98492a7d6e1efd084a4fdc4ae7e50", True, "color")

ORIGINAL_V70 = Image(
    id="controller-original-v70",
    target=CONTROLLER,
    title=mark("Firmware oficial V70"),
    description=mark("Sem modificações."),
    source_sha256=CONTROLLER_V70_SHA256,
    result_sha256=CONTROLLER_V70_SHA256,
)

# The LED images may leave this tuple (to wait for the next version) without changing anything else: led_modes() then
# comes out empty and controller_image() only knows the original LED.
IMAGES = {i.id: i for i in (BATTERY_V2, ORIGINAL_V16, TURBO_LOCK, ORIGINAL_V70,
                            LED_STEPS_IMAGE, LED_COLOR_IMAGE, TURBO_LOCK_LED_STEPS, TURBO_LOCK_LED_COLOR)}
LED_MODES = (LED_STEPS, LED_COLOR)
SOURCE_SHA256 = {DONGLE: DONGLE_V16_SHA256, CONTROLLER: CONTROLLER_V70_SHA256}
FLASHABLE = {t: frozenset(i.result_sha256 for i in IMAGES.values() if i.target == t) for t in (DONGLE, CONTROLLER)}


def images(target):
    return tuple(i for i in IMAGES.values() if i.target == target)


def led_modes():
    """The LED modes the installer can offer, in order. Empty if no LED image is in the catalog."""
    return tuple(m for m in LED_MODES if any(i.led == m.id for i in images(CONTROLLER)))


def controller_image(turbo_lock, led=None):
    """The controller image with these options: `turbo_lock` (the T patch) and `led` (a LedMode id, or None for the
    original LED). Raises ValueError for a combination the catalog does not have."""
    found = [i for i in images(CONTROLLER) if (i.turbo_lock, i.led) == (bool(turbo_lock), led)]
    if len(found) != 1:
        raise ValueError(f"No controller image with turbo_lock={turbo_lock!r}, led={led!r}")
    return found[0]
