# PyInstaller spec for a portable, single-file Windows build.
# Build on Windows with 32-bit Python (PyInstaller does not cross-compile, and
# J2534 driver DLLs are 32-bit):
#   pip install -r requirements-dev.txt
#   python packaging/collect_licenses.py
#   pyinstaller build.spec
# Output: dist/VW-HSL-Logger.exe
#
# ui/ and the default configs/*.csv are bundled read-only inside the exe.
# At runtime the app creates writable configs/ and logs/ folders next to
# the exe itself (see app.py's _app_dir()/_ensure_configs_dir()), seeded
# from the bundled defaults on first run, so the result is a single
# portable exe that, once run, keeps its state in a folder beside it.

import re
import sys

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

with open("app.py", encoding="utf-8") as f:
    VERSION = re.search(r'^__version__ = "(.+)"', f.read(), re.M).group(1)
numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("FileDescription", "VW HSL Logger"),
                        StringStruct("FileVersion", VERSION),
                        StringStruct("LegalCopyright", "MIT License, see GitHub"),
                        StringStruct("OriginalFilename", "VW-HSL-Logger.exe"),
                        StringStruct("ProductName", "VW HSL Logger"),
                        StringStruct("ProductVersion", VERSION),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("ui", "ui"),
        ("configs", "configs"),
        ("THIRD_PARTY_LICENSES.txt", "."),
    ],
    hiddenimports=[
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "clr_loader",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

# Passing a.binaries/a.datas directly into EXE() (rather than to a separate
# COLLECT()) is what makes this a --onefile build: everything gets packed
# into the single exe, which self-extracts to a temp dir at launch.
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VW-HSL-Logger",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=version_info if sys.platform == "win32" else None,
)
