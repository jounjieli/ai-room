@echo off
setlocal DisableDelayedExpansion
rem Finds Node for the setup panel's server: the copy the Codex desktop app brought first, then PATH.
rem The App's own comes first: the panel is part of a plugin of that App and runs on what the App brought, not
rem on a Node the owner installed for his own work, which he may change or remove. The App's own is looked for
rem in two places, in this order:
rem   app    OpenAI\Codex\bin\node.exe under LOCALAPPDATA (where the App's installer put it; a Store install has none)
rem   store  app\resources\cua_node\bin\node.exe in the folder of the Store package OpenAI.Codex, as Windows lists
rem          it for this user at this very start (its folder is named after its version: never a path kept from before)
rem   path   the first node.exe on PATH
rem Each one found is asked for its version before it is used: one that is older than Node 18, or does not run
rem (moved, not for this user), is skipped and the next is looked at. Which one runs is passed on as --node-from.
rem NODE_OPTIONS is the owner's, set for his own Node programs: it is cleared here, so this server does not read it.
rem Leaves the plugin folder before starting, so Windows does not keep it locked while the server runs.
rem DisableDelayedExpansion: with it on (a registry setting of cmd), every "!" in these paths would be eaten.
rem No path is set inside a parenthesised block: a ")" in one would end the block.
set "here=%~dp0"
if defined USERPROFILE cd /d "%USERPROFILE%" 2>nul
set "NODE_OPTIONS="
set "node="
set "old="
set "local=%LOCALAPPDATA%"
if not defined local set "local=%USERPROFILE%\AppData\Local"
set "from=app"
set "try=%local%\OpenAI\Codex\bin\node.exe"
call :probe "the one in the Codex app folder"
if defined node goto run
set "from=store"
rem DCROOM_PANEL_TEST_STORE (the tests' own): that folder stands for the package's, and Windows is not asked.
if defined DCROOM_PANEL_TEST_STORE goto stand
set "reg=%SystemRoot%\System32\reg.exe"
if not exist "%reg%" for %%C in ("%ComSpec%") do set "reg=%%~dpCreg.exe"
if not exist "%reg%" goto path
for /f "delims=" %%K in ('^""%reg%" query "HKCU\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages" /f "OpenAI.Codex_" /k 2^>nul^"') do call :package "%%K"
goto stored
:stand
set "try=%DCROOM_PANEL_TEST_STORE%\app\resources\cua_node\bin\node.exe"
call :probe "the one in the Codex app package"
:stored
if defined node goto run
:path
set "from=path"
set "try="
for %%N in (node.exe) do set "try=%%~$PATH:N"
call :probe "the one on PATH"
if defined node goto run
if defined old echo dcroom-setup: node.exe is older than Node 18 or does not run: %old%. There is no other 1>&2
if not defined old echo dcroom-setup: no Node in the Codex app folder, none in the Codex app package and none on PATH 1>&2
exit /b 9009
:run
"%node%" "%here%server.mjs" --node-from=%from%
exit /b %errorlevel%

:package
rem The argument: a line reg.exe printed. Only a key's own line is looked at; its PackageRootFolder is the package's folder.
if defined node goto :eof
set "key=%~1"
if /i not "%key:~0,5%"=="HKEY_" goto :eof
set "root="
for /f "tokens=2,*" %%A in ('^""%reg%" query "%key%" /v PackageRootFolder 2^>nul^"') do if /i "%%A"=="REG_SZ" set "root=%%B"
if not defined root goto :eof
set "try=%root%\app\resources\cua_node\bin\node.exe"
call :probe "the one in the Codex app package"
goto :eof

:probe
rem The variable try: a node.exe to look at; the argument: what it is called when it cannot be used. Sets the variable node when it can.
if not defined try goto :eof
if not exist "%try%" goto :eof
"%try%" -e "process.exit(+process.versions.node.split('.')[0]>=18?0:1)" >nul 2>nul
if errorlevel 1 goto unfit
set "node=%try%"
goto :eof
:unfit
if not defined old goto first
set "old=%old% and %~1"
goto :eof
:first
set "old=%~1"
goto :eof
