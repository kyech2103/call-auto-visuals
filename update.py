"""새 버전이 나왔는지 GitHub에 묻고, 사용자가 버튼을 누르면 받는다. 묻지 않고 받지는 않는다."""
import asyncio
import logging
import os
import re
import subprocess
import tomllib
from pathlib import Path

import aiohttp

ROOT = Path(__file__).parent
SITE = "https://github.com/kyech2103/call-auto-visuals"
LATEST = "https://api.github.com/repos/kyech2103/call-auto-visuals/releases/latest"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
TAG = re.compile(r"v\d{1,4}\.\d{1,4}\.\d{1,4}")
log = logging.getLogger("update")


def number(version):
    return tuple(int(x) for x in version.removeprefix("v").split("."))


async def check():
    """지금보다 새 정식 버전이 있으면 {"tag", "notes"}, 없거나 확인하지 못했으면 None."""
    try:
        async with aiohttp.ClientSession(headers={"User-Agent": "call-auto-visuals"}, timeout=aiohttp.ClientTimeout(total=8)) as http:
            async with http.get(LATEST) as r:
                if r.status != 200:  # 404는 아직 정식 버전을 낸 적이 없다는 뜻
                    return None
                found = await r.json()
        tag = found["tag_name"]
        if TAG.fullmatch(tag) and number(tag) > number(VERSION):
            return {"tag": tag, "notes": (found.get("body") or "").strip()[:600]}
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError) as e:
        log.info("새 버전을 확인하지 못함: %s", e)
    return None


def install(tag):
    """그 버전을 받는다. 됐으면 "", 안 됐으면 이유. 안 됐을 때는 아무 파일도 바뀌지 않는다."""
    def git(*args):
        # 비밀번호 창을 띄우고 멈춰 있지 않게 한다
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=120, stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if not TAG.fullmatch(tag):
        return "버전 이름이 이상해서 받지 않았습니다."
    if not (ROOT / ".git").exists():
        return f"git으로 받은 폴더가 아니라 자동으로 바꿀 수 없습니다. {SITE}/releases 에서 새로 받으세요."
    try:
        changed = git("status", "--porcelain", "--untracked-files=no")
        if changed.returncode:
            return "git이 이 폴더를 열지 못했습니다: " + changed.stderr.strip()[:200]
        if changed.stdout.strip():
            names = ", ".join(line[3:] for line in changed.stdout.splitlines()[:5])
            return f"직접 고친 파일이 있어서 덮어쓰지 않고 멈췄습니다: {names}"
        got = git("fetch", "--quiet", SITE + ".git", f"refs/tags/{tag}")
        if got.returncode:
            return "새 버전을 내려받지 못했습니다. 인터넷 연결을 확인하세요."
        if git("merge", "--ff-only", "--quiet", "FETCH_HEAD").returncode:
            return "이 폴더의 내용이 원본과 달라서 자동으로 합치지 않았습니다."
    except FileNotFoundError:
        return "git이 설치되어 있지 않습니다."
    except subprocess.TimeoutExpired:
        return "시간이 너무 오래 걸려 멈췄습니다. 잠시 뒤 다시 눌러 주세요."
    return ""
