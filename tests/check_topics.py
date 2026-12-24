"""주제가 휙휙 바뀌는 대화를 순서대로 넣고 화면 전환 판단을 채점한다.
기대값: keep = 화면 유지, 그 외 = 제목이나 검색어에 들어가야 하는 말(| 로 여러 개), 앞의 ?는 keep도 허용."""
import asyncio, re, sys, time
from pathlib import Path
sys.path.insert(0, ".")
from app import MODEL, SERVER_EXE, DATA, SOLID, worth_changing
from brain import Brain

TALKS = {}
TALKS['1'] = [
    ("상대", "야 안녕 들리냐", "keep"),
    ("나", "어 들려 오늘 뭐 했어", "keep"),
    ("상대", "나 오늘 유튜브에서 제임스 웹 망원경 영상 봤는데 거울이 금으로 되어 있더라", "웹"),
    ("나", "헐 진짜? 왜 금이야", "keep"),
    ("상대", "적외선을 잘 반사해서 그렇대", "keep"),
    ("상대", "근데 허블이랑 비교하면 크기가 거의 세 배래", "?웹|허블"),
    ("나", "와 미쳤다 ㅋㅋㅋ", "keep"),
    ("나", "아 배고프다 나 어제 마라탕 먹었는데 거기 푸주 들어간 거 개맛있어", "마라탕|푸주"),
    ("상대", "푸주가 뭐야?", "?푸주"),
    ("나", "그 두부 껍질 말린 거 있잖아", "?푸주"),
    ("상대", "아 그거 ㅇㅋㅇㅋ", "keep"),
    ("상대", "맞다 너 이번에 페이커 월즈 결승 봤어? 갈리오 플레이 지렸는데", "페이커|월즈|갈리오"),
    ("나", "봤지 한타 때 도발 들어가는 거 소름 돋았어", "?페이커|월즈|갈리오"),
    ("상대", "잠깐만 나 물 좀 떠올게", "keep"),
    ("나", "어 갔다 와", "keep"),
    ("상대", "왔어. 야 근데 테슬라 사이버 트럭 실제로 본 적 있어? 어제 강남에서 봤거든", "사이버"),
    ("나", "아니 없어 그거 진짜 각지게 생겼잖아", "keep"),
    ("상대", "응 완전 종이접기처럼 생겼어", "keep"),
    ("나", "나 요즘 바이올린 배우는데 스트라디 바리우스라는 게 몇십억 한대", "스트라디"),
    ("상대", "바이올린 하나가? 왜 그렇게 비싸", "keep"),
    ("나", "삼백 년 전에 만든 건데 소리가 다르대", "keep"),
    ("상대", "너 다음 주 토요일에 시간 돼? 여덟 시쯤", "keep"),
    ("나", "어 돼 그때 보자", "keep"),
    ("상대", "그럼 그때 레제로 삼기 같이 보자 렘이 드디어 나온대", "리제로|re|렘"),
]
TALKS['2'] = [  # 프롬프트를 고칠 때 보지 않은 대화
    ("상대", "어 왔네 저녁 먹었어?", "keep"),
    ("나", "대충 먹었어 라면", "keep"),
    ("상대", "야 나 요즘 캠핑 가려고 차 보는데 카라반 끌고 다니는 거 어때", "카라반|캠핑"),
    ("나", "그거 주차할 데가 없어서 힘들다던데", "keep"),
    ("상대", "그치 주차가 문제긴 해", "keep"),
    ("나", "아 근데 어제 뉴스 봤어? 스페이스 엑스 로켓이 다시 내려와서 젓가락으로 잡히는 거", "스페이스|스타십|spacex"),
    ("상대", "그걸 진짜 공중에서 잡는다고?", "keep"),
    ("나", "어 메카질라라고 큰 탑에 팔 달린 거 있어", "메카질라"),
    ("상대", "이야 세상 좋아졌다 진짜", "keep"),
    ("상대", "너 마이크 소리 좀 작은 거 같은데 키워 봐", "keep"),
    ("나", "지금은 어때 잘 들려?", "keep"),
    ("상대", "어 이제 좋다. 나 다음 달에 터키 가는데 카파도키야 열기구 탈까 말까 고민 중이야", "카파도키아|열기구"),
    ("나", "그거 얼마야", "keep"),
    ("상대", "한 이십만 원 넘을 걸", "keep"),
    ("나", "와 비싸네 근데 안 타면 후회할 듯", "keep"),
    ("상대", "너네 회사는 요즘 어때 바빠?", "keep"),
    ("나", "맨날 야근이지 뭐 죽겠다", "keep"),
    ("상대", "힘내라 나는 요즘 집에서 베타 물고기 키우거든 지느러미가 드레스 같아", "베타"),
    ("나", "어항 커야 돼?", "keep"),
    ("상대", "아니 작아도 되는데 두 마리 같이 넣으면 싸워서 죽어", "keep"),
    ("나", "아 맞다 너 귀멸에 칼날 무한성 편 봤냐", "귀멸의 칼날"),
    ("상대", "봤지 아카자 나올 때 작화 미쳤더라", "?아카자|귀멸"),
]
async def main():
    TALK = TALKS[sys.argv[1]]
    DATA.mkdir(exist_ok=True)
    b = Brain(SERVER_EXE, MODEL); t = time.monotonic(); await b.start(DATA / "llama.log"); print("AI 준비", round(time.monotonic() - t, 1), "초")
    current, times, bad = None, [], 0
    for i, (who, text, want) in enumerate(TALK):
        if len(SOLID.findall(text)) < 6:  # 실제 앱도 이런 말은 판단하지 않고 넘긴다
            ok = want == "keep" or want[0] == "?"; bad += not ok; print("O" if ok else "X", "넘김", text); continue
        t = time.monotonic(); r = await b.decide(current, [x[:2] for x in TALK[max(0, i - 12):i]], [(who, text)]); times.append(time.monotonic() - t)
        moved = r["action"] != "keep" and (not current or worth_changing(current, r, 99))
        said = " ".join([r["title"], r["image_query"], r["image_query_en"]]).lower()
        hit = moved and re.search(want.lstrip("?").lower(), said)
        ok = (not moved) if want == "keep" else bool(hit) or (want[0] == "?" and not moved)
        bad += not ok
        print("O" if ok else "X", f"{times[-1]:.2f}s {who}: {text[:34]} → {r['action']}", f"[{r['title']}] {r['image_query']} / {r['image_query_en']} / {r['video_query']} / 위키:{r['wiki']} / {r['prefer']}" if moved else "")
        if moved: current = r["title"]
    print(f"정답 {len(TALK) - bad}/{len(TALK)}, 평균 {sum(times) / len(times):.2f}초, 최대 {max(times):.2f}초")
    await b.close()
asyncio.run(main())
