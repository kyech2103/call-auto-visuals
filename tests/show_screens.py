"""AI 없이 화면만 본다. 켜고 http://127.0.0.1:8795/?n=0 부터 ?n=6 까지 열면 화면 종류별로 진짜 사진과 함께 나온다."""
import asyncio, json, sys
from pathlib import Path
sys.path.insert(0, ".")
from aiohttp import web
from media import Media
SCREENS = [
 dict(title="엔더 드래곤", ko="마인크래프트 엔더 드래곤", en="Minecraft Ender Dragon", video="마인크래프트 엔더 드래곤 공략", prefer="video", chips=[dict(name="출시", text="2011년"), dict(name="만든 곳", text="모장"), dict(name="기기", text="PC, 모바일, 콘솔")], summary="마인크래프트의 마지막 보스입니다. 엔드라는 세계에서 싸우며, 이기면 게임의 끝 장면이 나옵니다."),
 dict(title="파인애플 피자", ko="파인애플 피자", en="Hawaiian pizza", video="파인애플 피자", prefer="image", summary="파인애플을 올린 피자로 하와이안 피자라고도 합니다. 1962년 캐나다의 한 식당에서 처음 만들었습니다."),
 dict(title="청약 가점제", ko="주택 청약 가점표", en="", video="청약 가점제 쉽게 설명", prefer="explain", summary="새 아파트를 분양할 때 점수가 높은 사람부터 뽑는 제도입니다. 84점이 만점입니다.",
      board=dict(items=[dict(name="무주택 기간", text="집 없이 지낸 기간이 길수록 높습니다. 최대 32점"), dict(name="부양가족 수", text="함께 사는 가족이 많을수록 높습니다. 최대 35점"), dict(name="통장 기간", text="청약 통장을 오래 가질수록 높습니다. 최대 17점")])),
 dict(title="보이스피싱", ko="보이스피싱 수법", en="", video="보이스피싱 수법 설명", prefer="steps", summary="전화로 기관이나 가족인 척 속여 돈이나 개인정보를 빼내는 사기입니다.",
      board=dict(items=[dict(name="접근", text="검찰, 은행, 가족을 사칭해 전화하거나 문자를 보냅니다"), dict(name="겁주기", text="계좌가 범죄에 쓰였다며 급하게 만듭니다"), dict(name="앱 설치", text="원격 조종 앱을 깔게 해 휴대폰을 장악합니다"), dict(name="송금", text="안전 계좌라며 돈을 보내게 합니다")])),
 dict(title="아이폰 vs 갤럭시", ko="아이폰 갤럭시 비교", en="iPhone vs Galaxy", video="아이폰 갤럭시 비교", prefer="compare", summary="아이폰은 애플 기기끼리 잘 이어지고, 갤럭시는 기종과 설정의 폭이 넓습니다.",
      board=dict(a="아이폰", b="갤럭시", items=[dict(name="운영체제", a="iOS", b="안드로이드"), dict(name="강점", a="애플 기기 연동", b="자유로운 설정"), dict(name="종류", a="고가 위주", b="저가부터 고가까지")])),
 dict(title="맥 스튜디오 M5 Max", ko="맥 스튜디오 M5", en="Mac Studio M5 Max", video="맥 스튜디오 M5 리뷰", prefer="facts", summary="애플이 만든 전문가용 소형 데스크톱입니다.",
      board=dict(items=[dict(name="가격", text="429만 원부터"), dict(name="칩", text="M5 Max, 최대 M5 Ultra"), dict(name="메모리", text="36GB부터 최대 512GB"), dict(name="저장공간", text="512GB부터"), dict(name="GPU", text="32코어부터")])),
 dict(title="밴쿠버", ko="캐나다 밴쿠버 풍경", en="Vancouver Canada", video="밴쿠버 여행", prefer="map", summary="캐나다 서쪽 끝, 바다와 산 사이에 있는 큰 도시입니다. 미국 국경에서 가깝습니다."),
]
async def main():
    media = Media()
    async def page(r): return web.FileResponse("web/index.html")
    async def img(r):
        kind, data = media.cache[r.match_info["k"]]; return web.Response(body=data, content_type=kind)
    async def ws(r):
        s = web.WebSocketResponse(); await s.prepare(r); n = int(r.query.get("n", 0))
        c = SCREENS[n]; who = {k: dict(level=.02, enabled=True, error=None, name="", device=None) for k in ("me", "others")}
        await s.send_json(dict(type="status", ai=dict(name="local", ready=True, error="", usage=None), paused=False, sources=who))
        if n < len(SCREENS):
            plan = {"action": "search", "title": c["title"], "image_query": c["ko"], "image_query_en": c["en"]}
            async def ready(p): got[:] = p
            got = []; _, urls = await media.look_up(plan); _, videos = await asyncio.gather(media.images(urls, ready), media.videos(c["video"], [c["title"], c["en"]]))
            card = dict(id=n + 1, title=c["title"], prefer=c["prefer"], wiki="", images=got, videos=videos, chips=c.get("chips", []), summary=dict(text=c["summary"], sites=["namu.wiki", "ko.wikipedia.org"]),
                        board=dict(c["board"], layout=c["prefer"]) if "board" in c else None)
            past = [dict(id=i + 1, title=x["title"]) for i, x in enumerate(SCREENS) if i != n] + [dict(id=n + 1, title=c["title"])]
            await s.send_json(dict(type="card", card=card, history=past))
        async for _ in s: pass
        return s
    app = web.Application(); app.add_routes([web.get("/", page), web.get("/ws", ws), web.get("/img/{k}", img)])
    run = web.AppRunner(app); await run.setup(); await web.TCPSite(run, "127.0.0.1", 8795).start(); print("ready", flush=True); await asyncio.Event().wait()
asyncio.run(main())
