"""화면에 뜰 사진과 영상을 주제별로 모아 그림 한 장으로 만든다. 눈으로 맞는지 채점하려는 것. 사용법: check_look.py 저장할폴더"""
import asyncio, json, sys, time
from pathlib import Path
sys.path.insert(0, ".")
import av, io
import numpy as np
from media import Media
# 제목, 사진 검색어, 영어, 영상 검색어, 방식. 앞의 12개는 실제 통화에서 나온 주제와 그때 AI가 만든 검색어 모양
CASES = [
 ("듀오링고", "듀오링고 앱 화면", "Duolingo app", "듀오링고 사용법", "image"),
 ("전열교환기", "아파트 전열교환기", "energy recovery ventilator", "전열교환기 원리", "explain"),
 ("엔더 드래곤", "마인크래프트 엔더 드래곤", "Minecraft Ender Dragon", "마인크래프트 엔더 드래곤 잡기", "video"),
 ("RTX 3080 Ti", "RTX 3080 Ti 그래픽카드", "RTX 3080 Ti", "RTX 3080 Ti 리뷰", "image"),
 ("파인애플 피자", "파인애플 피자 하와이안", "Hawaiian pizza", "파인애플 피자", "image"),
 ("푸틴", "캐나다 음식 푸틴", "poutine", "캐나다 푸틴 음식", "image"),
 ("나나이모 바", "나나이모 바 디저트", "Nanaimo bar", "나나이모 바 만들기", "image"),
 ("이슬톡톡", "이슬톡톡 캔", "Isul TokTok", "이슬톡톡 리뷰", "image"),
 ("6.25 전쟁", "6.25 전쟁 사진", "Korean War", "6.25 전쟁 설명", "explain"),
 ("제롬 파월", "제롬 파월 연준 의장", "Jerome Powell", "제롬 파월 금리", "image"),
 ("트럼프 관세", "트럼프 관세 정책", "Trump tariffs", "트럼프 관세 쉽게 설명", "explain"),
 ("절대음감", "절대음감 피아노", "perfect pitch", "절대음감 테스트", "explain"),
 ("자바 버전", "자바 버전 설정", "Java version settings", "마인크래프트 자바 버전 변경", "steps"),
 ("보이스피싱", "보이스피싱 수법", "voice phishing scam", "보이스피싱 수법 설명", "steps"),
 ("청약 가점제", "주택 청약 가점표", "Korea housing subscription points", "청약 가점제 쉽게 설명", "explain"),
 ("아이폰 vs 갤럭시", "아이폰 갤럭시 비교", "iPhone vs Galaxy", "아이폰 갤럭시 비교", "compare"),
]
W, H = 240, 170
def cell(data):
    f = next(av.open(io.BytesIO(data)).decode(video=0)); k = min(W / f.width, H / f.height)
    a = f.reformat(max(2, int(f.width * k)), max(2, int(f.height * k)), "rgb24").to_ndarray(); out = np.full((H, W, 3), 40, np.uint8)
    out[:a.shape[0], :a.shape[1]] = a; return out
def save(path, a):
    a = np.ascontiguousarray(a[: a.shape[0] // 2 * 2, : a.shape[1] // 2 * 2]); box = av.open(str(path), "w", format="image2"); s = box.add_stream("mjpeg", rate=1)
    s.width, s.height, s.pix_fmt = a.shape[1], a.shape[0], "yuvj420p"; s.options = {"qscale": "4"}
    f = av.VideoFrame.from_ndarray(a, "rgb24")
    for p in [*s.encode(f), *s.encode()]: box.mux(p)
    box.close()
async def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); m = Media(); firsts, rows = [], []
    for title, ko, en, video, prefer in CASES:
        t = time.monotonic(); first = []; plan = {"action": "switch", "title": title, "image_query": ko, "image_query_en": en, "video_query": video, "wiki": title, "prefer": prefer, "about": title}
        async def ready(p):
            if not first: first.append(time.monotonic() - t)
        async def pics():
            found = await m.look_up(plan)
            return await m.images(found[1], ready) if found else []
        got, videos = await asyncio.gather(pics(), m.videos(video, [title, en]))
        cells = [cell(m.cache[p.split("/")[-1]][1]) for p in got] + [np.zeros((H, W, 3), np.uint8)] * (8 - len(got)); rows.append(np.hstack(cells[:8]))
        firsts.append(first[0] if first else 99)
        print(f"{len(rows)}. {title}: {len(got)}장, 첫 사진 {firsts[-1]:.1f}초 | 영상 " + " / ".join(v["title"][:38] for v in videos[:3]), flush=True)
    for i in range(0, len(rows), 8): save(out / f"look{i // 8 + 1}.jpg", np.vstack(rows[i:i + 8]))
    print(f"첫 사진까지 평균 {sum(firsts) / len(firsts):.1f}초"); await m.close()
if __name__ == "__main__": asyncio.run(main())
