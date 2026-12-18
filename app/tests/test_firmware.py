import random

import pytest

from novalite.firmware import builder, catalog
from novalite.firmware.ufw import FlashImage, UfwError, UfwPackage, crc16, enc


def test_enc_is_its_own_inverse():
    data = random.Random(1).randbytes(100)
    assert enc(enc(data, 0xABCD), 0xABCD) == data


def test_crc16_is_xmodem():
    assert crc16(b"123456789") == 0x31C3


SOURCES = {catalog.DONGLE: "original", catalog.CONTROLLER: "controller_original"}


@pytest.mark.parametrize("image", catalog.IMAGES.values(), ids=lambda i: i.id)
def test_build_gives_the_pinned_file(request, image):
    result = builder.build(request.getfixturevalue(SOURCES[image.target]), image)
    assert builder.sha256(result.data) == result.sha256 == image.result_sha256


def test_restoring_changes_nothing(original):
    assert builder.build(original, catalog.ORIGINAL_V16).data == original


def test_every_flash_variant_gets_the_patch(original):
    package = UfwPackage(builder.build(original, catalog.BATTERY_V2).data)
    assert len(package.flashes()) == 4
    for entry in package.flashes():
        app = FlashImage(package.body(entry)).app_bytes()
        for edit in catalog.BATTERY_V2.edits:
            assert app[edit.offset:edit.offset + len(edit.new)] == edit.new


