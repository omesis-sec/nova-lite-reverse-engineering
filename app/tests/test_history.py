import json
import os
from datetime import datetime

import pytest

from novalite.firmware import catalog, history
from novalite.i18n import tr

T = 1797286914.6727693      # 2026-12-14, the time of a real record


def record(folder, name, *events, raw=None):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.jsonl"
    if raw is not None:
        path.write_bytes(raw)
    else:
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def writing(image, t=T, end="done", target=None, image_id=None, sha256=None):
    """The events of one writing, as the elevated worker writes them (firmware/flash.run, ui_instalador/worker.py)."""
    first = {"t": t, "state": "checking", "target": target or image.target, "image": image_id or image.id,
             "sha256": sha256 or image.result_sha256}
    progress = [{"t": t + 1 + i / 100, "progress": i} for i in range(0, 101, 5)]
    return [first, {"t": t + 0.9, "state": "writing"}, *progress, {"t": t + 10.3, "state": end}]


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "gravacoes"


def test_reads_a_record_of_the_real_format(folder):
    record(folder, "20261214-192153-f4e9c292", *writing(catalog.TURBO_LOCK_LED_COLOR))
    w = history.last_written(catalog.CONTROLLER, folder)
    assert w.target == catalog.CONTROLLER and w.image_id == "controller-turbo-lock-led-color-v2"
    assert w.sha256 == catalog.TURBO_LOCK_LED_COLOR.result_sha256 and w.image is catalog.TURBO_LOCK_LED_COLOR
    assert w.turbo_lock is True and w.led == "color" and w.current and w.title == catalog.TURBO_LOCK_LED_COLOR.title
    assert w.when == datetime.fromtimestamp(T + 10.3)          # when it ended
    assert history.last_written(catalog.DONGLE, folder) is None


@pytest.mark.parametrize("end", ["failed", "refused"])
def test_a_writing_that_did_not_end_well_does_not_count(folder, end):
    record(folder, "a", *writing(catalog.TURBO_LOCK, end=end))
    assert history.last_written(catalog.CONTROLLER, folder) is None


def test_the_last_writing_that_ended_well_counts_not_the_last_file(folder):
    record(folder, "c", *writing(catalog.TURBO_LOCK, T))
    record(folder, "b", *writing(catalog.ORIGINAL_V70, T + 100))
    record(folder, "a", *writing(catalog.LED_STEPS_IMAGE, T + 200, end="failed"))
    record(folder, "d", *writing(catalog.BATTERY_V2, T + 300))
    assert history.last_written(catalog.CONTROLLER, folder).image is catalog.ORIGINAL_V70
    assert history.last_written(catalog.DONGLE, folder).image is catalog.BATTERY_V2


@pytest.mark.parametrize("raw", [
    b"",
    b"\xff\xfe\x00garbage",
    b'{"t": 1797286914.6, "state": "checking", "target": "BR23", "ima',                  # cut in the first line
    b"[1, 2]\n",
    b'{"t": 1797286914.6, "state": "writing"}\n{"t": 1797286915.6, "state": "done"}\n',  # no first line
])
def test_unreadable_records_are_skipped(folder, raw):
    record(folder, "bad", raw=raw)
    record(folder, "good", *writing(catalog.TURBO_LOCK))
    assert history.last_written(catalog.CONTROLLER, folder).image is catalog.TURBO_LOCK


def test_a_record_cut_short_while_writing_does_not_count(folder):
    lines = "".join(json.dumps(e) + "\n" for e in writing(catalog.TURBO_LOCK)[:-1]) + '{"t": 17972869'
    record(folder, "cut", raw=lines.encode())
    assert history.last_written(catalog.CONTROLLER, folder) is None


def test_a_broken_line_in_the_middle_does_not_hide_the_end(folder):
    events = writing(catalog.TURBO_LOCK)
    lines = [json.dumps(e) for e in events]
    lines.insert(3, '{"t": 1797')
    record(folder, "x", raw=("\n".join(lines) + "\n").encode())
    assert history.last_written(catalog.CONTROLLER, folder).image is catalog.TURBO_LOCK


