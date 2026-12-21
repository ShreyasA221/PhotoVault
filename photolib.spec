# -*- mode: python ; coding: utf-8 -*-
# One-folder build (CLAUDE.md §9): dist\PhotosLibrary\ holds
#   PhotosLibrary.exe  the app (no console window)
#   photolib.exe       the command line (scan / import / undo / backup)
# sharing one _app\ folder. build_exe.ps1 copies exiftool and ffmpeg into _app\.
# Copy the contents of dist\PhotosLibrary\ into your PhotosLibrary folder: each library
# (Home, Prajakta Mobile, ...) is a folder next to the program.
from PyInstaller.utils.hooks import collect_submodules

hidden = collect_submodules("pillow_heif") + [
    # used from QML only, so PyInstaller cannot see them in the Python code
    "PySide6.QtQuickControls2",
    "PySide6.QtMultimedia",
]

app = Analysis(
    ["packaging/app_entry.py"],
    pathex=["."],
    datas=[("photolib/ui/qml", "photolib/ui/qml"), ("photolib/ui/assets", "photolib/ui/assets")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest"],
)
cli = Analysis(
    ["packaging/cli_entry.py"],
    pathex=["."],
    hiddenimports=collect_submodules("pillow_heif"),
    excludes=["tkinter", "pytest", "PySide6"],
)

app_exe = EXE(
    PYZ(app.pure),
    app.scripts,
    exclude_binaries=True,
    name="PhotosLibrary",
    console=False,
    contents_directory="_app",
    icon="photolib/ui/assets/app.ico",  # placeholder: packaging/make_icon.py
    upx=False,
)
cli_exe = EXE(
    PYZ(cli.pure),
    cli.scripts,
    exclude_binaries=True,
    name="photolib",
    console=True,
    contents_directory="_app",
    icon="photolib/ui/assets/app.ico",
    upx=False,
)
coll = COLLECT(
    app_exe,
    cli_exe,
    app.binaries,
    app.datas,
    cli.binaries,
    cli.datas,
    upx=False,
    name="PhotosLibrary",
)