@pytest.mark.parametrize("damage", [lambda d: d[:-1], lambda d: d + b"\0", lambda d: b"", lambda d: d[: len(d) // 2],
                                    lambda d: d[:5000] + bytes([d[5000] ^ 1]) + d[5001:]])
def test_altered_source_is_refused(original, damage):
    with pytest.raises(UfwError):
        builder.build(damage(original), catalog.BATTERY_V2)


def test_patched_file_is_not_a_valid_source(original):
    with pytest.raises(UfwError):
        builder.build(builder.build(original, catalog.BATTERY_V2).data, catalog.BATTERY_V2)


def test_verify_catches_an_unplanned_app_change(original):
    package = UfwPackage(original)
    bodies = {}
    for entry in package.flashes():
        flash = FlashImage(package.body(entry))
        app = bytearray(flash.app_bytes())
        app[0x100] ^= 1                     # valid CRCs everywhere, but not in the plan
        bodies[entry] = flash.with_app(bytes(app))
    with pytest.raises(UfwError, match="não previstos"):
        builder.verify(original, package.with_bodies(bodies), catalog.BATTERY_V2)


def test_verify_catches_a_boot_change(original):
    package = UfwPackage(original)
    entry = package.flashes()[0]
    body = bytearray(package.body(entry))
    body[FlashImage(body).base - 1] ^= 1
    with pytest.raises(UfwError, match="boot"):
        builder.verify(original, package.with_bodies({entry: bytes(body)}), catalog.BATTERY_V2)


def test_parser_survives_garbage(original):
    rng = random.Random(7)
    for _ in range(60):
        data = bytearray(original[:rng.randrange(1, 200_000)])
        for _ in range(rng.randrange(20)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        with pytest.raises(UfwError):
            UfwPackage(bytes(data))


# Controller (V70)

def test_every_image_has_one_device():
    assert {i.target for i in catalog.IMAGES.values()} == {catalog.DONGLE, catalog.CONTROLLER}
    assert (catalog.DONGLE, catalog.CONTROLLER) == ("BD19", "BR23")
    assert not catalog.FLASHABLE[catalog.DONGLE] & catalog.FLASHABLE[catalog.CONTROLLER]
    assert catalog.images(catalog.CONTROLLER) == (catalog.TURBO_LOCK, catalog.ORIGINAL_V70, catalog.LED_STEPS_IMAGE,
                                                  catalog.LED_COLOR_IMAGE, catalog.TURBO_LOCK_LED_STEPS,
                                                  catalog.TURBO_LOCK_LED_COLOR)
    for image in catalog.IMAGES.values():
        assert image.source_sha256 == catalog.SOURCE_SHA256[image.target]
        assert image.result_sha256 in catalog.FLASHABLE[image.target]


def test_controller_original_changes_nothing(controller_original):
    assert builder.build(controller_original, catalog.ORIGINAL_V70).data == controller_original


def test_turbo_lock_changes_only_its_4_bytes_and_the_crcs(controller_original):
    result = builder.build(controller_original, catalog.TURBO_LOCK)
    before, after = UfwPackage(controller_original), UfwPackage(result.data)
    assert result.flash_images == 2 and result.changed_app_bytes == 8
    assert [(e.name, e.offset, e.size) for e in before.entries] == [(e.name, e.offset, e.size) for e in after.entries]
    for x, y in zip(before.entries, after.entries):
        if not x.is_flash:                  # isd_config.ini (with EOFFSET), ota.bin and the rest stay as they were
            assert before.body(x) == after.body(y), x.name
            continue
        a, b = FlashImage(before.body(x)), FlashImage(after.body(y))
        assert (a.base, a.key) == (b.base, b.key) and a.base == 0x3000   # same key; its value is never published
        assert a.raw[:a.base] == b.raw[:b.base]           # boot, flash header and the variant selector word at +0x62
        old, new = a.app_bytes(), b.app_bytes()
        assert old[0x38364:0x38368] == bytes.fromhex("d1ecb423") and new[0x38364:0x38368] == bytes.fromhex("c0eaba00")
        assert [i for i in range(len(old)) if old[i] != new[i]] == [0x38364, 0x38365, 0x38366, 0x38367]
        changed = [i for i in range(len(a.area)) if a.area[i] != b.area[i]]
        app = b.app.data_offset
        assert set(changed) <= {0, 1, 2, 3, b.app.header_offset, b.app.header_offset + 1, b.app.header_offset + 2,
                                b.app.header_offset + 3, app + 0x38364, app + 0x38365, app + 0x38366, app + 0x38367}


def test_wrong_device_is_refused(original, controller_original):
    with pytest.raises(UfwError, match="é do dongle, não do controle"):
        builder.build(original, catalog.TURBO_LOCK)
    with pytest.raises(UfwError, match="é do dongle, não do controle"):
        builder.build(builder.build(original, catalog.BATTERY_V2).data, catalog.ORIGINAL_V70)
    with pytest.raises(UfwError, match="é do controle, não do dongle"):
        builder.build(controller_original, catalog.BATTERY_V2)
    with pytest.raises(UfwError, match="é do controle, não do dongle"):
        builder.build(builder.build(controller_original, catalog.TURBO_LOCK).data, catalog.ORIGINAL_V16)


def test_controller_files_are_explained(controller_original):
    patched = builder.build(controller_original, catalog.TURBO_LOCK).data
    assert "já foi modificado" in builder.explain(patched, catalog.CONTROLLER)
    assert "não é o firmware do controle" in builder.explain(b"lixo", catalog.CONTROLLER)
    package = UfwPackage(controller_original)
    bodies = {}
    for entry in package.flashes():
        flash = FlashImage(package.body(entry))
        app = bytearray(flash.app_bytes())
        app[0x100] ^= 1
        bodies[entry] = flash.with_app(bytes(app))
    assert "V70 oficial" in builder.explain(package.with_bodies(bodies), catalog.CONTROLLER)


def test_patched_controller_file_is_not_a_valid_source(controller_original):
    patched = builder.build(controller_original, catalog.TURBO_LOCK).data
    with pytest.raises(UfwError, match="já foi modificado"):
        builder.build(patched, catalog.TURBO_LOCK)


# Controller LED v2 (t90a): two modes, each with and without the T patch

CONTROLLER_IMAGES = catalog.images(catalog.CONTROLLER)
PATCHED_CONTROLLER = [i for i in CONTROLLER_IMAGES if i.edits]
COMBINATIONS = {
    (False, None): catalog.ORIGINAL_V70,
    (True, None): catalog.TURBO_LOCK,
    (False, "steps"): catalog.LED_STEPS_IMAGE,
    (False, "color"): catalog.LED_COLOR_IMAGE,
    (True, "steps"): catalog.TURBO_LOCK_LED_STEPS,
    (True, "color"): catalog.TURBO_LOCK_LED_COLOR,
}
# app.bin after the edits, as the research computed it on its own (t90b/hashes.json for steps, t90a/hashes.json for
# color), and how many of its bytes really change (some new bytes equal the old ones; differing_bytes in
# t90b/degraus_v2b.json and t90a/cor_bateria_v2.json, + 4 for T)
APP_SHA256 = {
    catalog.TURBO_LOCK.id: (None, 4),
    catalog.LED_STEPS_IMAGE.id: ("6b281da384786decab20c3439997e8fa7b2924c0fa5e36e6bb723f7f90fe588d", 223),
    catalog.LED_COLOR_IMAGE.id: ("c2150652e64a6b453add88ca9cf106d547bdc62268a9f91301bc2f8ededa02ea", 197),
    catalog.TURBO_LOCK_LED_STEPS.id: ("3280cc8b9bc5be65fa95461db9d1c447139e96cf56cdcd8936670b17f76fa42c", 227),
    catalog.TURBO_LOCK_LED_COLOR.id: ("e2dbb046282d8d8b9cdf4b3275849f8d3d008e020fc23b153cb2292aee690bdc", 201),
}
# What protects the battery, in app.bin offsets (virtual address - 0x01E00120): the reading every 400 ms, the
# classification (weak under 3526 mV, protection and 0% under 3301 mV), the 4 equal readings before the callbacks, and the
# functions the callback path goes through. zikway_task L96612-96665, battery_handle_state_event L100895-100924,
# gamepad_enter_charge_or_shutdown_state L95050-95066 (re/ghidra/ctrl/out_ctrl/decomp_all.c), checked against the bytes.
APP_BASE = 0x01E00120
BATTERY_PROTECTION = {
    "zikway_task: 400 ms, ADC, charge event 4": (0x01E3C328, 0x50),
    "zikway_task: charge event 3": (0x01E3C49C, 0x14),
    "zikway_task: >= 3526 mV, normal": (0x01E3C4EA, 0x10),
    "zikway_task: < 3301 mV, protection": (0x01E3C584, 0x0E),
    "zikway_task: 0%, 4 equal readings, callbacks": (0x01E3C77A, 0x4A),
    "adc_scale_with_bandgap_trim": (0x01E393B2, 82),
    "battery_get_charge_event": (0x01E39404, 84),
    "battery_mv_to_percent_linear": (0x01E39458, 24),
    "battery_handle_state_event": (0x01E3F768, 116),
    "gamepad_enter_charge_or_shutdown_state": (0x01E3AF3C, 50),
}


def edited(image):
    return [range(e.offset, e.offset + len(e.new)) for e in image.edits]


def test_each_controller_image_has_its_options():
    assert {(i.turbo_lock, i.led): i for i in CONTROLLER_IMAGES} == COMBINATIONS
    assert len(CONTROLLER_IMAGES) == len(COMBINATIONS)
    for image in catalog.images(catalog.DONGLE):
        assert (image.turbo_lock, image.led) == (False, None)


@pytest.mark.parametrize("image", CONTROLLER_IMAGES, ids=lambda i: i.id)
def test_controller_edits_follow_the_options(image):
    expected = ((catalog.TURBO_LOCK_EDIT,) if image.turbo_lock else ()) + catalog.LED_EDITS.get(image.led, ())
    assert sorted(image.edits, key=lambda e: e.offset) == sorted(expected, key=lambda e: e.offset)
    assert len(set(image.edits)) == len(image.edits)
    for mode, edits in catalog.LED_EDITS.items():                               # never both LED modes
        assert set(edits) <= set(image.edits) if mode == image.led else not set(edits) <= set(image.edits)
    spans = sorted(edited(image), key=lambda r: r.start)
    assert all(a.stop <= b.start for a, b in zip(spans, spans[1:]))              # T and LED do not overlap


@pytest.mark.parametrize("image", CONTROLLER_IMAGES, ids=lambda i: i.id)
def test_no_edit_touches_the_battery_protection(image):
    for name, (address, size) in BATTERY_PROTECTION.items():
        start = address - APP_BASE
        for span in edited(image):
            assert span.stop <= start or start + size <= span.start, name


def test_the_led_edits_are_the_research_deltas(controller_original):
    """Each mode is made on the original V70: the old bytes of every edit are the original ones. Steps (t90b) also takes
    two dead fragments, 0x28106 and 0x4737A, for the single warning at 50%; color (t90a) also 0x3C9C2. None is the T
    patch."""
    package = UfwPackage(controller_original)
    app = FlashImage(package.body(package.flashes()[0])).app_bytes()
    for edits in catalog.LED_EDITS.values():
        for e in edits:
            assert builder.sha256(app[e.offset:e.offset + len(e.new)]) == e.old_sha256, hex(e.offset)
            assert e.offset + len(e.new) <= catalog.TURBO_LOCK_EDIT.offset or e.offset >= catalog.TURBO_LOCK_EDIT.offset + 4
    places = {mode: {(e.offset, len(e.new)) for e in edits} for mode, edits in catalog.LED_EDITS.items()}
    common = {(0x3BD5A, 4), (0x3C816, 4), (0x3C9D2, 30), (0x47848, 64), (0x22D96, 54), (0x423A0, 46)}
    assert places["steps"] == common | {(0x28106, 18), (0x4737A, 16)}
    assert places["color"] == common | {(0x3C9C2, 4)}


def test_no_image_of_the_led_of_0_6_0_is_left():
    from novalite.firmware import history
    assert len(history.PAST) == 4
    assert not {i.result_sha256 for i in catalog.IMAGES.values()} & set(history.PAST)
    assert not any(e.offset == 0x3C9E8 for edits in catalog.LED_EDITS.values() for e in edits)    # a 0.6.0 edit


def test_controller_image_gives_each_combination():
    for (turbo_lock, led), image in COMBINATIONS.items():
        assert catalog.controller_image(turbo_lock, led) is image
    assert catalog.controller_image(False) is catalog.ORIGINAL_V70
    for led in ("both", "steps+color", "", "original", 1):
        with pytest.raises(ValueError):
            catalog.controller_image(False, led)


def test_led_modes():
    assert catalog.led_modes() == (catalog.LED_STEPS, catalog.LED_COLOR)
    assert [m.id for m in catalog.led_modes()] == list(catalog.LED_EDITS)
    for mode in catalog.led_modes():
        assert mode.title and mode.description
        assert catalog.controller_image(False, mode.id).led == catalog.controller_image(True, mode.id).led == mode.id


def test_without_the_led_images_the_rest_still_works(monkeypatch):
    monkeypatch.setattr(catalog, "IMAGES", {k: i for k, i in catalog.IMAGES.items() if i.led is None})
    assert catalog.led_modes() == ()
    assert catalog.images(catalog.CONTROLLER) == (catalog.TURBO_LOCK, catalog.ORIGINAL_V70)
    assert catalog.controller_image(False, None) is catalog.ORIGINAL_V70
    assert catalog.controller_image(True, None) is catalog.TURBO_LOCK
    for mode in catalog.LED_MODES:
        with pytest.raises(ValueError):
            catalog.controller_image(True, mode.id)


@pytest.mark.parametrize("image", PATCHED_CONTROLLER, ids=lambda i: i.id)
def test_controller_image_changes_only_its_edits_and_the_crcs(controller_original, image):
    result = builder.build(controller_original, image)
    before, after = UfwPackage(controller_original), UfwPackage(result.data)
    app_sha256, changed_bytes = APP_SHA256[image.id]
    assert result.flash_images == 2 and result.changed_app_bytes == 2 * changed_bytes
    allowed = {i for span in edited(image) for i in span}
    for x, y in zip(before.entries, after.entries):
        if not x.is_flash:
            assert before.body(x) == after.body(y), x.name
            continue
        a, b = FlashImage(before.body(x)), FlashImage(after.body(y))
        assert a.raw[:a.base] == b.raw[:b.base]
        old, new = a.app_bytes(), b.app_bytes()
        assert len(old) == len(new)
        if app_sha256:
            assert builder.sha256(new) == app_sha256
        changed = {i for i in range(len(old)) if old[i] != new[i]}
        assert len(changed) == changed_bytes and changed <= allowed
        for e in image.edits:
            assert new[e.offset:e.offset + len(e.new)] == e.new
        for name, (address, size) in BATTERY_PROTECTION.items():
            start = address - APP_BASE
            assert new[start:start + size] == old[start:start + size], name
        app, head = b.app.data_offset, b.app.header_offset
        crcs = {0, 1, 2, 3, head, head + 1, head + 2, head + 3}
        assert {i for i in range(len(a.area)) if a.area[i] != b.area[i]} <= crcs | {app + i for i in allowed}


def test_battery_protection_ranges_are_the_classification(controller_original):
    """The ranges above hold what the research describes: the 3526 and 3301 mV limits, 0x64 (100%) on charge event 4."""
    package = UfwPackage(controller_original)
    app = FlashImage(package.body(package.flashes()[0])).app_bytes()
    piece = {name: app[a - APP_BASE:a - APP_BASE + n] for name, (a, n) in BATTERY_PROTECTION.items()}
    assert (3526).to_bytes(2, "little") in piece["zikway_task: >= 3526 mV, normal"]
    assert (3301).to_bytes(2, "little") in piece["zikway_task: < 3301 mV, protection"]
    assert bytes.fromhex("5824") in piece["zikway_task: 400 ms, ADC, charge event 4"]           # r0 = 0x64
    assert (401).to_bytes(2, "little") in piece["zikway_task: 400 ms, ADC, charge event 4"]     # if (r0 < 0x191)
