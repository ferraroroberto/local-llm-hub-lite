@echo off
chcp 65001 >nul
REM ============================================================================
REM  LOCAL LLM HUB TRAY - tray icon that owns the FastAPI hub lifecycle
REM ----------------------------------------------------------------------------
REM  CANONICAL TEMPLATE (project-scaffolding tray.bat.template), adapted for
REM  this app. Copy to `tray.bat` in a tray-resident app, then replace the four
REM  __PLACEHOLDER__ tokens (marked `=== ADAPT ===`). Everything else is the
REM  orphan-proof reclaim-then-start machinery and is copied verbatim, so a
REM  filled-in copy is byte-identical to every sister tray. Full reasoning:
REM  scaffold docs/windows-tray.md + project-scaffolding#29.
REM
REM  Launch this on login (Startup folder) for an always-on service.
REM
REM  Idempotent:
REM    tray.bat              -> no-op if a Local LLM Hub tray is already running
REM    tray.bat --restart    -> stop the running tray and the hub on :8020, leave
REM                             the model servers running, start a fresh tray
REM
REM  Detection matches the tray process by command line + this project's .venv
REM  path via CIM, then kills its process tree BY PID, minus the model servers
REM  (SPARE_MATCH below). We never blanket-kill pythonw, so sister-app trays
REM  (AppLauncher, PhotoOCR, VoiceTranscriber, ...) and any other unrelated
REM  python processes are untouched.
REM
REM  The full detect -> kill -> reclaim -> start -> verify lifecycle lives in
REM  the repo-local vendored scripts\tray_lifecycle.ps1 (lite fork: zero
REM  external dependencies), shelled to as one script run, NOT in
REM  cmd-side `for /f` output capture or inline `powershell -Command "..."`.
REM  Both cmd shapes have failed under non-interactive nested callers (Git Bash
REM  -> `cmd /c "tray.bat --restart"`, or a finisher skill's Bash tool): detect
REM  output came back empty, nothing was killed, and --restart silently
REM  degraded to a plain start that adopted the stale webapp and reported
REM  success. Delegating once to PowerShell makes behavior identical from any
REM  caller and lets stale git_sha verification fail loudly
REM  (project-scaffolding#54).
REM
REM  --restart is orphan-proof: besides killing the tray subtree, it reclaims
REM  this app's hub port :8020 by its owning PID, regardless of process
REM  parentage. The hub runs in a separate process (`-m src.server`) that can
REM  detach from the tray; a stale one would otherwise survive a subtree kill,
REM  block the fresh hub from binding, and keep serving the old build while the
REM  restart reports success. The reclaim is scoped by CommandLine (not the
REM  process image path): a venv-launched pythonw re-execs the base
REM  interpreter, so .Path can report the shared base python while CommandLine
REM  still carries the .venv path. Matching the image path would miss the real
REM  hub; the CommandLine scope keeps the sweep on THIS repo's children only.
REM  See project-scaffolding#29.
REM
REM  IMPORTANT: the model servers (llama-server :8021, whisper-server :8022, a
REM  Foundry Local worker) are managed by the hub itself and are its children,
REM  so they sit inside the tray's tree. A restart never stops them: SPARE_MATCH
REM  leaves them out of the tree, and only :8020, which this tray definitively
REM  owns, is in the reclaim list below. The fresh hub inherits them.
REM
REM  The helper is started through this repo's src\ps_script.py (vendored from
REM  the scaffold): under AllSigned / Restricted, where `-File` refuses an
REM  unsigned script, it loads the helper as a ScriptBlock; the machine's
REM  execution policy is never set or overridden. It prints which launch it
REM  used, and a helper it cannot run exits non-zero.
REM ============================================================================

setlocal EnableDelayedExpansion
REM  Clear an APP_NAME the caller already carries: the usual restart route is an
REM  agent in a session that inherited the old leaked value (app-launcher#963).
set "APP_NAME="
set "SCRIPT_DIR=%~dp0"
REM  `%~dp0` always ends in a trailing backslash, which is what the path joins
REM  below want -- but NOT what a quoted argument can carry. Windows argv parsing
REM  treats an odd run of backslashes before a closing quote as escaping that
REM  quote, so `-ScriptDir "%SCRIPT_DIR%"` swallows the rest of the command line
REM  and every later switch (-TrayMatch, -Ports, ...) arrives EMPTY -- detect
REM  matches nothing, reclaim reclaims nothing, and --restart silently degrades
REM  to the adopt-the-stale-build start this template exists to prevent
REM  (project-scaffolding#145). Pass the de-slashed copy as the argument.
set "SCRIPT_DIR_ARG=%SCRIPT_DIR:~0,-1%"

cd /d "%SCRIPT_DIR%" || exit /b 1

REM === ADAPT (1/4): short app name, used in messages + the start window title ===
REM  Namespaced, never a bare APP_NAME: setlocal hides a variable from the
REM  calling console but NOT from children, so the whole tray -> service chain
REM  inherits it, and so does every session and app it spawns -- where APP_NAME
REM  is another project's own config key (app-launcher#963).
set "TRAY_APP_NAME=Local LLM Hub"
REM === ADAPT (2/4): the args python is started with to launch the tray ===
set "TRAY_LAUNCH=-m tray"

set "WANT_RESTART="
if /i "%~1"=="--restart" set "WANT_RESTART=1"
if /i "%~1"=="-r"        set "WANT_RESTART=1"

REM === ADAPT (3/4): a regex matching THIS app's tray invocation. Keep it that
REM     specific: a bare word such as `tray` also matches the script launcher.
set "TRAY_MATCH=-m\s+tray"
REM  A command line in the tray's tree that a restart leaves running: a llama.cpp
REM  or whisper.cpp server (matched on the program, never on an argument) or the
REM  Foundry Local worker. \x22 is a double quote.
set "SPARE_MATCH=^(\x22[^\x22]*|[^\x22\s]*)[\\/](llama|whisper)-server(\.exe)?(\x22|\s|$)|\s-m\s+src\.foundry\.worker(\s|$)"
set "PS=C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
set "TRAY_VENV=%SCRIPT_DIR%.venv"
REM  Repo-local vendored copy (lite fork: zero external dependencies).
set "TRAY_PS=%~dp0scripts\tray_lifecycle.ps1"
if not exist "%TRAY_PS%" (
    echo ERROR: missing tray helper "%TRAY_PS%"
    echo        Fix: restore scripts\tray_lifecycle.ps1 from this repo's git history.
    exit /b 1
)

REM === ADAPT (4/4): this tray's exclusively-owned ports as a comma list.
REM     Exclude any mutex-shared port -- :8022 (whisper) and the llama-server
REM     backend ports (8021, 8022) are NOT owned by this tray. ===
REM  The hub port comes from the one resolver (src.host_profile.hub_port, which reads
REM  hub.port from config/models.yaml), so no script repeats the number. An empty answer
REM  stops here: a blank -Ports would reclaim nothing and report a clean restart.
set "HUB_PORT="
for /f "usebackq delims=" %%p in (`"%TRAY_VENV%\Scripts\python.exe" -m src.host_profile`) do set "HUB_PORT=%%p"
if not defined HUB_PORT (
    echo ERROR: could not read the hub port from src.host_profile
    echo        Fix: run .venv\Scripts\python.exe -m src.host_profile and read its error.
    exit /b 1
)
set "OWNED_PORTS=%HUB_PORT%"
REM This app's version endpoint is /admin/api/version, not the default /api/version.
set "VERSION_URL=http://127.0.0.1:%HUB_PORT%/admin/api/version"

REM  The helper's arguments travel as environment variables, never on the
REM  launcher's command line: the helper finds a running tray by matching the
REM  command lines of python.exe processes under this .venv, and would take a
REM  launcher carrying TRAY_LAUNCH for the tray itself. The switch is cleared
REM  first so a value inherited from the caller can never ask for a restart.
set "PSL_ARG_AppName=%TRAY_APP_NAME%"
set "PSL_ARG_ScriptDir=%SCRIPT_DIR_ARG%"
set "PSL_ARG_VenvDir=%TRAY_VENV%"
set "PSL_ARG_TrayMatch=%TRAY_MATCH%"
set "PSL_ARG_Ports=%OWNED_PORTS%"
set "PSL_ARG_TrayLaunch=%TRAY_LAUNCH%"
set "PSL_ARG_VersionUrl=%VERSION_URL%"
set "PSL_ARG_SpareMatch=%SPARE_MATCH%"
set "PSL_SWITCH_Restart="
if defined WANT_RESTART set "PSL_SWITCH_Restart=1"
"%TRAY_VENV%\Scripts\python.exe" -m src.ps_script "%TRAY_PS%" launch
exit /b %ERRORLEVEL%
