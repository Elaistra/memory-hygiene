@echo off
setlocal DisableDelayedExpansion
if "%~1"=="" goto usage
if not exist "%~dp0memory_lint.cmd" goto missing
if not exist "%~dp0memory_lint.py" goto missing

rem Defer both expansions until CALL parses the command to keep literal file names.
call "%%~dp0memory_lint.cmd" %%*
set "result=%errorlevel%"
goto finish

:missing
echo Keep both launchers next to memory_lint.py or create a shortcut instead.
set "result=2"
goto finish

:usage
echo Drag a note or folder onto memory_lint_drop.cmd.
set "result=2"

:finish
echo(
echo Exit code %result%
pause
exit /b %result%
