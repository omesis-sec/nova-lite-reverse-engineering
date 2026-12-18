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

# Controller V70, the LED v2 by the battery level, in one of two modes: never both, and never on top of the LED of
# 0.6.0 (its hashes are in history.PAST now). Research: t90a (re/instalador_controle/t90a_resultado.md; color from
# t90a/cor_bateria_v2.json, app.bin SHA-256 in t90a/hashes.json) and, for steps, t90b (t90b_resultado.md; bytes from
# t90b/degraus_v2b.json, which adds the single warning at 50% and leaves color untouched). Each mode is made on the
# original V70. Both reuse the percentage the firmware already keeps (RAM 0x43D9, b[r7+9]) and only change the LED
# policy of zikway_task: the low battery classification, the protection event under 3301 mV (0%) and the shutdown
# callback stay as they were.
#
# The shown level q is one byte that was free in the frame of zikway_task: sp+0xB8. The frame is 0xBC bytes and is
# never freed (the task does not return); the color palette below it writes sp+0xAC..0xB7 and the next object starts
# at sp+0xB9 (t90a section 3). q starts at 100, takes min(q, percentage) while discharging and goes back to 100 when
# charging or full, so the LED never goes back up during a discharge. When q falls past 25 or past 10, the time of the
# last warning (r11+0x1FC) is zeroed, and the original guard for a zero time gives the first warning at once.
#
# The warning is the original one (FC2000, two blinks of 500 ms), never while charging. Steps: once when q falls past
# 50 (if still > 25), then from q <= 25 every > 300 s, or > 90 s at q <= 10. Color: only at q <= 10, every > 90 s.
# The 50% warning keeps no new state: when q falls past 50, the time of the last warning becomes 0xFFFFFFFF, a value
# the 31-bit clock never gives; between 26 and 50 only that value fires, and the warning overwrites it with the time,
# so it never repeats. Falling past 25 or 10 zeroes it as before. The elapsed time is masked to 31 bits, as the
# clock (0x177E) gives it. In color mode, the mode color becomes
#   R = min(255, 4 (100 - q)), G = min(255, 4 max(0, q - 10)), B = 0
# at most 4/255 per point, with no jump at 50, 25 or 10%.
#
#   0x01E3BE7A: r0 = r11 + 0x748   -> goto 0x01E22EB6   task start: the same instruction, then q = 100
#   0x01E3C936: call 0x177E        -> goto 0x01E47968   each pass, after the battery sample: update q, the same call
#   0x01E3CAF2..0x01E3CB10 (30 bytes)                   guard by q, first warning in a range; interval at 0x01E424C0
#   0x01E3CAE2: r0 = 0; r1 = r3    -> goto 0x01E22EC4   color mode only: the gradient, back to led_set_static_color
#   steps: the hook at 0x01E3C936 goes to 0x01E22EC4 first (the crossing of 50), then to the same update of q; the
#   guard dispatches by range at 0x01E28226 and checks the 0xFFFFFFFF mark at 0x01E4749A
# The new code takes three places with no entries (t90a section 4): 0x01E47968 (soft_float64_is_unordered, 64 bytes:
# q), 0x01E424C0 (heap_strdup_nullable, 46 bytes: the interval, and the end of the gradient) and 0x01E22EB6 (54 bytes,
# the format_string_to_bounded_buffer family: the task start, the gradient or the crossing of 50, the clock call).
# Steps also takes two dead fragments with no entry (t90b section 3): 0x01E28226 (18 bytes, after the rti of
# rtos_start_scheduler_interrupts) and 0x01E4749A (16 bytes, before prng_lcg64_next_nonnegative). T (0x38364) touches
# none of these bytes.
LED_SHARED_EDITS = (
    Edit(0x3BD5A, "634d14d1f6ab4108123631c290b7224b5b03640222f312458dbd1b799c998036", bytes.fromhex("ffea1c38")),
    Edit(0x47848, "16626875c2099b1370ea760a6095ebe92571f2e7ee77c935607324b3c4f7c81c", bytes.fromhex(
        "d1ecb804005bd1ec" "b405f83f00fc0402" "5824dee9b8000492" "7849dce9b81001e9"
        "0d00dee9b80081fc" "0914422b81fc0132" "423a02e903004020" "d1ecbd0ffeea9eda")),
)
LED_STEPS_EDITS = LED_SHARED_EDITS + (
    Edit(0x22D96, "e716faf108a6b885b0692232389b5dc4428564a89c9b27b39bbee042d573ba91", bytes.fromhex(
        "00e148b75924dee9" "b810c0eaddc7d1ec" "b804004bdce9b810" "81fc0764784900fc" "046440e0ffffd1ec"
        "bd0fc1ea42258eea" "4bf4c0ea27cd")),
    Edit(0x28106, "c90b360ce1cc4418c73f1001998491f3bf0f69d94bbf078e725c5e2f3104327d", bytes.fromhex(
        "02fc05320442c0ea" "48d1c0ea6ea4c0ea" "31f9")),
    Edit(0x3C816, "e186d951dee6ea7dfea188c0f9a656e809f40af199edbf26c3d7cf980082ce0b", bytes.fromhex("ffeac532")),
    Edit(0x3C9D2, "07b356a96f8fef6061b520588bf0f6098821fdf1a25a78f1656b050012252ca9", bytes.fromhex(
        "d1ecb4050043f83d" "00fc3c02dce9b820" "02fc3864d1ecbc4f" "ffea8c5b0000")),
    Edit(0x423A0, "61070d2187f37109aaa8a1fde73af2a6c38f4bd6ba6b872855c84903e708c3f9", bytes.fromhex(
        "8dea5df9001fb83f" "dce9b820c1ff915f" "010002fc01140483" "c1ffe193040081e9" "0200ffea15d3ffea"
        "46d300000000")),
    Edit(0x4737A, "1cd6ca83b34f8bc9d913ebcac3e106ad72fd5b4821916501b05db1d191c243cd", bytes.fromhex(
        "74f802feffea6aab" "ffea35ab00000000")),
)
LED_COLOR_EDITS = LED_SHARED_EDITS + (
    Edit(0x3C816, "e186d951dee6ea7dfea188c0f9a656e809f40af199edbf26c3d7cf980082ce0b", bytes.fromhex("c0ea1758")),
    Edit(0x22D96, "e716faf108a6b885b0692232389b5dc4428564a89c9b27b39bbee042d573ba91", bytes.fromhex(
        "00e148b75924dee9" "b810c0eaddc7dce9" "b800412080fc0614" "412a091e11a291fc"
        "01fe793f11a85a24" "201ec0eafbfa8eea" "4bf4c0ea27cd")),
    Edit(0x3C9C2, "17f143b2f244325054fdaa4614fa00a9b1f5891c41647284b74cc1029563c9cc", bytes.fromhex("ffeaef31")),
    Edit(0x3C9D2, "07b356a96f8fef6061b520588bf0f6098821fdf1a25a78f1656b050012252ca9", bytes.fromhex(
        "d1ecb4050043f83d" "00fc3c02dce9b820" "02fc3814d1ecbc4f" "0442c0ead82c")),
    Edit(0x423A0, "61070d2187f37109aaa8a1fde73af2a6c38f4bd6ba6b872855c84903e708c3f9", bytes.fromhex(
        "8dea5df9001fb83f" "c1ff915f010081e9" "0200ffea1dd3ffea" "4ed300a290fc01fe"
        "783f00b001194020" "ffeafdd20000")),
)
LED_EDITS = {"steps": LED_STEPS_EDITS, "color": LED_COLOR_EDITS}

