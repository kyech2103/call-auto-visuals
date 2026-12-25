"""새 버전 확인과 받기를 임시 저장소와 가짜 GitHub로 시험한다. 진짜 폴더와 GitHub는 건드리지 않는다."""
import asyncio, os, stat, shutil, subprocess, sys, tempfile; sys.path.insert(0, ".")
from pathlib import Path
from aiohttp import web
import update

assert f'name = "call-auto-visuals"\nversion = "{update.VERSION}"' in Path("uv.lock").read_text("utf-8")  # 버전을 올리고 uv lock을 빼먹지 않았는지
assert update.number("v0.10.0") > update.number("0.9.9")

async def ask(status, body):
    async def answer(r): return web.json_response(body, status=status) if body is not None else web.Response(text="<html>", status=status)
    app = web.Application(); app.router.add_get("/", answer); run = web.AppRunner(app); await run.setup(); site = web.TCPSite(run, "127.0.0.1", 0); await site.start()
    update.LATEST = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/"
    try: return await update.check()
    finally: await run.cleanup()
def check(status, body): return asyncio.run(ask(status, body))
assert check(200, {"tag_name": "v99.0.0", "body": "좋아짐"}) == {"tag": "v99.0.0", "notes": "좋아짐"}
assert check(200, {"tag_name": "v" + update.VERSION, "body": ""}) is None and check(200, {"tag_name": "v0.0.1"}) is None
assert check(404, {"message": "Not Found"}) is None and check(403, {}) is None and check(200, None) is None and check(200, []) is None
assert check(200, {"tag_name": "--upload-pack=x"}) is None and check(200, {"tag_name": None}) is None
update.LATEST = "http://127.0.0.1:9/"; assert asyncio.run(update.check()) is None  # 인터넷이 끊겨도 프로그램은 켜진다
print("새 버전 확인 시험 통과")

box = Path(tempfile.mkdtemp()); origin = box / "origin.git"; mine = box / "내 폴더"
def git(where, *a): return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()
def commit(text, tag):
    (origin / "a.txt").write_text(text, "utf-8"); git(origin, "add", "."); git(origin, "commit", "-qm", tag); git(origin, "tag", tag)
try:
    origin.mkdir(); git(origin, "init", "-q"); commit("하나", "v1.0.0")
    subprocess.run(["git", "clone", "-q", str(origin), str(mine)], check=True); update.ROOT, update.SITE = mine, str(box / "origin")
    commit("둘", "v1.1.0"); (origin / "a.txt").write_text("아직 정식 버전이 아님", "utf-8"); git(origin, "commit", "-qam", "작업 중")
    a = mine / "a.txt"
    a.write_text("내가 고침", "utf-8"); assert "a.txt" in update.install("v1.1.0") and a.read_text("utf-8") == "내가 고침"  # 고친 파일은 그대로
    git(mine, "checkout", "-q", "a.txt"); (mine / "메모.txt").write_text("내 메모", "utf-8")
    assert "내려받지" in update.install("v9.9.9") and "이상해서" in update.install("--help") and a.read_text("utf-8") == "하나"
    assert update.install("v1.1.0") == "" and a.read_text("utf-8") == "둘"  # 정식 버전까지만 받고 작업 중인 것은 받지 않는다
    assert (mine / "메모.txt").read_text("utf-8") == "내 메모" and git(mine, "status", "--porcelain", "-uno") == ""
    commit("셋", "v1.2.0"); (mine / "b.txt").write_text("x", "utf-8"); git(mine, "add", "b.txt"); git(mine, "commit", "-qm", "내 커밋")
    assert "합치지" in update.install("v1.2.0") and a.read_text("utf-8") == "둘"
    update.ROOT = box / "압축"; update.ROOT.mkdir(); assert "releases" in update.install("v1.2.0")  # ZIP으로 받은 사람
finally:
    def force(f, path, _): os.chmod(path, stat.S_IWRITE); f(path)  # git이 만든 읽기 전용 파일
    shutil.rmtree(box, onexc=force)
print("업데이트 받기 시험 통과")
