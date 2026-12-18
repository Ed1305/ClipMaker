@echo off
rem One-time setup for ClickMaker (installs Python deps, FFmpeg, models and the app)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
pause
