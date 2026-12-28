# PyInstaller spec for a portable, single-file Windows build.
# Build on Windows (PyInstaller does not cross-compile):
#   pip install -r requirements.txt pyinstaller
#   pyinstaller build.spec
# Output: dist/VW-HSL-Logger.exe
#
# ui/ and the default configs/*.csv are bundled read-only inside the exe.
# At runtime the app creates writable configs/ and logs/ folders next to
# the exe itself (see app.py's _app_dir()/_ensure_configs_dir()), seeded
# from the bundled defaults on first run, so the result is a single
# portable exe that, once run, keeps its state in a folder beside it.

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("ui", "ui"),
        ("configs", "configs"),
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
)