def test_records_of_before_0_6_0_say_nothing_and_are_skipped(folder):
    record(folder, "old", {"t": T, "state": "checking"}, {"t": T + 1, "state": "writing"}, {"t": T + 2, "state": "done"})
    assert history.last_written(catalog.DONGLE, folder) is None
    assert history.last_written(catalog.CONTROLLER, folder) is None


def test_a_target_that_does_not_match_the_image_is_not_described(folder):
    record(folder, "x", *writing(catalog.TURBO_LOCK, target=catalog.DONGLE))
    w = history.last_written(catalog.DONGLE, folder)
    assert w.image is None and w.title is None and w.turbo_lock is None


# The four images of the LED of 0.6.0, as the catalog of 0.6.0 had them (id, package SHA-256)
LED_0_6_0 = {
    ("controller-led-steps", "0a7ac035e2a6107876683aa78d3efe25b8eae811f2e85d252dff54d55f888b8b"): (False, "steps"),
    ("controller-led-color", "3880b4fd7ea74a5d75a52ebd6317f3ad714250e182aef4c24990635b29a140d0"): (False, "color"),
    ("controller-turbo-lock-led-steps", "ddf3b30f976d982d0bcf6da5cc1fd22d29232c0e904cd3744661c1f369aec29f"): (True, "steps"),
    ("controller-turbo-lock-led-color", "15f57674ed4f4ca95cc4d9e264269a2b4fe98492a7d6e1efd084a4fdc4ae7e50"): (True, "color"),
}


def test_an_image_that_left_the_catalog_keeps_its_name(folder):
    record(folder, "x", *writing(catalog.TURBO_LOCK, image_id="controller-turbo-lock-led-color",
                                 sha256="15f57674ed4f4ca95cc4d9e264269a2b4fe98492a7d6e1efd084a4fdc4ae7e50"))
    w = history.last_written(catalog.CONTROLLER, folder)
    assert w.image is None and not w.current and w.image_id == "controller-turbo-lock-led-color"
    assert w.title == "Patch do turbo e LED da 0.6.0: cor pela bateria" and w.turbo_lock is True and w.led == "color"


@pytest.mark.parametrize("image_id,digest", LED_0_6_0, ids=lambda x: x[:12])
def test_the_led_of_0_6_0_is_still_known_after_the_led_v2(folder, image_id, digest):
    record(folder, "x", *writing(catalog.TURBO_LOCK, image_id=image_id, sha256=digest))
    w = history.last_written(catalog.CONTROLLER, folder)
    assert w.image is None and not w.current and "0.6.0" in w.title
    assert (w.turbo_lock, w.led) == LED_0_6_0[image_id, digest]
    assert history.read(next(folder.glob("*.jsonl"))) == w


def test_the_led_v2_is_told_by_the_catalog(folder):
    for n, image in enumerate((catalog.LED_STEPS_IMAGE, catalog.LED_COLOR_IMAGE, catalog.TURBO_LOCK_LED_STEPS,
                               catalog.TURBO_LOCK_LED_COLOR)):
        record(folder, str(n), *writing(image, T + 100 * n))
        w = history.last_written(catalog.CONTROLLER, folder)
        assert w.image is image and w.current and w.title == image.title and "0.6.0" not in tr(w.title)


def test_an_unknown_image_is_told_by_its_hash_only(folder):
    record(folder, "x", *writing(catalog.TURBO_LOCK, image_id="something", sha256="ab" * 32))
    w = history.last_written(catalog.CONTROLLER, folder)
    assert w.sha256 == "ab" * 32 and w.image is None and w.title is None and w.turbo_lock is None and w.led is None


def test_the_kept_names_agree_with_the_catalog_while_it_has_the_images():
    for digest, past in history.PAST.items():
        assert len(digest) == 64 and int(digest, 16) >= 0 and tr(past.title)
        for image in catalog.IMAGES.values():
            if image.result_sha256 == digest:
                assert (image.target, image.turbo_lock, image.led) == (past.target, past.turbo_lock, past.led)


def test_no_folder_is_no_writing(tmp_path):
    assert history.last_written(catalog.CONTROLLER, tmp_path / "nothing") is None


def test_the_folder_is_the_installer_s():
    from novalite.ui_instalador import app
    assert history.folder() == app.data_dir() / "gravacoes"
    assert str(history.folder()).startswith(os.environ["LOCALAPPDATA"])         # the tests' own folder
