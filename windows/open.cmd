@echo off
setlocal
cd /d "%~dp0.."
set "IELTS_WINDOWLESS=1"
"%~dp0start.cmd" --port 8787 %*
