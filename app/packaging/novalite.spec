# PyInstaller. Run through packaging/build.py.
from pathlib import Path

here = Path(SPECPATH)
work = here.parent / "work"            # where packaging/build.py puts the icon and the version file
a = Analysis([str(here / "painel.py")], pathex=[str(here.parent / "src")], hiddenimports=["novalite.ui_painel.__main__"],
             excludes=["tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL"])
# Qt parts these windows never load
a.binaries = [b for b in a.binaries if not any(x in b[0].lower() for x in
              ("opengl32sw", "qt6quick", "qt6qml", "qt6pdf", "qt6virtualkeyboard", "qt6opengl"))]
a.datas = [d for d in a.datas if "translations" not in d[0].lower()]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="NovaLite", console=False, upx=False,
          icon=str(work / "icon.ico"), version=str(work / "NovaLite.version"))
COLLECT(exe, a.binaries, a.datas, name="NovaLite", upx=False)
