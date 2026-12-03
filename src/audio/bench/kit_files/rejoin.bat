@echo off
rem Rebuild the benchmark from the text parts beside this file, with stock Windows only.
rem Usage: rejoin.bat [-Skip component,component]
setlocal
set "REJOIN_ROOT=%~dp0"
rem A PowerShell 7 parent hands down a module path Windows PowerShell 5.1 cannot use.
set "PSModulePath="
rem The script is read as text, so no execution policy has to be changed or overridden.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "& ([scriptblock]::Create([IO.File]::ReadAllText($env:REJOIN_ROOT + 'rejoin.ps1'))) %*"
set "RC=%errorlevel%"
pause
exit /b %RC%
