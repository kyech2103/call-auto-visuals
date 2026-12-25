@echo off
chcp 65001 >nul
title 실행 창 - 닫으면 디코 자료화면이 종료됩니다
cd /d "%~dp0"
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.talk-visuals\venv"
set PYTHONIOENCODING=utf-8
where uv >nul 2>nul || (echo uv가 필요합니다: https://docs.astral.sh/uv/ & pause & exit /b 1)
uv sync --quiet || uv sync || (echo 설치에 실패했습니다. 위 내용을 확인하세요. & pause & exit /b 1)
uv run --no-sync python app.py || pause
