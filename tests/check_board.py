"""설명판, 순서도, 비교표가 자료에 맞게 나오는지 본다."""
import asyncio, json, sys, time
sys.path.insert(0, ".")
from app import board_queries, DATA, MODEL, SERVER_EXE
from brain import Brain
from media import Media
CASES = [("트럼프 관세 정책", "관세 때문에 환율이 오른다는 얘기", "explain"), ("전세사기", "전세사기 어떻게 당하는지 수법", "steps"), ("RTX 3080 Ti vs RTX 5090", "그래픽카드 바꿀지 고민", "compare"), ("양자 얽힘", "양자 얽힘이 뭔지", "explain")]
async def main():
    b, m = Brain(SERVER_EXE, MODEL), Media(); await b.start(DATA / "llama.log")
    for title, about, layout in CASES:
        t = time.monotonic(); src, sites = await m.pages(title, about) if layout in ("facts", "compare") else await m.texts(title, *board_queries({"title": title, "about": about, "prefer": layout})); t1 = time.monotonic()
        r = await b.board(title, about, layout, src) if src else None
        print(f"## {title} ({layout}) 검색 {t1 - t:.1f}초 작성 {time.monotonic() - t1:.1f}초 {sites}"); print(json.dumps(r, ensure_ascii=False, indent=0) if r else "없음")
    await b.close(); await m.close()
asyncio.run(main())
