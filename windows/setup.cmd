@echo off
setlocal
cd /d "%~dp0.."

echo === IELTS Local setup ===
set "PY="
if defined IELTS_PYTHON set "PY=%IELTS_PYTHON%"
if defined PY if not exist "%PY%" (
  echo IELTS_PYTHON points to a missing file: %IELTS_PYTHON%
  exit /b 1
)
if defined PY goto verify_python
if exist "E:\anaconda3\envs\car\python.exe" set "PY=E:\anaconda3\envs\car\python.exe"
if defined PY goto verify_python
if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
if defined PY goto verify_python

set "BASE_PY="
if defined IELTS_PYTHON (
  if not exist "%IELTS_PYTHON%" (
    echo IELTS_PYTHON points to a missing file: %IELTS_PYTHON%
    exit /b 1
  )
  set "BASE_PY=%IELTS_PYTHON%"
)
if not defined BASE_PY (
  py -3 --version >nul 2>&1
  if not errorlevel 1 set "BASE_PY=py -3"
)
if not defined BASE_PY (
  python --version >nul 2>&1
  if not errorlevel 1 set "BASE_PY=python"
)
if not defined BASE_PY (
  echo.
  echo Python was not found. Install Python 3.11+ or set IELTS_PYTHON:
  echo   set IELTS_PYTHON=E:\anaconda3\envs\car\python.exe
  echo   windows\setup.cmd
  echo.
  exit /b 1
)

echo Creating .venv with %BASE_PY% ...
%BASE_PY% -m venv .venv
if errorlevel 1 (
  echo Failed to create .venv. Check the Python installation.
  exit /b 1
)
set "PY=%~dp0..\.venv\Scripts\python.exe"

:verify_python
"%PY%" -c "import _ctypes, _ssl" >nul 2>&1
if errorlevel 1 goto bad_python

echo Installing pinned dependencies...
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo.
  echo Dependency installation failed. Check your network connection.
  exit /b 1
)

echo Initializing database and built-in demo paper...
"%PY%" run.py --init-only
if errorlevel 1 (
  echo Initialization failed. See the error above.
  exit /b 1
)

echo.
echo Setup complete. Double-click windows\start.cmd or windows\open.cmd to run.
endlocal
exit /b 0

:bad_python
echo.
echo The selected Python cannot load its _ctypes or OpenSSL runtime.
echo Set IELTS_PYTHON to a working python.exe, then rerun windows\setup.cmd.
echo.
exit /b 1
