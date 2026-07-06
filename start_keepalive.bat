@echo off
REM Sobe o keep-alive da sessao SIAA de forma independente (sem console).
REM Registrado como tarefa do Windows (SIAA KeepAlive), roda no logon.
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m src.session_keepalive --interval 180
) else (
    start "" /min ".venv\Scripts\python.exe" -m src.session_keepalive --interval 180
)
