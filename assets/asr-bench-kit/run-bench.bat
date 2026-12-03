@echo off
rem Speech-to-text benchmark, fully offline: a fresh venv, wheels from this folder, no downloads.
rem Writes table.md next to this file. Usage: run-bench.bat [path\to\python.exe]
setlocal
cd /d "%~dp0"
rem Nothing may reach for the network: not pip, not the model libraries, not a proxy
rem for the engines' own loopback requests, not the Python launcher installing a runtime.
set "HF_HUB_OFFLINE=1"
set "HF_HUB_DISABLE_TELEMETRY=1"
set "NO_PROXY=127.0.0.1,localhost"
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "PYTHONUTF8=1"

set "PYEXE=%~1"
set "PYARG="
if defined PYEXE goto check
for %%V in (@PYTHONS@) do (
    py -%%V -c "pass" >nul 2>&1
    if not errorlevel 1 (
        set "PYEXE=py"
        set "PYARG=-%%V"
        goto check
    )
)
set "PYEXE=python"

:check
"%PYEXE%" %PYARG% -c "import sys; sys.exit(0 if sys.version_info[:2] in [@PYTHON_TUPLES@] and sys.maxsize > 2**32 else 1)"
if errorlevel 1 goto no_python

echo Creating a fresh environment in .venv
"%PYEXE%" %PYARG% -m venv --clear .venv
if errorlevel 1 goto failed
set "VPY=%CD%\.venv\Scripts\python.exe"

echo Installing the packages from the wheels folder
"%VPY%" -m pip --isolated install --quiet --no-index --no-cache-dir --disable-pip-version-check --find-links wheels -r requirements-core.txt
if errorlevel 1 goto failed
if not exist requirements-faster-whisper.txt goto run
"%VPY%" -m pip --isolated install --quiet --no-index --no-cache-dir --disable-pip-version-check --find-links wheels -r requirements-faster-whisper.txt
if errorlevel 1 goto failed

:run
echo Running the benchmark. The CPU rows take several minutes.
pushd app
"%VPY%" -m src.audio.bench run --profile p1000 --clips assets\asr-bench-clips --out ..\table.md --transcripts ..\transcripts.md
set "RC=%errorlevel%"
popd
if not "%RC%"=="0" goto failed
echo.
echo Done. The table is table.md in this folder.
pause
exit /b 0

:no_python
echo This kit needs 64-bit Python, one of: @PYTHONS@. None was found.
echo If it is installed somewhere else, run:  run-bench.bat "C:\path\to\python.exe"
pause
exit /b 2

:failed
echo.
echo FAILED. The messages above say why.
pause
exit /b 1
