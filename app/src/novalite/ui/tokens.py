"""Every color, size and duration used by the interface. Nothing else in the project defines one."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    canvas: str         # window, title bar and navigation
    layer: str          # content, one step above the canvas
    raised: str         # menus, tooltips, the controller drawing
    raised_hover: str
    control: str        # buttons
    control_hover: str
    control_press: str
    inset: str          # fields and tracks: what receives a value
    hover: str          # rows and navigation
    selected: str
    line: str           # hairlines
    line_strong: str    # edges of controls, unfilled ticks
    edge: str           # edges that identify a control by themselves (3:1)
    ink: str            # text, in three levels, plus disabled
    ink_2: str
    ink_3: str
    ink_off: str
    primary: str        # the one filled button of a screen
    primary_hover: str
    primary_press: str
    on_primary: str
    charge: str         # energy: battery level, selection, what is pressed
    charge_quiet: str
    on_charge: str
    caution: str
    caution_quiet: str
    danger: str
    danger_quiet: str


LIGHT = Palette(
    canvas="#eff1f1", layer="#fafbfb", raised="#ffffff", raised_hover="#edf0f0",
    control="#ffffff", control_hover="#f3f5f5", control_press="#eaeded",
    inset="#eceeee", hover="#e5e8e8", selected="#dee2e2",
    line="#e3e6e6", line_strong="#cfd4d4", edge="#7f8687",
    ink="#16191a", ink_2="#555c5e", ink_3="#636b6d", ink_off="#a0a7a8",
    primary="#1c2021", primary_hover="#32383a", primary_press="#454c4e", on_primary="#ffffff",
    charge="#0f7a53", charge_quiet="#dff1e8", on_charge="#ffffff",
    caution="#8a5a00", caution_quiet="#fbf0d9",
    danger="#bf3630", danger_quiet="#fae6e4",
)

DARK = Palette(
    canvas="#121415", layer="#191b1c", raised="#222526", raised_hover="#303537",
    control="#262a2b", control_hover="#2e3234", control_press="#212425",
    inset="#101213", hover="#1e2122", selected="#272b2c",
    line="#282c2d", line_strong="#3b4042", edge="#747c7e",
    ink="#eceeee", ink_2="#a5acad", ink_3="#8c9395", ink_off="#5b6264",
    primary="#e6e9e9", primary_hover="#ffffff", primary_press="#c6caca", on_primary="#131516",
    charge="#43c98c", charge_quiet="#1a2f26", on_charge="#06140d",
    caution="#e8b350", caution_quiet="#302818",
    danger="#f2776f", danger_quiet="#351f1e",
)


class Space:
    """4 px grid."""
    XS, S, M, L, XL, XXL = 4, 8, 12, 16, 24, 32


class Radius:
    SMALL, CONTROL, PANEL = 4, 6, 10


class Size:
    CONTROL = 32            # height of buttons and fields
    ICON = 16
    NAV_ROW = 36
    NAV_WIDE, NAV_NARROW = 208, 56
    NAV_BREAK = 740         # narrower windows show only the navigation icons
    MEASURE = 720           # widest column of settings and text


class Motion:
    """Milliseconds. All of them become 0 when animations are off in Windows."""
    FAST, NORMAL, LEVEL = 110, 180, 420


# Qt lists the semibold of Segoe UI Variable as families of their own; asking the regular ones for it gives bold.
CHINESE = "Microsoft YaHei UI"
SMALL, TEXT = ("Segoe UI Variable Small", "Segoe UI", CHINESE), ("Segoe UI Variable Text", "Segoe UI", CHINESE)
TEXT_SEMIBOLD = ("Segoe UI Variable Text Semibold", "Segoe UI Semibold", "Segoe UI", CHINESE)
DISPLAY_SEMIBOLD = ("Segoe UI Variable Display Semibold", "Segoe UI Semibold", "Segoe UI", CHINESE)
MONO = ("Cascadia Mono", "Consolas")
# name: (families, pixels, weight)
TYPE = {
    "caption": (SMALL, 12, 400),
    "body": (TEXT, 14, 400),
    "strong": (TEXT_SEMIBOLD, 14, 600),
    "value": (TEXT, 18, 400),
    "subtitle": (DISPLAY_SEMIBOLD, 18, 600),
    "title": (DISPLAY_SEMIBOLD, 24, 600),
    "level": (DISPLAY_SEMIBOLD, 64, 600),
    "mono": (MONO, 12, 400),
}
