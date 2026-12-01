@echo off
setlocal
if not exist "%~dp0ai_room_codex.py" exit /b 0
if /i "%~1"=="wait" (
    if "%~4"=="" (
        "%~2" -B "%~dp0ai_room_codex.py" wait --lifetime "%~3"
    ) else (
        "%~3" -B "%~dp0ai_room_codex.py" wait --bound-thread "%~2" --lifetime "%~4"
    )
)
if /i "%~1"=="interrupt" (
    if "%~3"=="" (
        "%~2" -B "%~dp0ai_room_codex.py" interrupt
    ) else (
        "%~3" -B "%~dp0ai_room_codex.py" interrupt --bound-thread "%~2"
    )
)
exit /b 0

