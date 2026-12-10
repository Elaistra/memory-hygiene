@echo off
setlocal DisableDelayedExpansion
if defined MEMORY_LINT_PYTHON goto configured
where py >nul 2>nul
if errorlevel 1 goto check_python
py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if errorlevel 1 goto check_python
py -3 "%~dp0memory_lint.py" %*
exit /b %errorlevel%

:check_python
where python >nul 2>nul
if errorlevel 1 goto missing
python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if errorlevel 1 goto missing
python "%~dp0memory_lint.py" %*
exit /b %errorlevel%

:configured
"%MEMORY_LINT_PYTHON%" "%~dp0memory_lint.py" %*
if errorlevel 9009 exit /b 2
exit /b %errorlevel%

:missing
echo Install Python 3.10+ on PATH or set MEMORY_LINT_PYTHON to its executable. 1>&2
exit /b 2
