# Third-party software

The program in this folder is licensed under Apache-2.0 (see `LICENSE`). The release zip also contains:

| Component | License | Text |
|---|---|---|
| Qt 6 and PySide6 / Shiboken6 (Qt for Python) | LGPL-3.0 | `licenses/lgpl-3.0.txt`, `licenses/gpl-3.0.txt` |
| Fluent System Icons (paths of the icons in use) | MIT | `licenses/fluent-icons.txt` |
| OpenSSL 3, through CPython | Apache-2.0 | `LICENSE` |
| CPython runtime | PSF-2.0 | `licenses/Python.txt` |
| PyInstaller bootloader | GPL-2.0 with an exception that allows distributing the programs it packs under any license | <https://pyinstaller.org/en/stable/license.html> |

Qt and PySide6 are unmodified and ship as separate DLL and PYD files in `_internal/PySide6`, so they can be replaced with another
compatible build. Their source code: <https://download.qt.io/official_releases/QtForPython/> and
<https://download.qt.io/official_releases/qt/>.

## Not included

- **GameSir firmware.** The installer downloads the official `.ufw` file from GameSir, or reads the one that you provide.
- **`jl_firmware_upgrade_x64.dll`**, by JieLi. The installer downloads it from GameSir's official updater to your computer, or loads it from
  your copy. It is not redistributed here.

This project is not affiliated with or endorsed by GameSir or JieLi. Their names are used only to say what the programs work with.
