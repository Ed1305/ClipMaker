@echo off
rem Starts ClickMaker. Run setup.ps1 once before the first start.
set "ROOT=%~dp0"
if not exist "%ROOT%app\node_modules\electron\dist\electron.exe" (
  echo ClickMaker isn't set up yet. Double-click setup.bat.
  pause
  exit /b 1
)
start "" "%ROOT%app\node_modules\electron\dist\electron.exe" "%ROOT%app"
