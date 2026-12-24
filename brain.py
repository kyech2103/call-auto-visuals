"""대화를 읽고 '지금 화면에 무엇을 띄울지' 결정한다 (로컬 llama.cpp, 토큰 비용 0원)."""
import asyncio
import json
import re
import subprocess
from pathlib import Path

import aiohttp

SYSTEM = """너는 친구들의 음성 통화를 듣고, 그 얘기를 모르는 사람도 따라오도록 화면에 띄울 자료를 고르는 도우미다.
대화는 여러 명이 겹쳐 말한 음성 인식 결과라 엉뚱한 단어와 끊긴 문장이 많다. 고유명사는 비슷한 소리로 잘못 적히니, 들린 대로 옮기지 말고 앞뒤 내용에 맞는 실제 이름으로 고쳐라.

매번 [현재 화면 주제]와 [대화]를 받는다. >> 표시된 줄이 방금 나온 말이다. 순서대로 답한다.
1. about: 지금 무슨 얘기를 하는지 짧게.
2. kind: 방금 말의 중심 대상이 무엇인지.
- "specific": 이름이 있는 것(작품, 게임, 인물, 제품, 앱, 브랜드, 장소, 음식 이름, 생물 종, 사건)이나, 모르는 사람이 있을 만한 낯선 물건과 개념.
- "common": 누구나 아는 흔한 것(날씨, 물, 집, 옷, 운동, 저녁밥)이나 감정, 행동.
- "unclear": 말이 안 되거나 무엇을 가리키는지 확실하지 않다. 실제로 있는 것인지 자신이 없으면 이것을 고른다.
- "none": 맞장구, 웃음, 노래, 인사, 안부, 마이크 얘기, 일정 잡기, 서로 놀리는 말.
3. focus: 그 대상이 대화에서 차지하는 자리.
- "main": 그것에 대해 설명하거나, 묻거나, 의견을 나눈다. 새 얘깃거리로 꺼낸 것도 main.
- "passing": 농담, 비유, 비교 예시, 목록 중 하나, 다른 얘기를 하다가 한 번 나온 이름. 단어가 나왔다는 이유만으로 main이 되지는 않는다.
4. action:
- "switch": 대화가 다른 대상으로 넘어갔다. 새 대상을 설명하거나, 묻거나, 의견을 나누면 바로 전환한다.
- "refine": 큰 주제는 같지만, 눈으로 보면 이해가 쉬운 다른 구체적 대상(부품, 인물, 장소, 작품, 장면)으로 초점이 옮겨졌다.
- "keep": 같은 얘기를 계속하거나, 비유나 지나가는 언급이거나, kind가 unclear나 none이거나, focus가 passing이다. 확신이 없으면 keep.

switch나 refine이면 나머지도 채운다. keep이면 빈 문자열로 둔다.
- title: 화면 제목. 사람들이 부르는 정확한 이름. 20자 이내. 추상어(생각, 이야기, 문제) 금지.
- image_query: 한국어 이미지 검색어. 그 자체로 뜻이 통하게 핵심 대상 이름을 꼭 넣고, 동명이인이나 다른 뜻과 헷갈리면 분야를 덧붙인다(예: "애플 비전 프로 착용", "사과 품종 부사"). 2~5단어.
- image_query_en: 같은 뜻의 영어 검색어.
- video_query: 이 대상을 처음 보는 사람에게 보여줄 유튜브 검색어. 한국어.
- wiki: 한국어 위키백과 문서 제목으로 있을 법한 이름. 없으면 빈 문자열.
- prefer: 모르는 사람이 가장 빨리 이해할 방식.
  - "image": 생김새를 보면 되는 것(물건, 음식, 동물, 풍경, 인물).
  - "video": 움직임을 봐야 하는 것(게임 플레이, 공연, 스포츠, 애니).
  - "explain": 사진으로는 뜻이 안 통하는 것(제도, 경제, 법, 용어, 이론, 사건, 논란).
  - "steps": "어떻게 당해?", "순서가 어떻게 돼?", "어떻게 만들어?"처럼 과정, 수법, 작동 원리, 만드는 법을 궁금해할 때.
  - "compare": 두 대상을 놓고 차이를 따지는 중. title은 "A vs B" 꼴로 쓴다.
  - "map": 위치, 거리, 가는 길을 얘기하는 중. title은 장소 이름."""

