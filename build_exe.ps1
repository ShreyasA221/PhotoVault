# Builds dist\photolib\photolib.exe (PyInstaller one-folder build).
# Put exiftool.exe (and its exiftool_files\ folder) next to photolib.exe to enable ExifTool.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
.\.venv\Scripts\python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "tests failed; not building" }
.\.venv\Scripts\pyinstaller --noconfirm --clean --onedir --console --name photolib `
    --collect-submodules pillow_heif `
    photolib\cli.py
