$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

& (Join-Path $root "build.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Application build failed."
}

Copy-Item -LiteralPath (Join-Path $root "work\app-dist\媒体下载器.exe") `
    -Destination (Join-Path $root "outputs\MediaDownloader-1.1.1-Portable.exe") `
    -Force

$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $iscc) {
    throw "Inno Setup 6 was not found. Install JRSoftware.InnoSetup first."
}

$ytDlp = Join-Path $env:APPDATA "Python\Python314\Scripts\yt-dlp.exe"
if (-not (Test-Path -LiteralPath $ytDlp)) {
    $ytDlp = (Get-Command yt-dlp -ErrorAction Stop).Source
}

$ffmpeg = Join-Path $env:LOCALAPPDATA "Programs\ffmpeg\bin\ffmpeg.exe"
if (-not (Test-Path -LiteralPath $ffmpeg)) {
    $ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source
}
$ffprobe = Join-Path (Split-Path -Parent $ffmpeg) "ffprobe.exe"
if (-not (Test-Path -LiteralPath $ffprobe)) {
    throw "ffprobe.exe was not found next to ffmpeg.exe."
}

$node = (Get-Command node -ErrorAction Stop).Source
$stage = Join-Path $root "work\installer-stage"
$stageBin = Join-Path $stage "bin"

if (Test-Path -LiteralPath $stage) {
    $resolvedStage = [System.IO.Path]::GetFullPath($stage)
    $allowedRoot = [System.IO.Path]::GetFullPath((Join-Path $root "work"))
    if (-not $resolvedStage.StartsWith(
        $allowedRoot + [System.IO.Path]::DirectorySeparatorChar,
        [System.StringComparison]::OrdinalIgnoreCase
    )) {
        throw "Refusing to clean installer staging directory outside work."
    }
    [System.IO.Directory]::Delete($resolvedStage, $true)
}

[System.IO.Directory]::CreateDirectory($stageBin) | Out-Null
Copy-Item -LiteralPath $ytDlp -Destination (Join-Path $stageBin "yt-dlp.exe") -Force
Copy-Item -LiteralPath $ffmpeg -Destination (Join-Path $stageBin "ffmpeg.exe") -Force
Copy-Item -LiteralPath $ffprobe -Destination (Join-Path $stageBin "ffprobe.exe") -Force
Copy-Item -LiteralPath $node -Destination (Join-Path $stageBin "node.exe") -Force

& $iscc (Join-Path $root "installer\media-downloader.iss")
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup compilation failed with exit code $LASTEXITCODE"
}

$installer = Join-Path $root "outputs\MediaDownloader-1.1.1-Setup.exe"
$hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash
"$hash  MediaDownloader-1.1.1-Setup.exe" |
    Set-Content -LiteralPath (Join-Path $root "outputs\安装包SHA256.txt") -Encoding ascii

Write-Host "Installer built: $installer"
Write-Host "SHA256: $hash"
