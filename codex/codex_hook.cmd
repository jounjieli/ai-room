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
if /i "%~1"=="check" goto check
exit /b 0

:check
rem Use the desktop thread environment only to skip an empty inbox.
rem Python still checks the hook event, the registered session and the inbox.
set "room_home=%AI_ROOM_HOME%"
if not defined room_home if defined USERPROFILE set "room_home=%USERPROFILE%\.ai-room"
if defined CODEX_THREAD_ID if defined room_home if not exist "%room_home%\state\inbox\%CODEX_THREAD_ID%.jsonl" exit /b 0
"%~2" -B "%~dp0ai_room_codex.py" check
exit /b 0

