@echo off
rem Double-click to start StageAI. Bypass applies to this one process only.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch.ps1" %*
if errorlevel 1 pause
