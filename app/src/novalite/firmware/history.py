"""What this program last wrote on each device, from the records of its writings (gravacoes/*.jsonl).

Each writing leaves one record, written by the elevated worker (ui_instalador/worker.py, firmware/flash.run): the first
line says the target, the catalog id and the SHA-256 of the image; the last one says how it ended (done, failed or refused).

Only the records of this program on this computer count: a device written elsewhere, or by the official updater, is not
seen. For the controller, no query tells what it runs (t80b, 3.3), so this is all the program can say about its patches,
and it says it as "written by this program", never as checked.
"""
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..i18n import mark
from . import catalog

STATES = ("done", "failed", "refused")


@dataclass(frozen=True)
class Past:
    """An image that left the catalog, kept here so its records still say what it was."""
    title: str              # mark()ed
    target: str
    turbo_lock: bool = False
    led: str | None = None


# The LED of 0.6.0, replaced by the LED v2 in 0.7.0 (t80c; catalog.LED_EDITS of 0.6.0). The catalog wins while an image
# is still in it, so these are only used once it leaves.
PAST = {
    "0a7ac035e2a6107876683aa78d3efe25b8eae811f2e85d252dff54d55f888b8b":
        Past(mark("LED da 0.6.0: alertas em degraus"), catalog.CONTROLLER, False, "steps"),
    "3880b4fd7ea74a5d75a52ebd6317f3ad714250e182aef4c24990635b29a140d0":
        Past(mark("LED da 0.6.0: cor pela bateria"), catalog.CONTROLLER, False, "color"),
    "ddf3b30f976d982d0bcf6da5cc1fd22d29232c0e904cd3744661c1f369aec29f":
        Past(mark("Patch do turbo e LED da 0.6.0: alertas em degraus"), catalog.CONTROLLER, True, "steps"),
    "15f57674ed4f4ca95cc4d9e264269a2b4fe98492a7d6e1efd084a4fdc4ae7e50":
        Past(mark("Patch do turbo e LED da 0.6.0: cor pela bateria"), catalog.CONTROLLER, True, "color"),
}


@dataclass(frozen=True)
class Written:
    """A writing that ended well."""
    when: datetime          # local time of its end
    target: str             # catalog.DONGLE or catalog.CONTROLLER
    image_id: str | None    # as recorded
    sha256: str
    image: catalog.Image | None = None      # the catalog image with this SHA-256, if it is still there
    title: str | None = None                # mark()ed: the catalog title, or the one kept in PAST; None if unknown
    turbo_lock: bool | None = None          # None if unknown
    led: str | None = None                  # a LedMode id, None for the original LED (or unknown)
    current: bool = False                   # the image is in the catalog now


def folder():
    """Where the installer keeps the records (ui_instalador.app.data_dir() / "gravacoes")."""
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NovaLiteInstalador" / "gravacoes"


def read(path):
    """The writing a record tells about, or None if it did not end well or cannot be read. Never raises."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:          # cut short, or not a record at all
            continue
        if isinstance(event, dict):
            events.append(event)
    if not events:
        return None
    first, ends = events[0], [e for e in events if e.get("state") in STATES]
    target, digest = first.get("target"), first.get("sha256")
    if first.get("state") != "checking" or target not in (catalog.DONGLE, catalog.CONTROLLER) or not isinstance(digest, str):
        return None     # before 0.6.0 the record did not say the target nor the image
    if not ends or ends[-1].get("state") != "done":
        return None
    try:
        when = datetime.fromtimestamp(float(ends[-1].get("t", first.get("t"))))
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return describe(when, target, first.get("image"), digest)


def describe(when, target, image_id, digest):
    image = next((i for i in catalog.IMAGES.values() if i.result_sha256 == digest and i.target == target), None)
    if image:
        return Written(when, target, image_id, digest, image, image.title, image.turbo_lock, image.led, True)
    if (past := PAST.get(digest)) and past.target == target:
        return Written(when, target, image_id, digest, None, past.title, past.turbo_lock, past.led)
    return Written(when, target, image_id, digest)


def last_written(target, where=None):
    """The last writing on `target` (catalog.DONGLE or catalog.CONTROLLER) that ended well, or None.

    Records that are cut short, unreadable, of the other device, or that did not end well are skipped."""
    try:
        paths = list(Path(where or folder()).glob("*.jsonl"))
    except OSError:
        return None
    found = [w for w in map(read, paths) if w and w.target == target]
    return max(found, key=lambda w: w.when, default=None)
