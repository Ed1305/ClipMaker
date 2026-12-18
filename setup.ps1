# ClickMaker one-time setup. Run from the ClickMaker folder:
#   Double-click setup.bat
#   or:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Engine = Join-Path $Root "engine"
$App = Join-Path $Root "app"
$Data = Join-Path $env:APPDATA "ClickMaker"

function Step($t) { Write-Host "`n==> $t" -ForegroundColor Yellow }
function Have($cmd) { $null -ne (Get-Command $cmd -ErrorAction SilentlyContinue) }

Write-Host "ClickMaker setup" -ForegroundColor Cyan

# 1. Python 3.12 -------------------------------------------------------------
Step "Checking Python 3.12"
$py = $null
if (Have "py") { try { & py -3.12 -c "print(1)" *> $null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-3.12") } } catch {} }
if (-not $py) {
  if (Have "winget") {
    Write-Host "Installing Python 3.12 with winget..."
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements --silent
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    $py = @("py", "-3.12")
  } else {
    throw "Python 3.12 not found. Install it from https://www.python.org/downloads/ (tick 'Add to PATH'), then run setup again."
  }
}

# 2. Node.js -------------------------------------------------------------------
Step "Checking Node.js"
if (-not (Have "node")) {
  if (Have "winget") {
    winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements --silent
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
  } else { throw "Node.js not found. Install the LTS from https://nodejs.org then run setup again." }
}
node -v

# 3. Python engine --------------------------------------------------------------
Step "Creating the engine's Python environment"
$venvPy = Join-Path $Engine ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
  & $py[0] $py[1] -m venv (Join-Path $Engine ".venv")
}
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r (Join-Path $Engine "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# 4. FFmpeg (GPL build with AMD AMF, NVIDIA NVENC and Intel QSV encoders) -------
Step "Getting FFmpeg"
$ffDir = Join-Path $Engine "bin\ffmpeg"
if (-not (Test-Path (Join-Path $ffDir "bin\ffmpeg.exe"))) {
  $zip = Join-Path $env:TEMP "clickmaker-ffmpeg.zip"
  $tmp = Join-Path $env:TEMP "clickmaker-ffmpeg"
  Invoke-WebRequest "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" -OutFile $zip
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
  Expand-Archive $zip -DestinationPath $tmp
  New-Item -ItemType Directory -Force (Join-Path $Engine "bin") | Out-Null
  $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
  if (Test-Path $ffDir) { Remove-Item $ffDir -Recurse -Force }
  Move-Item $inner.FullName $ffDir
  Remove-Item $zip -Force
}
try {
  $encs = & (Join-Path $ffDir "bin\ffmpeg.exe") -hide_banner -encoders | Select-String "_amf|_nvenc|_qsv"
  $encs | ForEach-Object { "   " + $_.Line.Trim() }
} catch {}

# 5. Models ----------------------------------------------------------------------
Step "Downloading AI models (face detector + Whisper 'small')"
New-Item -ItemType Directory -Force (Join-Path $Data "models") | Out-Null
$yunet = Join-Path $Data "models\face_detection_yunet_2023mar.onnx"
if (-not (Test-Path $yunet)) {
  try {
    Invoke-WebRequest "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx" -OutFile $yunet
  } catch { Write-Host "   Face model download failed; ClickMaker will use its built-in detector." -ForegroundColor DarkYellow }
}
Push-Location $Engine
try { & $venvPy -m clickmaker.prefetch small } catch { Write-Host "   Whisper download failed; it will retry on first use." -ForegroundColor DarkYellow }
Pop-Location

# 6. Desktop app -------------------------------------------------------------------
Step "Installing and building the desktop app"
Push-Location $App
npm install --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
npm run build
if ($LASTEXITCODE -ne 0) { throw "UI build failed" }
Pop-Location

# 7. Shortcut ------------------------------------------------------------------------
Step "Creating a desktop shortcut"
$electron = Join-Path $App "node_modules\electron\dist\electron.exe"
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "ClickMaker.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = $electron
$s.Arguments = "`"$App`""
$s.WorkingDirectory = $App
$ico = Join-Path $App "electron\icon.ico"
if (Test-Path $ico) { $s.IconLocation = $ico }
$s.Description = "ClickMaker - long video to viral shorts"
$s.Save()

Write-Host "`nDone. Open ClickMaker from the desktop shortcut or start.bat." -ForegroundColor Green