# 영어 이름을 먼저 떠올리게 하면 잘못 들린 한국어 이름을 제목에 그대로 베끼는 일이 준다
FIELDS = ["image_query_en", "title", "image_query", "video_query", "wiki"]
SCHEMA = {
    "type": "object",
    "properties": {
        "about": {"type": "string", "maxLength": 40},
        "kind": {"type": "string", "enum": ["specific", "common", "unclear", "none"]},
        "focus": {"type": "string", "enum": ["main", "passing"]},
        "action": {"type": "string", "enum": ["switch", "refine", "keep"]},
        **{f: {"type": "string", "maxLength": 60} for f in FIELDS},
        "prefer": {"type": "string", "enum": ["image", "video", "explain", "steps", "compare", "map"]},
    },
    "required": ["about", "kind", "focus", "action", *FIELDS, "prefer"],
}


def _answer(about, kind, action, title="", ko="", en="", video="", wiki="", prefer="image", focus="main"):
    return json.dumps(
        {"about": about, "kind": kind, "focus": focus, "action": action, "image_query_en": en, "title": title, "image_query": ko,
         "video_query": video, "wiki": wiki, "prefer": prefer},
        ensure_ascii=False,
    )


def _ask(current, older, new):
    lines = [f"   {who}: {text}" for who, text in older] + [f">> {who}: {text}" for who, text in new]
    return f"[현재 화면 주제] {current or '없음'}\n[대화]\n" + "\n".join(lines)


# 앞부분이 늘 같으므로 llama.cpp 프롬프트 캐시에 남아 매번 다시 계산하지 않는다
SHOTS = [
    (_ask(None, [], [("상대", "야 들려? 마이크 왜 이래"), ("나", "어 들려 들려 ㅋㅋ")]), _answer("마이크 확인", "none", "keep")),
    (
        _ask(None, [("나", "어 들려")], [("상대", "나 어제 다큐 봤는데 심해에 사는 초롱 아기 진짜 징그럽게 생겼더라")]),
        _answer("심해어 초롱아귀 생김새", "specific", "switch", "초롱아귀", "초롱아귀 심해어", "anglerfish deep sea", "심해 초롱아귀 영상", "초롱아귀", "video"),
    ),
    (_ask(None, [("나", "어 들려")], [("상대", "저녁은?"), ("나", "그냥 김밥 하나 사 먹었지 뭐")]), _answer("저녁 먹었는지 안부", "common", "keep", focus="passing")),
    (
        _ask("초롱아귀", [("상대", "심해에 사는 초롱아귀 징그럽더라")], [("나", "와 근데 그거 불은 왜 켜는 거야"), ("상대", "먹이 유인하려고")]),
        _answer("초롱아귀가 불을 켜는 이유", "specific", "keep"),
    ),
    (_ask("초롱아귀", [("상대", "먹이 유인하려고")], [("상대", "아 나 물 좀 마시고 올게 목말라")]), _answer("물 마시러 감", "common", "keep")),
    (
        _ask("초롱아귀", [("상대", "먹이 유인하려고 켜는 거래")], [("나", "아 맞다 너 이번에 일본 가서 하코네 간다며, 거기 온천 어때")]),
        _answer("하코네 온천 여행", "specific", "switch", "하코네 온천", "하코네 온천 풍경", "Hakone onsen", "하코네 온천 여행", "하코네정", "image"),
    ),
    (
        _ask("하코네 온천", [("나", "하코네 온천 어때")], [("상대", "좋아 근데 거기서 검은 달걀 파는 거 알아? 유황에 삶은 거")]),
        _answer("하코네 명물 검은 달걀", "specific", "refine", "하코네 검은 달걀", "하코네 오와쿠다니 검은 달걀", "Owakudani black eggs", "오와쿠다니 검은 달걀", "오와쿠다니", "image"),
    ),
    (_ask("하코네 검은 달걀", [("상대", "유황에 삶은 달걀이래")], [("상대", "아니 그 표실 가지고 랜디 그거 했잖아 저번에")]), _answer("알아듣기 어려움", "unclear", "keep")),
    (
        _ask("하코네 검은 달걀", [("상대", "유황에 삶은 달걀이래")], [("상대", "요즘 자꾸 광고 뜨는데 그 당금마켓 있잖아 동네에서 중고 파는 거, 알림이 계속 와")]),
        _answer("중고거래 앱 당근마켓 알림", "specific", "switch", "당근마켓", "당근마켓 앱 화면", "Karrot Danggeun app", "당근마켓 사용법", "당근 (기업)", "image"),
    ),
    (
        _ask("당근마켓", [("상대", "알림이 계속 와")], [("상대", "아 맞다 진격에 고인 마지막 편 봤어? 에렌 불쌍하더라")]),
        _answer("애니 진격의 거인 결말", "specific", "switch", "진격의 거인", "진격의 거인 에렌 애니", "Attack on Titan Eren", "진격의 거인 완결편 예고편", "진격의 거인", "video"),
    ),
    (
        _ask("진격의 거인", [("상대", "에렌 불쌍하더라")], [("나", "야 너 머리 그렇게 하니까 무슨 아이유 같다 ㅋㅋ")]),
        _answer("머리 모양 놀리는 농담", "specific", "keep", focus="passing"),
    ),
    (
        _ask("진격의 거인", [("상대", "에렌 불쌍하더라")], [("상대", "근데 너 청약 통장 있어? 가점이 뭔지 하나도 모르겠어")]),
        _answer("주택 청약 가점이 뭔지", "specific", "switch", "청약 가점제", "주택 청약 가점표", "Korea housing subscription points", "청약 가점제 쉽게 설명", "주택청약종합저축", "explain"),
    ),
    (
        _ask("청약 가점제", [("상대", "가점이 뭔지 하나도 모르겠어")], [("상대", "보이스피싱도 요즘 장난 아니래"), ("나", "그건 대체 어떻게 진행되길래 다들 속아?")]),
        _answer("보이스피싱이 진행되는 과정", "specific", "switch", "보이스피싱", "보이스피싱 수법", "voice phishing scam", "보이스피싱 수법 설명", "보이스피싱", "steps"),
    ),
    (_ask("진격의 거인", [("상대", "에렌 불쌍하더라")], [("나", "와 진짜 대박이다")]), _answer("감탄", "none", "keep")),
]


