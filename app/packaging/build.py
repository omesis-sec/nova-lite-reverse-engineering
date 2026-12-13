"""Builds dist/NovaLite and a zip ready for a release. Usage: python packaging/build.py"""
import hashlib
import os
import shutil
import sys
import tomllib
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
OUT, WORK = ROOT / "dist", ROOT / "work"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
FORBIDDEN = (".ufw", ".fw")

VERSION_FILE = """VSVersionInfo(ffi=FixedFileInfo(filevers={t}, prodvers={t}),
 kids=[StringFileInfo([StringTable("041604B0", [StringStruct("FileDescription", "{d}"),
  StringStruct("ProductName", "{d}"), StringStruct("FileVersion", "{v}"), StringStruct("ProductVersion", "{v}")])]),
  VarFileInfo([VarStruct("Translation", [0x416, 1200])])])
"""


def draw_icon(path):
    from PySide6.QtGui import QGuiApplication

    sys.path.insert(0, str(ROOT / "src"))
    from novalite.ui.icons import write_ico
    _app = QGuiApplication.instance() or QGuiApplication([])
    write_ico(path)


def main():
    import PyInstaller.__main__
    for d in (OUT / "NovaLite", WORK):
        shutil.rmtree(d, ignore_errors=True)
    WORK.mkdir()
    draw_icon(WORK / "icon.ico")
    numbers = tuple(int(x) for x in (VERSION + ".0.0.0").split(".")[:4])
    (WORK / "NovaLite.version").write_text(VERSION_FILE.format(t=numbers, d="Nova Lite Painel (nao oficial)", v=VERSION), "utf-8")
    PyInstaller.__main__.run([str(ROOT / "packaging/novalite.spec"), "--noconfirm", "--distpath", str(OUT),
                              "--workpath", str(WORK)])
    folder = OUT / "NovaLite"
    for doc in ("README.md", "README.pt-BR.md", "LICENSE", "THIRD_PARTY.md"):
        shutil.copy(ROOT / doc, folder)
    shutil.copytree(ROOT / "licenses", folder / "licenses")
    files = sorted(f for f in folder.rglob("*") if f.is_file())
    bad = [f for f in files if f.suffix.lower() in FORBIDDEN or "jl_firmware" in f.name.lower()]
    if bad:
        sys.exit(f"Arquivos de terceiros no pacote: {bad}")
    target = OUT / f"NovaLite-{VERSION}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            z.write(f, f.relative_to(OUT))
    print(target, f"{target.stat().st_size / 2**20:.1f} MB", hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
