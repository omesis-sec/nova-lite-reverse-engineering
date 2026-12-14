import hashlib
import io
import zipfile

import pytest

from novalite.device import jl_dll
from novalite.firmware import builder, catalog, download


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def packed(name, data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)
        z.writestr("outro.exe", b"x" * 1000)
    return out.getvalue()


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(download, "DONGLE_V16_SHA256", hashlib.sha256(b"firmware").hexdigest())
    monkeypatch.setattr(jl_dll, "DLL_SHA256", hashlib.sha256(b"dll" * 500).hexdigest())


def test_firmware(pinned):
    seen = []
    assert download.firmware(seen.append, lambda url: Response(b"firmware")) == b"firmware" and seen[-1] == 100


def test_tool_takes_only_the_dll(pinned, tmp_path):
    path = download.tool(tmp_path / "new", open_=lambda url: Response(packed(jl_dll.DLL_NAME, b"dll" * 500)))
    assert path.read_bytes() == b"dll" * 500 and [f.name for f in path.parent.iterdir()] == [jl_dll.DLL_NAME]


@pytest.mark.parametrize("data", [b"", b"firmwarX", b"x" * (download.LIMIT + 1)])
def test_unexpected_firmware_is_refused(pinned, data):
    with pytest.raises(download.DownloadError):
        download.firmware(open_=lambda url: Response(data))


@pytest.mark.parametrize("data", [b"", b"not a zip" * 20, packed("outra.dll", b"dll" * 500), packed(jl_dll.DLL_NAME, b"other"),
                                  packed(jl_dll.DLL_NAME, b"dll" * 500)[:65]])
def test_unexpected_tool_is_refused_and_not_saved(pinned, tmp_path, data):
    with pytest.raises(download.DownloadError):
        download.tool(tmp_path / "new", open_=lambda url: Response(data))
    assert not (tmp_path / "new").exists()


def test_no_connection():
    def offline(url):
        raise OSError("sem rede")
    with pytest.raises(download.DownloadError, match="sem rede"):
        download.firmware(open_=offline)


def test_wrong_files_are_explained(original):
    patched = builder.build(original, builder_image()).data
    assert "já foi modificado" in builder.explain(patched)
    assert "não é o firmware" in builder.explain(b"lixo")
    from conftest import ORIGINAL
    controller = ORIGINAL.parent / "ctrl.ufw"
    if controller.exists():
        assert "do controle" in builder.explain(controller.read_bytes())


def builder_image():
    from novalite.firmware.catalog import BATTERY_V2
    return BATTERY_V2


@pytest.fixture
def controller_pinned(monkeypatch):
    monkeypatch.setattr(download, "CONTROLLER_V70_SHA256", hashlib.sha256(b"controller").hexdigest())


def test_controller_firmware(controller_pinned):
    urls = []

    def open_(url):
        urls.append(url)
        return Response(b"controller")
    assert download.firmware(open_=open_, target=catalog.CONTROLLER) == b"controller"
    assert urls == [download.CONTROLLER_FIRMWARE_URL] and "T4N_lite_V70" in urls[0]


def test_each_device_gets_only_its_own_firmware(pinned, controller_pinned):
    with pytest.raises(download.DownloadError, match="não é o esperado"):
        download.firmware(open_=lambda url: Response(b"firmware"), target=catalog.CONTROLLER)
    with pytest.raises(download.DownloadError, match="não é o esperado"):
        download.firmware(open_=lambda url: Response(b"controller"))


@pytest.mark.parametrize("data", [b"", b"controllex", b"x" * (download.LIMIT + 1)])
def test_unexpected_controller_firmware_is_refused(controller_pinned, data):
    with pytest.raises(download.DownloadError):
        download.firmware(open_=lambda url: Response(data), target=catalog.CONTROLLER)
