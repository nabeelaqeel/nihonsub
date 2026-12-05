# PyInstaller spec for the NihonSub Windows app (GUI overlay).
# Build:  pyinstaller nihonsub_app.spec
# Output: dist/NihonSub.exe (one file, no console window)
#
# Models are NOT bundled — faster-whisper downloads them on first run
# (~500 MB for small) to the user's HF cache, per the distribution decision.

# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = collect_data_files("silero_vad")  # silero JIT model asset
datas += [
    ("src/app/assets/fonts/NotoSansJP.ttf", "assets/fonts"),  # bundled JP font (OFL)
    ("src/app/assets/fonts/OFL.txt", "assets/fonts"),
]

a = Analysis(
    ["src/app/__main__.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=[
        # torch lazy-imports are covered by pyinstaller-hooks-contrib;
        # these are the ones that historically need help:
        "torch",
        "silero_vad",
        "faster_whisper",
        "pyside6",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="NihonSub",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # GUI app — no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
