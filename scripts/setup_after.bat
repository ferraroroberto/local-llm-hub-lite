@echo off
REM  This app's after-install step, called by setup.bat (project-scaffolding
REM  docs/installer.md). The banner is for a plain run only: a migration has
REM  already started the app, and a -Json report must stay the whole of stdout.
for %%A in (%*) do for %%S in (-MigrateFrom --migrate-from -Json --json) do if /i "%%~A"=="%%S" exit /b 0
echo.
echo Next steps (docs\install.md):
echo   .venv\Scripts\python.exe -m src.install --fix   download llama.cpp, whisper.cpp and the model weights
echo   tray.bat                                        start the tray and the hub
exit /b 0
