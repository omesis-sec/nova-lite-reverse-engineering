import random

import pytest

from novalite.firmware import builder, catalog
from novalite.firmware.ufw import FlashImage, UfwError, UfwPackage, crc16, enc


def test_enc_is_its_own_inverse():
    data = random.Random(1).randbytes(100)
    assert enc(enc(data, 0xABCD), 0xABCD) == data


def test_crc16_is_xmodem():
    assert crc16(b"123456789") == 0x31C3


@pytest.mark.parametrize("image", catalog.IMAGES.values(), ids=lambda i: i.id)
def test_build_gives_the_pinned_file(original, image):
    result = builder.build(original, image)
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
