# PyInstaller spec: one windowed .exe, no console.   pyinstaller --noconfirm TavernCompanion.spec
# -*- mode: python ; coding: utf-8 -*-
a = Analysis(
    ["run_companion.py"],
    pathex=["."],
    binaries=[],
    datas=[],
    hiddenimports=["pystray._win32", "PIL._tkinter_finder"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "lupa"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="TavernCompanion",
    debug=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,          # tray app: no console window ("--once"/"--status" output goes to the log file)
    disable_windowed_traceback=False,
    icon=None,              # add Media/tavern.ico here when the studio icon exists
    version="version_info.txt",
)
