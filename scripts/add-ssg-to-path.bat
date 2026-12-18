@echo off
rem Register ssg (bin folder) in the Windows user PATH. Does nothing if already registered.
set "BIN=%~dp0..\bin"
for %%I in ("%BIN%") do set "BIN=%%~fI"
set "UP="
for /f "tokens=2,*" %%A in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "UP=%%B"
echo %UP%| find /i "ssg-auto-repo" >nul && (echo Already registered. & goto :end)
if defined UP (set "NEW=%UP%;%BIN%") else (set "NEW=%BIN%")
reg add "HKCU\Environment" /v Path /t REG_EXPAND_SZ /d "%NEW%" /f
echo Done. Open a NEW cmd window and run: ssg help
:end
pause