BOARD_SYSTEM = """검색 자료를 바탕으로, 통화 중에 화면을 흘끗 보는 친구가 바로 이해할 설명판을 만든다.
- [자료]에 적힌 사실만 쓴다. 자료에 없는 숫자, 날짜, 이름은 쓰지 않는다. 자료가 주제와 상관없으면 목록을 비운다.
- 중학생도 아는 쉬운 말로 짧게 쓴다. 광고, 홍보 문구, 글쓴이의 감상은 뺀다.
- "여러 문제가 생길 수 있다", "기준점"처럼 읽어도 남는 게 없는 줄은 쓰지 않는다.
- 처음 듣는 사람도 따라오게 한다. 최근 소식보다 뜻과 원리가 먼저다.
- summary: 처음 듣는 친구에게 말해 주듯 이게 무엇인지 쉽게 한두 문장, 80자 이내. "~입니다"체. 모르면 빈칸.
- items: 3~4개. name은 12자 이내 핵심어, text는 40자 이내 설명."""
BRIEF = "summary만 쓴다."
BOARD_HOW = {
    "explain": "items에는 이해에 꼭 필요한 핵심을 중요한 순서로 쓴다. summary에서 한 말은 되풀이하지 않는다.",
    "steps": "items에는 일어나는 순서대로 단계를 쓴다. name은 그 단계에서 하는 일. 뜻풀이, 종류, 예방법은 단계가 아니므로 쓰지 않는다.",
    "compare": "a, b에는 비교하는 두 대상의 이름을 쓰고, items에는 비교 항목을 쓴다. name은 항목 이름, a와 b는 각각의 특징을 20자 이내로. a와 b에 같은 말이 들어가는 항목은 뺀다. summary에는 둘의 가장 큰 차이를 쓴다.",
}


