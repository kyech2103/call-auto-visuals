@echo off
chcp 65001 >nul
title 실행 창 - 닫으면 통화 자료화면이 종료됩니다
cd /d "%~dp0"
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.talk-visuals\venv"
set PYTHONIOENCODING=utf-8
where uv >nul 2>nul || (echo uv가 필요합니다: https://docs.astral.sh/uv/ & pause & exit /b 1)
rem --frozen: uv.lock을 고치지 않는다. 고치면 "직접 고친 파일"로 보여 업데이트가 막힌다
uv sync --frozen --quiet || uv sync --frozen || (echo 설치에 실패했습니다. 위 내용을 확인하세요. & pause & exit /b 1)
rem 업데이트가 이 파일을 바꿔도 괜찮게 한 줄에서 끝낸다
(uv run --no-sync python app.py || pause) & exit /b
