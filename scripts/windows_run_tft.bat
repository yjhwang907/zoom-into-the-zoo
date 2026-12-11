@echo off
cd /d "%~dp0\.."
.venv\Scripts\python -m animal20q --tft --camera virtual --debug %*
pause
