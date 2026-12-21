# Sets up a fresh clone: creates .venv, installs the packages, downloads ExifTool and FFmpeg
# into vendor\, runs the tests.
#
#   powershell -ExecutionPolicy Bypass -File setup.ps1            # everything (dev)
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -RunOnly   # only what the app needs
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -SkipTests
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -SkipTools # no ExifTool/FFmpeg download
#
# Safe to run again: an existing .venv is reused and updated.

param(
    [switch]$RunOnly,
    [switch]$SkipTests,
    [switch]$SkipTools
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1. Find Python 3.12 or newer (the py launcher first, then python on PATH).
$python = $null
foreach ($candidate in @(@("py", "-3.13"), @("py", "-3.12"), @("python"))) {
    try {
        $exe = $candidate[0]
        $launcherArgs = @($candidate | Select-Object -Skip 1)
        $version = & $exe @launcherArgs -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $version -and [version]$version -ge [version]"3.12") {
            $python = $candidate
            break
        }
    } catch { }
}
if (-not $python) {
    Write-Host "Python 3.12 or newer was not found." -ForegroundColor Red
    Write-Host "Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again."
    exit 1
}
Write-Host "Using Python $version ($($python -join ' '))"

# 2. Create the virtual environment.
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "Creating .venv ..."
    $exe = $python[0]
    $launcherArgs = @($python | Select-Object -Skip 1)
    & $exe @launcherArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create .venv" }
} else {
    Write-Host ".venv already exists; updating it."
}

# 3. Install packages.
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
$requirements = if ($RunOnly) { "requirements.txt" } else { "requirements-dev.txt" }
Write-Host "Installing $requirements (PySide6 is a large download the first time) ..."
& $venvPython -m pip install -r $requirements
if ($LASTEXITCODE -ne 0) { throw "Package install failed" }

# 4. ExifTool (dates and camera info for HEIC, RAW and videos) and FFmpeg (video previews).
#    Downloaded into vendor\ once; already-present tools are kept. The app still works without
#    them, so a failed download (e.g. offline) is a warning, not an error.
if (-not $SkipTools) {
    Write-Host "Getting ExifTool and FFmpeg into vendor\ ..."
    try {
        & (Join-Path $PSScriptRoot "get_vendor.ps1")
    } catch {
        Write-Host "Could not download the tools: $($_.Exception.Message)" -ForegroundColor Yellow
        Write-Host "Run .\get_vendor.ps1 again later (it needs internet access)." -ForegroundColor Yellow
    }
}
$missingTools = @()
foreach ($tool in @("exiftool", "ffmpeg")) {
    $inVendor = Test-Path (Join-Path $PSScriptRoot "vendor\$tool.exe")
    $onPath = [bool](Get-Command $tool -ErrorAction SilentlyContinue)
    if (-not ($inVendor -or $onPath)) { $missingTools += "$tool.exe" }
}
if ($missingTools) {
    $why = "Without ExifTool, HEIC/RAW/video dates fall back to file and folder names; " +
        "without FFmpeg, videos have no preview. Run .\get_vendor.ps1 to add them."
    Write-Host ("Missing: " + ($missingTools -join ", ") + ". " + $why) -ForegroundColor Yellow
}

# 5. Check the setup by running the tests (needs the dev packages).
if (-not $RunOnly -and -not $SkipTests) {
    Write-Host "Running tests ..."
    & $venvPython -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed: the setup is incomplete" }
}

Write-Host ""
Write-Host "Done. Try:" -ForegroundColor Green
Write-Host "  .venv\Scripts\python -m photolib.cli scan <dump folder>"
Write-Host "  .venv\Scripts\python -m photolib.ui.main --library <library folder>"
