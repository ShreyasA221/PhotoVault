# Downloads the two programs the app bundles into vendor\ (git-ignored, CLAUDE.md §10):
#   exiftool.exe + exiftool_files\   dates and camera info from photos, RAW and videos (exiftool.org)
#   ffmpeg.exe                       video poster frames (gyan.dev "release essentials" build)
# setup.ps1 runs this; run it by hand to retry. Both are optional: without them the app uses its
# built-in readers (fewer formats) and shows no video posters.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # the progress bar makes Invoke-WebRequest very slow in PS 5.1
# Windows PowerShell 5.1 may default to old TLS versions that these sites refuse.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
Set-Location $PSScriptRoot
$vendor = Join-Path $PSScriptRoot "vendor"
New-Item -ItemType Directory $vendor -Force | Out-Null
$tmp = Join-Path $env:TEMP ("photolib-vendor-" + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
try {
    if (-not (Test-Path "$vendor\exiftool.exe")) {
        $ver = (Invoke-WebRequest "https://exiftool.org/ver.txt" -UseBasicParsing).Content.Trim()
        $zip = "$tmp\exiftool.zip"
        Write-Host "Downloading ExifTool $ver"
        Invoke-WebRequest "https://exiftool.org/exiftool-${ver}_64.zip" -OutFile $zip -UseBasicParsing
        Expand-Archive $zip -DestinationPath "$tmp\exiftool"
        $dir = Get-ChildItem "$tmp\exiftool" -Directory | Select-Object -First 1
        Copy-Item (Join-Path $dir.FullName "exiftool(-k).exe") "$vendor\exiftool.exe"
        Copy-Item (Join-Path $dir.FullName "exiftool_files") $vendor -Recurse -Force
        if (-not (Test-Path "$vendor\exiftool_files")) { throw "ExifTool's exiftool_files folder is missing" }
    } else { Write-Host "vendor\exiftool.exe already there" }

    if (-not (Test-Path "$vendor\ffmpeg.exe")) {
        $zip = "$tmp\ffmpeg.zip"
        Write-Host "Downloading FFmpeg (release essentials)"
        Invoke-WebRequest "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $zip -UseBasicParsing
        Expand-Archive $zip -DestinationPath "$tmp\ffmpeg"
        $exe = Get-ChildItem "$tmp\ffmpeg" -Recurse -Filter ffmpeg.exe | Select-Object -First 1
        Copy-Item $exe.FullName "$vendor\ffmpeg.exe"
    } else { Write-Host "vendor\ffmpeg.exe already there" }
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
# Both must actually run on this machine.
$exifVer = & "$vendor\exiftool.exe" -ver
if ($LASTEXITCODE -ne 0 -or -not $exifVer) { throw "vendor\exiftool.exe does not run" }
Write-Host "ExifTool $exifVer"
$ffVer = & "$vendor\ffmpeg.exe" -hide_banner -version | Select-Object -First 1
if (-not $ffVer) { throw "vendor\ffmpeg.exe does not run" }
Write-Host $ffVer
