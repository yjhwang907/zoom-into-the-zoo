@echo off
cd /d "%~dp0\.."
.venv\Scripts\python -m animal20q --camera usb --debug %*
pause