def _board_schema(layout):
    text = lambda n: {"type": "string", "maxLength": n}
    if layout not in BOARD_HOW:
        return {"type": "object", "properties": {"summary": text(110)}, "required": ["summary"]}
    cells = {"a": text(32), "b": text(32)} if layout == "compare" else {"text": text(64)}
    top = {"a": text(18), "b": text(18)} if layout == "compare" else {}
    item = {"type": "object", "properties": {"name": text(18), **cells}, "required": ["name", *cells]}
    return {
        "type": "object",
        "properties": {"summary": text(110), **top, "items": {"type": "array", "items": item, "maxItems": 4}},
        "required": ["summary", *top, "items"],
    }


def drop_invented(board, sources):
    """자료에 없는 숫자가 들어간 줄은 지어낸 것으로 보고 뺀다. 남은 줄이 적으면 items를 비운다."""
    known = set(re.findall(r"\d+", sources.replace(",", "")))
    ok = lambda t: set(re.findall(r"\d+", t.replace(",", ""))) <= known
    board["items"] = [i for i in board.get("items", []) if all(v.strip() for v in i.values()) and ok(" ".join(i.values()))]
    if not ok(board["summary"]):
        board["summary"] = ""
    if len(board["items"]) < 2:
        board["items"] = []
    return board


class Brain:
    frugal = False  # 토큰이 공짜라 말이 나올 때마다 묻는다

    def __init__(self, server_exe, model_path, port=8791):
        self.exe, self.model, self.port = server_exe, model_path, port
        self.base = f"http://127.0.0.1:{port}"
        self.process = None
        self.http = None
        self.prefix = [{"role": "system", "content": SYSTEM}]
        for question, answer in SHOTS:
            self.prefix += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]

    async def _healthy(self):
        try:
            async with self.http.get(f"{self.base}/health", timeout=aiohttp.ClientTimeout(total=2)) as r:
                return r.status == 200
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return False

    async def start(self, log_path):
        self.http = aiohttp.ClientSession()
        if not await self._healthy():
            for path in (self.exe, self.model):
                if not Path(path).exists():
                    raise FileNotFoundError(path)
            with open(log_path, "w", encoding="utf-8") as log:
                self.process = subprocess.Popen(
                    [self.exe, "-m", self.model, "--host", "127.0.0.1", "--port", str(self.port),
                     "-ngl", "99", "-c", "16384", "--parallel", "2", "--reasoning", "off", "--no-ui"],
                    stdout=log, stderr=subprocess.STDOUT,
                )
            for _ in range(180):
                if self.process.poll() is not None:
                    raise RuntimeError(f"llama-server가 바로 종료됨. 로그: {log_path}")
                if await self._healthy():
                    break
                await asyncio.sleep(0.5)
            else:
                raise TimeoutError(f"llama-server가 준비되지 않음. 로그: {log_path}")
        await self.decide(None, [], [("나", "안녕하세요 반갑습니다")])  # 고정 프롬프트를 캐시에 올려 첫 반응도 빠르게

    async def _chat(self, messages, schema, slot, max_tokens):
        body = {
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
            "cache_prompt": True,
            "id_slot": slot,  # 판단(0)과 설명판(1)이 서로 기다리거나 캐시를 지우지 않게 나눈다
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
        }
        async with self.http.post(
            f"{self.base}/v1/chat/completions", json=body, timeout=aiohttp.ClientTimeout(total=30)
        ) as r:
            r.raise_for_status()
            data = await r.json()
        return json.loads(data["choices"][0]["message"]["content"])

    async def board(self, title, about, layout, sources):
        """검색 자료로 제목 밑 설명을 쓰고, 필요한 주제면 설명판, 순서도, 비교표도 만든다."""
        ask = f"[주제] {title}\n[대화에서 나온 얘기] {about}\n[형식] {BOARD_HOW.get(layout, BRIEF)}\n[자료]\n{sources}"
        messages = [{"role": "system", "content": BOARD_SYSTEM}, {"role": "user", "content": ask}]
        return drop_invented(await self._chat(messages, _board_schema(layout), 1, 500), sources)

    async def decide(self, current, older, new):
        messages = [*self.prefix, {"role": "user", "content": _ask(current, older, new)}]
        result = await self._chat(messages, SCHEMA, 0, 300)
        if result["kind"] in ("unclear", "none") or result["focus"] == "passing" or not result["title"].strip() or not result["image_query"].strip():
            result["action"] = "keep"
        return result

    async def close(self):
        if self.http:
            await self.http.close()
        if self.process and self.process.poll() is None:
            self.process.terminate()
