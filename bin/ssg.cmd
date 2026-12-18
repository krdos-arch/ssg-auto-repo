@echo off
rem ssg entry point for cmd/PowerShell. Logic lives in bin\ssg (bash).
rem Git Bash's coreutils (dirname, sed, xargs...) and bash itself must be on PATH,
rem otherwise the script fails with "dirname: command not found". Prepend them here.
set "GIT_BIN=C:\Program Files\Git\bin"
set "GIT_USR=C:\Program Files\Git\usr\bin"
set "PATH=%GIT_BIN%;%GIT_USR%;%PATH%"
"%GIT_USR%\bash.exe" "%~dp0ssg" %*
