# Downloads the two programs the app bundles into vendor\ (git-ignored, CLAUDE.md §10):
#   exiftool.exe + exiftool_files\   dates and camera info from photos, RAW and videos (exiftool.org)
#   ffmpeg.exe                       video poster frames (gyan.dev "release essentials" build)
# setup.ps1 runs this; run it by hand to retry. Both are optional: without them the app uses its
# built-in readers (fewer formats) and shows no video posters.
#
# Each download is checked against the SHA-256 its publisher lists before anything is unpacked.
# The two tools are handled separately: one failing does not stop the other.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # the progress bar makes Invoke-WebRequest very slow in PS 5.1
# Windows PowerShell 5.1 may default to old TLS versions that these sites refuse.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
Set-Location $PSScriptRoot
$vendor = Join-Path $PSScriptRoot "vendor"
New-Item -ItemType Directory $vendor -Force | Out-Null

# SourceForge (where ExifTool's zips live) answers PowerShell's user agent with an HTML page
# instead of the file, so downloads use a plain tool-like agent.
$agent = "Wget/1.21.4"
$curl = Join-Path $env:SystemRoot "System32\curl.exe"   # built into Windows 10 1803+ / 11

function Save-Url([string]$url, [string]$out) {
    if (Test-Path $out) { Remove-Item $out -Force }
    if (Test-Path $curl) {
        & $curl --fail --silent --show-error --location --retry 3 --connect-timeout 30 -A $agent -o $out $url
        if ($LASTEXITCODE -eq 0) { return }
        Write-Host "  curl could not get $url (exit $LASTEXITCODE); trying PowerShell" -ForegroundColor DarkYellow
    }
    Invoke-WebRequest $url -OutFile $out -UseBasicParsing -UserAgent $agent -MaximumRedirection 10
}

function Get-Text([string]$url) {
    $f = Join-Path $tmp ("text-" + [guid]::NewGuid())
    Save-Url $url $f
    return [IO.File]::ReadAllText($f)
}

# Downloads the first of $urls that gives a zip whose SHA-256 is $sha256.
function Get-VerifiedZip([string[]]$urls, [string]$out, [string]$sha256) {
    $why = @()
    foreach ($url in $urls) {
        try {
            Save-Url $url $out
            $head = New-Object byte[] 2
            $fs = [IO.File]::OpenRead($out)
            try { $n = $fs.Read($head, 0, 2) } finally { $fs.Dispose() }
            if (-not ($n -eq 2 -and $head[0] -eq 0x50 -and $head[1] -eq 0x4B)) {
                throw "not a zip file (the site probably sent a web page)"
            }
            $got = (Get-FileHash $out -Algorithm SHA256).Hash
            if ($got -ne $sha256.ToUpper()) { throw "SHA-256 is $got, expected $($sha256.ToUpper())" }
            return
        } catch {
            $why += "$url : $($_.Exception.Message)"
        }
    }
    throw ("download failed:`n  " + ($why -join "`n  "))
}

function Install-ExifTool {
    $ver = (Get-Text "https://exiftool.org/ver.txt").Trim()
    if ($ver -notmatch '^\d+\.\d+$') { throw "unexpected version text from exiftool.org: '$ver'" }
    $name = "exiftool-${ver}_64.zip"
    $sums = Get-Text "https://exiftool.org/checksums.txt"
    $m = [regex]::Match($sums, "SHA2-256\(" + [regex]::Escape($name) + "\)\s*=\s*([0-9a-fA-F]{64})")
    if (-not $m.Success) { throw "no SHA-256 for $name in exiftool.org/checksums.txt" }
    Write-Host "Downloading ExifTool $ver"
    $zip = Join-Path $tmp $name
    Get-VerifiedZip @(
        "https://sourceforge.net/projects/exiftool/files/$name/download",
        "https://downloads.sourceforge.net/project/exiftool/$name",
        "https://exiftool.org/$name"
    ) $zip $m.Groups[1].Value
    Expand-Archive $zip -DestinationPath "$tmp\exiftool"
    $exe = Get-ChildItem "$tmp\exiftool" -Recurse -Filter "exiftool(-k).exe" | Select-Object -First 1
    if (-not $exe) { throw "exiftool(-k).exe not found in $name" }
    $files = Join-Path $exe.DirectoryName "exiftool_files"
    if (-not (Test-Path $files)) { throw "exiftool_files folder not found in $name" }
    Copy-Item $files $vendor -Recurse -Force
    Copy-Item $exe.FullName "$vendor\exiftool.exe"   # last, so a half-done install is retried
}

function Install-FFmpeg {
    $base = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
    $sha = (Get-Text "$base.sha256").Trim().Split()[0]
    if ($sha -notmatch '^[0-9a-fA-F]{64}$') { throw "unexpected checksum text from gyan.dev: '$sha'" }
    Write-Host "Downloading FFmpeg (release essentials)"
    $zip = Join-Path $tmp "ffmpeg.zip"
    Get-VerifiedZip @($base) $zip $sha
    Expand-Archive $zip -DestinationPath "$tmp\ffmpeg"
    $exe = Get-ChildItem "$tmp\ffmpeg" -Recurse -Filter ffmpeg.exe | Select-Object -First 1
    if (-not $exe) { throw "ffmpeg.exe not found in the zip" }
    Copy-Item $exe.FullName "$vendor\ffmpeg.exe"
}

$failed = @()
$tmp = Join-Path $env:TEMP ("photolib-vendor-" + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
try {
    if (Test-Path "$vendor\exiftool.exe") { Write-Host "vendor\exiftool.exe already there" }
    else {
        try { Install-ExifTool } catch { $failed += "ExifTool: $($_.Exception.Message)" }
    }
    if (Test-Path "$vendor\ffmpeg.exe") { Write-Host "vendor\ffmpeg.exe already there" }
    else {
        try { Install-FFmpeg } catch { $failed += "FFmpeg: $($_.Exception.Message)" }
    }
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

# Whatever is there must actually run on this machine.
if (Test-Path "$vendor\exiftool.exe") {
    $exifVer = & "$vendor\exiftool.exe" -ver
    if ($LASTEXITCODE -ne 0 -or -not $exifVer) { $failed += "ExifTool: vendor\exiftool.exe does not run" }
    else { Write-Host "ExifTool $exifVer" }
}
if (Test-Path "$vendor\ffmpeg.exe") {
    $ffVer = & "$vendor\ffmpeg.exe" -hide_banner -version | Select-Object -First 1
    if (-not $ffVer) { $failed += "FFmpeg: vendor\ffmpeg.exe does not run" }
    else { Write-Host $ffVer }
}
if ($failed) { throw ($failed -join "`n") }
