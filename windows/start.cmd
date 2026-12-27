@echo off
setlocal
cd /d "%~dp0.."

set "PY="
if defined IELTS_PYTHON goto configured_python
if exist "E:\anaconda3\envs\car\python.exe" (
  set "PY=E:\anaconda3\envs\car\python.exe"
  goto validate
)
set "PY=%~dp0..\.venv\Scripts\python.exe"
if exist "%PY%" goto validate

echo.
echo Project .venv Python was not found.
echo Run windows\setup.cmd first, or set IELTS_PYTHON to the real python.exe path.
echo Example: set IELTS_PYTHON=E:\anaconda3\envs\car\python.exe
echo.
pause
exit /b 1

:configured_python
if not exist "%IELTS_PYTHON%" (
  echo IELTS_PYTHON points to a missing file: %IELTS_PYTHON%
  exit /b 1
)
set "PY=%IELTS_PYTHON%"
goto validate

:validate
if defined IELTS_WINDOWLESS goto desktop
"%PY%" -c "import flask, waitress" >nul 2>&1
if errorlevel 1 goto bad_python

:run
"%PY%" run.py %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
endlocal & exit /b %RESULT%

:desktop
for %%P in ("%PY%") do set "PYW=%%~dpPpythonw.exe"
if not exist "%PYW%" (
  echo The selected Python does not include pythonw.exe. Use windows\start.cmd for console mode.
  pause
  exit /b 1
)
start "" "%PYW%" -B "%~dp0desktop.pyw" %*
exit /b %ERRORLEVEL%

:bad_python
echo.
echo The selected Python cannot import Flask and Waitress.
echo Set IELTS_PYTHON to a working python.exe, then run windows\start.cmd again.
echo.
pause
exit /b 1
