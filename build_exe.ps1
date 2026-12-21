# Builds dist\PhotosLibrary\ (PyInstaller one-folder build, see photolib.spec):
#   PhotosLibrary.exe  the app        photolib.exe  the command line        _app\  everything else
# exiftool and ffmpeg are copied into _app\ from vendor\ when present (get_vendor.ps1 fetches them).
# Copy the contents of dist\PhotosLibrary\ into your PhotosLibrary folder, next to the libraries.
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv here; run .\setup.ps1 first" }

if (-not $SkipTests) {
    & $py -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "tests failed; not building" }
}

& $py -m PyInstaller --noconfirm --clean photolib.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$out = "dist\PhotosLibrary"
foreach ($item in @("exiftool.exe", "exiftool_files", "ffmpeg.exe")) {
    $src = Join-Path "vendor" $item
    if (Test-Path $src) {
        Copy-Item $src -Destination "$out\_app" -Recurse -Force
        Write-Host "Bundled $item"
    } else {
        Write-Warning "vendor\$item not found: the build works without it (fewer formats / no video posters). Run .\get_vendor.ps1"
    }
}

# Smoke test: the frozen app loads every screen offscreen and reports QML problems.
$check = Join-Path $env:TEMP "photolib-build-check"  # scratch folder of this script only
$demo = Join-Path $check "PhotosLibrary\Demo"
if (Test-Path $check) { Remove-Item $check -Recurse -Force }
New-Item -ItemType Directory $demo -Force | Out-Null
$report = Join-Path $demo "report.txt"
$p = Start-Process -FilePath "$out\PhotosLibrary.exe" -ArgumentList "--library", "`"$demo`"", "--check", "`"$report`"" -Wait -PassThru
Get-Content $report
if ($p.ExitCode -ne 0) { throw "the built app reported problems (see above)" }
& "$out\photolib.exe" imports --library $demo
if ($LASTEXITCODE -ne 0) { throw "photolib.exe failed" }
Remove-Item $check -Recurse -Force
Write-Host "Built $out"
