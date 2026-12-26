@echo off
rem Keep this file ASCII only: cmd sometimes splits lines wrongly when a batch file has Korean text.
rem Korean messages live in the messages folder.
chcp 65001 >nul
cd /d "%~dp0"
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.talk-visuals\venv"
set PYTHONIOENCODING=utf-8
where uv >nul 2>nul || (type messages\need-uv.txt & pause & exit /b 1)
uv sync --frozen --quiet || uv sync --frozen || (type messages\install-failed.txt & pause & exit /b 1)
uv run --no-sync python install_local_ai.py
pause
