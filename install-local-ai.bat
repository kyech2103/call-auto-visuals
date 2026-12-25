@echo off
chcp 65001 >nul
title 로컬 AI 설치
cd /d "%~dp0"
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.talk-visuals\venv"
set PYTHONIOENCODING=utf-8
where uv >nul 2>nul || (echo uv가 필요합니다: https://docs.astral.sh/uv/ & pause & exit /b 1)
uv sync --frozen --quiet || uv sync --frozen || (echo 설치에 실패했습니다. 위 내용을 확인하세요. & pause & exit /b 1)
uv run --no-sync python install_local_ai.py
pause