LED_STEPS = LedMode(
    id="steps",
    title=mark("Alertas em degraus"),
    description=mark("O LED fica na cor do modo. Quando a bateria chega a 50%, ele pisca duas vezes, uma única vez. "
                     "A partir de 25%, pisca a cada 5 min, e a partir de 10%, a cada 90 s."),
)
LED_COLOR = LedMode(
    id="color",
    title=mark("Cor pela bateria"),
    description=mark("A cor do LED mostra a bateria no lugar da cor do modo e muda aos poucos: verde com a bateria "
                     "cheia, amarelo perto da metade e vermelho no fim. Ela só volta ao verde depois de carregar. "
                     "Com 10% ou menos, o LED pisca duas vezes a cada 90 s."),
)


def _controller(id, title, description, result_sha256, turbo_lock, led):
    edits = ((TURBO_LOCK_EDIT,) if turbo_lock else ()) + (LED_EDITS[led] if led else ())
    return Image(id, CONTROLLER, title, description, CONTROLLER_V70_SHA256, result_sha256,
                 tuple(sorted(edits, key=lambda e: e.offset)), turbo_lock, led)


# The ids end in -v2, so a record of a writing never names the LED of 0.6.0 and this one the same way.
LED_STEPS_IMAGE = _controller(
    "controller-led-steps-v2", mark("Patch do LED: alertas em degraus"),
    mark("Firmware V70 com o aviso de bateria fraca: uma vez em 50%, a cada 5 min a partir de 25% "
         "e a cada 90 s a partir de 10%."),
    "2dc473cf897d69b820bc4aa4a7517e7e9ff14926d82435f67ae44e0cda485ba2", False, "steps")
LED_COLOR_IMAGE = _controller(
    "controller-led-color-v2", mark("Patch do LED: cor pela bateria"),
    mark("Firmware V70 com a cor do LED pelo nível da bateria, mudando aos poucos, e o aviso só com 10% ou menos."),
    "7c399864314d9aaa3ee29566213c6a8ab5f065546d3617bb240649e07eb04379", False, "color")
TURBO_LOCK_LED_STEPS = _controller(
    "controller-turbo-lock-led-steps-v2", mark("Patch do turbo e do LED: alertas em degraus"),
    mark("Firmware V70 sem os atalhos do turbo e com o aviso de bateria fraca: uma vez em 50%, "
         "a cada 5 min a partir de 25% e a cada 90 s a partir de 10%."),
    "8b388471b63e068c3f4d15fa8aa3dba242bdd1641564110b2d1cd6ba94bf69c3", True, "steps")
TURBO_LOCK_LED_COLOR = _controller(
    "controller-turbo-lock-led-color-v2", mark("Patch do turbo e do LED: cor pela bateria"),
    mark("Firmware V70 sem os atalhos do turbo, com a cor do LED pelo nível da bateria "
         "e o aviso só com 10% ou menos."),
    "c18bc99a7694b25fde91d83f48629a7a03e0e6b2687d145b225d8486d13b9e4d", True, "color")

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
