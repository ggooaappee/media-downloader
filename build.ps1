$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$icon = Join-Path $root "assets\app_icon.ico"
$entry = Join-Path $root "video_downloader.py"

python tools/make_icon.py
python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "媒体下载器" `
    --icon $icon `
    --add-data "$icon;assets" `
    --distpath (Join-Path $root "work\app-dist") `
    --workpath (Join-Path $root "work\pyinstaller") `
    --specpath (Join-Path $root "work") `
    $entry

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host "Built: $root\work\app-dist\媒体下载器.exe"
