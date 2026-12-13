# Third-party software

The program in this folder is licensed under Apache-2.0 (see `LICENSE`). The release zip also contains the files below, all in
`_internal` except `NovaLite.exe`:

| Component | Files | License | Text |
|---|---|---|---|
| Qt 6.12.1 and PySide6 / Shiboken6 6.12.1 (Qt for Python) | `Qt6*.dll`, `PySide6/*.pyd`, `PySide6/plugins/*`, `pyside6.abi3.dll`, `Shiboken.pyd`, `shiboken6.abi3.dll` | LGPL-3.0 | `licenses/lgpl-3.0.txt`, `licenses/gpl-3.0.txt` |
| Code inside the Qt files: FreeType, HarfBuzz, libpng, PCRE2, zlib, libjpeg-turbo, libtiff, libwebp, the Public Suffix List and others | (in the Qt files above) | One per component: BSD, MIT, FTL, IJG, libpng, libtiff, Unicode, MPL-2.0 and others | `licenses/qt-third-party.txt` |
| CPython 3.13.18, built by python-build-standalone | `python313.dll`, `python3.dll`, `_ctypes.pyd`, `_decimal.pyd`, `_queue.pyd`, `_socket.pyd`, `_uuid.pyd`, `_wmi.pyd`, `select.pyd`, `unicodedata.pyd`, `base_library.zip` | PSF-2.0 | `licenses/Python.txt` |
| Code inside the CPython files: mpdecimal, HACL\*, mimalloc, zlib and the others that CPython lists | (in the CPython files above) | BSD-2-Clause, MIT, Zlib and others | `licenses/python-third-party.txt` |
| libffi 3.4.2 | `libffi-8.dll` | MIT | `licenses/python-third-party.txt` |
| bzip2 1.0.8 | `_bz2.pyd` | bzip2 (BSD-style) | `licenses/Python.txt` |
| liblzma, from XZ Utils 5.8.4 | `_lzma.pyd` | 0BSD | none required |
| SQLite 3.53.1 | `sqlite3.dll`, `_sqlite3.pyd` | Public domain | <https://www.sqlite.org/copyright.html> |
| OpenSSL 3.5.9, through CPython | `libcrypto-3-x64.dll`, `libssl-3-x64.dll`, `_ssl.pyd`, `_hashlib.pyd` | Apache-2.0 | `LICENSE` |
| Microsoft Visual C++ runtime 14.44 | `VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`, `MSVCP140.dll`, `MSVCP140_1.dll`, `MSVCP140_2.dll` | Microsoft Distributable Code, under the Visual Studio license terms | `licenses/Python.txt`, "Additional Conditions for this Windows binary build" |
| PyInstaller bootloader | `NovaLite.exe` | GPL-2.0 with an exception that allows distributing the programs it packs under any license | <https://pyinstaller.org/en/stable/license.html> |
| Fluent System Icons (paths of the icons in use) | (in the program's code) | MIT | `licenses/fluent-icons.txt` |

Qt and PySide6 are unmodified and ship as separate DLL and PYD files in `_internal/PySide6`, so they can be replaced with another
compatible build. Their source code: <https://download.qt.io/official_releases/QtForPython/> and
<https://download.qt.io/official_releases/qt/>.

The Microsoft Visual C++ runtime files come unmodified with the CPython and Qt for Python builds, and are Microsoft's. They may
only run on Microsoft platforms; their notices must not be changed; and they must not be used in malicious, deceptive or unlawful
programs. This program is not from or endorsed by Microsoft.

## Not included

- **GameSir firmware.** The installer downloads the official `.ufw` file from GameSir, or reads the one that you provide.
- **`jl_firmware_upgrade_x64.dll`**, by JieLi. The installer downloads it from GameSir's official updater to your computer, or loads it from
  your copy. It is not redistributed here.

This project is not affiliated with or endorsed by GameSir or JieLi. Their names are used only to say what the programs work with.
