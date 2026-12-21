@echo off
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\start_ai.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
start "" http://localhost:5173/knowledge
