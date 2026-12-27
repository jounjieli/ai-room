@echo off
rem Discord AI room plugin hook. The same file is in both plugins.
rem   hook.cmd claude wait ^| claude check ^| codex wait SECONDS ^| codex check ^| codex interrupt
rem Does nothing until setup has written python.txt in the shared folder (and plugins.json, which
rem plugin_life.py looks at). config.json is not looked at here: a hook that cancels a wait must
rem still run while it is missing for a moment.
rem python.txt is ASCII (setup writes the short form of a path with other letters):
rem cmd reads it in the console code page. python\<tag>\python.exe is our own Python in the shared
rem folder, whose path has no short form: the folder comes from the environment (any letters).
setlocal
rem plugin_life.py does not remove a plugin, or the other side, from inside a hook.
set "AI_ROOM_HOOK=1"
set "room=%AI_ROOM_HOME%"
if not defined room set "room=%USERPROFILE%\.ai-room"
rem findstr is Windows' own, named by its place: a findstr earlier on PATH (another program's, or a
rem script by that name in the folder a hook starts in) is never run. Without SystemRoot, by its name as before.
set "find=%SystemRoot%\System32\findstr.exe"
if not exist "%find%" set "find=findstr"
rem Seen: the time of this file says that some hook of this side's plugin ran then, and its
rem text which one. Nothing more: it does not say that every hook of the plugin is trusted
rem (Codex stops running them after an update until they are trusted again), and no program
rem decides anything by it. The Codex setup guide has the conversation look at its time at
rem step 1; the last tidy of a removal deletes it. Only while
rem this side is set up (plugins.json lists the side as an entry of its own): a hook of a side removed, or never
rem set up, writes nothing, so the last tidy of a removal stays done. The other side's stays.
if exist "%room%\state\" ("%find%" /r /c:"\"%~1\": *{" "%room%\plugins.json" >nul 2>nul && (echo %~2>"%room%\state\hook-seen-%~1.txt") 2>nul)
if not exist "%room%\python.txt" exit /b 0
set "py="
set /p py=<"%room%\python.txt"
if not defined py exit /b 0
if /i "%py:~0,7%"=="python\" set "py=%room%\%py%"
if not exist "%py%" goto python_missing
if /i "%~1|%~2"=="claude|wait" goto claude_wait
if /i "%~1|%~2"=="claude|check" goto claude_check
if /i "%~1|%~2"=="codex|wait" goto codex_wait
if /i "%~1|%~2"=="codex|check" goto codex_check
if /i "%~1|%~2"=="codex|interrupt" goto codex_interrupt
exit /b 0

:python_missing
rem python.txt names a Python that is not there (moved or deleted): the hook stays silent in the
rem conversation and says so in state\python-missing.txt for the setup panel and status, which read
rem python.txt themselves (the note holds only the side that saw it). Setup takes it once python.txt
rem names a Python checked again; the last removal takes it with the rest. Only while this side is
rem set up, as hook-seen above (plugins.json lists the side as an entry of its own): a hook of a
rem side removed (python.txt may still wait for a program then) writes nothing.
if exist "%room%\state\" ("%find%" /r /c:"\"%~1\": *{" "%room%\plugins.json" >nul 2>nul && (echo %~1>"%room%\state\python-missing.txt") 2>nul)
exit /b 0

:claude_wait
rem exit code 2 with a line on stderr wakes the conversation. ONE LINE: see the bottom
"%py%" -I -B "%~dp0plugin_life.py" run --side claude ai_room.py wait --side claude & exit
rem spacer 15

:claude_check
if not exist "%room%\ai_room_check.py" exit /b 0
"%py%" -I -S -B "%room%\ai_room_check.py" & exit 0


:codex_wait
"%py%" -I -B "%~dp0plugin_life.py" run --side codex ai_room_codex.py wait --lifetime "%~3" & exit 0


:codex_interrupt
"%py%" -I -B "%~dp0plugin_life.py" run --side codex ai_room_codex.py interrupt & exit 0


:codex_check
rem Use the desktop thread environment only to skip an empty inbox.
rem Python still checks the hook event, the registered session and the inbox.
if defined CODEX_THREAD_ID if not exist "%room%\state\inbox\%CODEX_THREAD_ID%.jsonl" exit /b 0
if not exist "%room%\ai_room_codex.py" exit /b 0
rem Through plugin_life like the other verbs: a Codex program that cannot use the core there now
rem (the other side swapped it while this side waits for an update) is not run.
"%py%" -I -B "%~dp0plugin_life.py" run --side codex ai_room_codex.py check & exit 0

rem ONE LINE. While a program runs, cmd keeps only the line it is on. When the program ends it opens
rem this file again and reads on at the byte it had reached. A wait lasts for days, and an update may
rem replace this file meanwhile (a plugin installed from a folder runs it from that folder): cmd then
rem read some other line, the exit code 2 was lost and the message never woke the conversation
rem (12-28: a longer file came in under the waits of 2.0.2). With the exit on the same line nothing is
rem read again, whatever happened to the file: changed, deleted or moved. exit and not exit /b, which
rem looks for the file once more. Each hook has a cmd of its own (hooks.json), so ending it is safe.
rem A hook of 2.1.1 that is running then still reads on. Each of the five lines above that run a
rem program starts at the byte it had there (the spacer and the empty lines are for that), so what
rem such a hook finds is the rest of the line: exit.
rem tests/test_hook_swapped.py holds both.
