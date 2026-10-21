@echo off
cd /d "%~dp0"
start "" http://127.0.0.1:5099
python app_relatorios.py
pause
