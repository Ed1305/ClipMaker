# Puts everything the engine needs inside engine\ so the installer runs on a PC with nothing installed:
#   engine\python\        portable Python 3.12 (python.org embeddable build) with requirements.txt installed
#   engine\bin\ffmpeg\    ffmpeg.exe + ffprobe.exe (BtbN GPL build with AMF / NVENC / QSV encoders)
#   engine\models\        YuNet face detector (optional; the engine falls back to OpenCV's built-in detector)
# Used by .github/workflows/release.yml. You can also run it on your own PC before `npm run dist`:
#   powershell -ExecutionPolicy Bypass -File .\packaging\bundle-runtime.ps1
param(
  [string]$PythonVersion = "3.12.10"
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Engine = Join-Path $Root "engine"
$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) "clickmaker-bundle"
New-Item -ItemType Directory -Force $Tmp | Out-Null

function Step($t) { Write-Host "`n==> $t" -ForegroundColor Yellow }

# 1. Portable Python ------------------------------------------------------------
Step "Portable Python $PythonVersion"
$PyDir = Join-Path $Engine "python"
if (Test-Path $PyDir) { Remove-Item $PyDir -Recurse -Force }
$zip = Join-Path $Tmp "python-embed.zip"
Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $zip
Expand-Archive $zip -DestinationPath $PyDir

# The embeddable build ignores PYTHONPATH and the working folder. Its ._pth file is the whole search
# path, so add site-packages and the engine folder (..) so `python -m clickmaker.main` finds the code.
$pth = Get-ChildItem $PyDir -Filter "python3*._pth" | Select-Object -First 1
$zipName = (Get-ChildItem $PyDir -Filter "python3*.zip" | Select-Object -First 1).Name
Set-Content -Path $pth.FullName -Encoding ascii -Value @($zipName, ".", "Lib\site-packages", "..", "import site")

$py = Join-Path $PyDir "python.exe"
Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile (Join-Path $Tmp "get-pip.py")
& $py (Join-Path $Tmp "get-pip.py") --no-warn-script-location
if ($LASTEXITCODE -ne 0) { throw "get-pip failed" }
& $py -m pip install --no-warn-script-location --no-cache-dir -r (Join-Path $Engine "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
# pip itself isn't needed at runtime
& $py -m pip uninstall -y pip setuptools wheel | Out-Null
Get-ChildItem $PyDir -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# 2. FFmpeg ---------------------------------------------------------------------
Step "FFmpeg"
$ffDir = Join-Path $Engine "bin\ffmpeg"
if (Test-Path $ffDir) { Remove-Item $ffDir -Recurse -Force }
$ffZip = Join-Path $Tmp "ffmpeg.zip"
$ffTmp = Join-Path $Tmp "ffmpeg"
Invoke-WebRequest "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" -OutFile $ffZip
if (Test-Path $ffTmp) { Remove-Item $ffTmp -Recurse -Force }
Expand-Archive $ffZip -DestinationPath $ffTmp
$inner = Get-ChildItem $ffTmp -Directory | Select-Object -First 1
New-Item -ItemType Directory -Force (Join-Path $ffDir "bin") | Out-Null
# Only what the engine calls. ffplay and the docs would add ~150 MB for nothing.
Copy-Item (Join-Path $inner.FullName "bin\ffmpeg.exe") (Join-Path $ffDir "bin")
Copy-Item (Join-Path $inner.FullName "bin\ffprobe.exe") (Join-Path $ffDir "bin")
Copy-Item (Join-Path $inner.FullName "LICENSE.txt") $ffDir -ErrorAction SilentlyContinue
& (Join-Path $ffDir "bin\ffmpeg.exe") -hide_banner -encoders | Select-String "_amf|_nvenc|_qsv|libx264" | ForEach-Object { "   " + $_.Line.Trim() }

# 3. Face detector ----------------------------------------------------------------
Step "Face detector"
$models = Join-Path $Engine "models"
New-Item -ItemType Directory -Force $models | Out-Null
try {
  Invoke-WebRequest "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx" -OutFile (Join-Path $models "face_detection_yunet_2023mar.onnx")
} catch {
  Write-Host "   YuNet download failed; the app will use OpenCV's built-in face detector." -ForegroundColor DarkYellow
}

Remove-Item $Tmp -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "`nRuntime bundled into $Engine" -ForegroundColor Green
