@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -ExecutionPolicy RemoteSigned -File "%~dp0tools\RoomControl.ps1"
if errorlevel 1 (
    echo Unable to open the manager. Check the error above and the Windows setup section in README.md.
    pause
    exit /b 1
)
