"""통화 자료화면: 통화 내용을 듣고 지금 주제의 이미지와 영상을 브라우저 창에 띄운다.

소리(audio) → 글자(stt) → 주제 판단(brain) → 자료 검색(media) → 화면(web/index.html)
"""
import argparse
import asyncio
import ctypes
import json
import logging
import os
import queue
import re
import subprocess
import threading
import time
import unicodedata
from collections import deque
from difflib import SequenceMatcher
from pathlib import Path

from aiohttp import WSMsgType, web

import update
from agent import AGENTS, AgentBrain, AgentError
from audio import Capture, list_devices
from brain import BOARD_HOW, MY_WORDS, Brain
from media import Media
from stt import Transcriber

ROOT = Path(__file__).parent
DATA = Path.home() / ".talk-visuals"  # 짧은 경로여야 한다. 윈도우 260자 제한에 걸리면 DLL이 안 열린다
SETTINGS = DATA / "settings.json"
PORT = 8790


def locate(variable, *places):
    """환경 변수로 지정한 곳, 없으면 places 중 실제로 있는 첫 번째 곳."""
    if os.environ.get(variable):
        return os.environ[variable]
    return str(next((p for p in places if Path(p).exists()), places[0]))


SERVER_EXE = locate("TALK_VISUALS_LLAMA", DATA / "llama.cpp" / "llama-server.exe", r"C:\llm\llama.cpp\llama-server.exe")
MODEL = locate("TALK_VISUALS_MODEL", DATA / "gemma-4-12b-it-Q4_K_M.gguf", r"C:\models\gemma-4-12b-it-GGUF\gemma-4-12b-it-Q4_K_M.gguf")
BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]

CONTEXT_SECONDS = 120  # 판단할 때 돌아보는 대화 길이
CONTEXT_LINES = 14
REFINE_GAP = 6  # 같은 주제 안의 세부 전환은 이 간격보다 자주 하지 않는다
SIBLING_GAP = 12
BOARD_GAP = 30  # 읽는 중에 설명판이 자꾸 바뀌지 않게 한다
COMMON_GAP = 15  # 물이나 라면처럼 다들 아는 것의 사진은 화면이 한참 그대로일 때만 띄운다. 환율처럼 설명이 필요한 것은 예외

HOLD = 30  # 한마디로 나온 화제가 이만큼 안에 다시 이어지지 않으면 스쳐 간 말로 본다
LONG_TALK = {"specific": 12, "common": 30}  # 이보다 길게 얘기했으면 한 번 만에 중심 화제로 인정한다 (글자 수). 흔한 말은 더 깐깐하게 본다
ASKING = re.compile(r"뭐야|뭐냐|뭔데|뭐지|뭐임|뭔지|무슨 뜻|들어봤|들어 봤|모르겠|몰라\?|알아\?|찾아봐|찾아 봐|보여줘|보여 줘")
AGENT_REST = 30  # 에이전트가 실패하면 이만큼 쉬었다가 다시 묻는다
SOLID = re.compile(r"[가-힣A-Za-z0-9]")  # 공백, 기호, ㅋㅋ을 뺀 글자
WHO = {"me": "나", "others": "상대"}
log = logging.getLogger("app")
RECORD = DATA / "화면기록.txt"  # 지난 통화가 어땠는지 볼 수 있게 화면 제목과 결과만 적는다. 대화 글과 음성은 적지 않고, 켤 때마다 새로 쓴다


def record(result, title, seconds=None):
    try:
        with RECORD.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {result} {title}" + (f" ({seconds:.1f}초)\n" if seconds else "\n"))
    except OSError:
        pass


def same_topic(old, new):
    """"카파도키아 열기구" → "카파도키아 열기구 가격"처럼 말만 덧붙은 것은 같은 주제로 본다.
    한 단어짜리 이름은 다르다. "피자" → "피자라면", "파인애플 피자"는 새로 보여 줄 것이 있다."""
    a, b = ("".join(SOLID.findall(t)).lower() for t in (old, new))
    if b in a or new.lower().startswith(old.lower() + " ") or a in b and " " in old:
        return True
    return SequenceMatcher(None, *(unicodedata.normalize("NFD", t) for t in (a, b))).ratio() >= 0.85  # 밴쿠버, 벤쿠버


# "게임 내 절벽 위치", "디스코드 서버"처럼 검색해도 얻을 것이 없는 제목. "오징어 게임" 같은 진짜 이름은 걸리지 않아야 한다
VAGUE = re.compile(r"^(게임|방송|통화|친구)( 내| 속| 안| 중)?\s|^(게임|방송|통화|친구|서버|유튜버|연예인|이사)$|\s(서버|위치|회의|목표|설정|닮은꼴( 연예인)?|읽기|계산|고민|콘텐츠|메뉴|경험|결과|수리)$|[가-힣]{2}님$")


def is_vague(result):
    """이름이 아니라 상황을 뭉뚱그린 제목인지. 위키백과에 그 이름의 문서가 있다고 보면 믿는다 ("게임 오브 스론즈")."""
    title = result["title"].strip()
    if title.lower() in ("", "none", "null", "없음"):  # AI가 제목 대신 "없음"이라고 쓴 것
        return True
    return bool(VAGUE.search(title)) and result.get("wiki") != title


def is_central(result, talk, held, now):
    """한마디 툭 나온 말이 아니라 실제로 얘기하는 화제인지. held는 (직전에 미뤄 둔 판단, 시각)."""
    if len(SOLID.findall(talk)) >= LONG_TALK[result.get("kind", "specific")] or ASKING.search(talk):
        return True
    if not held or now - held[1] > HOLD:
        return False
    # "아이폰 vs 갤럭시" 다음의 "아이폰 17 vs 갤럭시 S25"처럼 이름이 조금 달라도 이어진 얘기다
    before, title = held[0]["title"].lower(), result["title"].lower()
    return same_topic(before, title) or any(len(w) >= 2 and w != "vs" and w in before for w in title.split())


def worth_changing(current, result, shown_for):
    """이미 떠 있는 것과 사실상 같은 화면으로 또 바꾸지 않는다."""
    if same_topic(current, result["title"]):
        return False
    if result["kind"] == "common" and result["prefer"] in ("image", "video") and shown_for < COMMON_GAP:
        return False
    # "RTX 3080 Ti" → "RTX 3090"처럼 이름이 반 넘게 겹치면 비슷한 화면이라, 볼 시간을 준 다음에 바꾼다
    words = set(result["title"].lower().split())
    if len(words) > 1 and len(words & set(current.lower().split())) * 2 >= len(words) and shown_for < SIBLING_GAP:
        return False
    return result["action"] == "switch" or shown_for >= REFINE_GAP


def board_queries(plan):
    """(기본 뜻을 찾을 검색어, 대화에서 궁금해한 것을 찾을 검색어)"""
    title, about = plan["title"], plan.get("about", "")
    if plan["prefer"] == "compare":
        title = title.replace(" vs ", " ")
        return title + " 차이", title + " 비교"
    return title + " 뜻", plan.get("search") or (about if title.split()[0] in about else f"{title} {about}".strip())


class App:
    def __init__(self):
        self.loop = None
        self.clock = time.monotonic  # 녹음 파일로 시험할 때는 녹음 속 시각으로 바꾼다
        self.sockets = set()
        self.lines = deque(maxlen=60)  # (시각, 화자, 글, 이미 판단에 쓴 글자 수). 메모리에만 두고 저장하지 않는다
        self.unseen = 0  # 아직 판단에 쓰지 않은 줄 수
        self.fresh = []  # 그중 정말 새로 나온 말
        self.wake = asyncio.Event()
        self.card = None
        self.history = []
        self.next_id = 1
        self.shown_at = 0.0
        self.show_task = None
        self.held = None  # 한마디 나와서 더 이어지는지 지켜보는 화제
        self.board_task = None
        self.wiki_answer = None
        self.paused = False
        self.thinking = False
        self.speech = queue.Queue()
        self.brain = None  # 화면에서 AI를 고르기 전에는 없다
        self.ai = None
        self.ai_error = ""
        self.ai_busy = asyncio.Lock()
        self.first_unseen = 0.0
        self.media = None
        self.stt = None
        saved = json.loads(SETTINGS.read_text("utf-8")) if SETTINGS.exists() else {}
        self.saved_ai = saved.get("ai")
        # 새 버전 알림. state: ""(확인 전, 꺼짐) · latest · found · working · done · failed
        self.news = {"type": "update", "on": saved.get("update", True), "version": update.VERSION, "state": "", "tag": "", "notes": "", "error": ""}
        self.news_task = None
        self.captures = {
            s: Capture(s, self._on_speech, saved.get(s, {}).get("device"), saved.get(s, {}).get("enabled", True))
            for s in WHO
        }

    # ---------- 소리 → 글자 (별도 스레드) ----------
    def _on_speech(self, source, audio):
        if not self.paused:
            self.speech.put((source, audio, time.monotonic()))

    def _stt_loop(self):
        while True:
            source, audio, ended = self.speech.get()
            try:
                text, again = self.stt.listen(source, audio, ended)
            except Exception:
                log.exception("음성 인식 실패")
                continue
            if text:
                self.loop.call_soon_threadsafe(self.add_line, source, text, ended, again)

    def hear(self, who, text, again=False):
        """들은 말을 적는다. again이면 같은 사람의 앞줄을 합쳐서 다시 들은 것이라 그 줄을 대신한다. 새로 늘어난 말을 돌려준다."""
        new, seen = text, 0
        if again:
            old = next((i for i in range(len(self.lines) - 1, -1, -1) if self.lines[i][1] == who), None)
            if old is not None:
                before = len(self.lines[old][2])
                new = text[before:].strip()
                if old >= len(self.lines) - self.unseen:
                    self.unseen, seen = self.unseen - 1, self.lines[old][3]
                else:
                    seen = before
                del self.lines[old]
        self.lines.append((self.clock(), who, text, seen))
        if not self.fresh:
            self.first_unseen = self.clock()
        self.fresh.append(new)
        self.unseen += 1
        self.wake.set()
        return new

    def add_line(self, source, text, ended=None, again=False):
        log.info("%s: %s  (%.1f초 만에 인식)", WHO[source], text, time.monotonic() - (ended or time.monotonic()))
        new = self.hear(WHO[source], text, again)
        if new:
            asyncio.ensure_future(self.send({"type": "line", "who": WHO[source], "text": new}))

    # ---------- 주제 판단 ----------
    async def think_loop(self):
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), 2 if self.unseen else None)
            except asyncio.TimeoutError:
                pass  # 새 말이 없어도, 모아 둔 말을 물어볼 때가 됐는지 다시 본다
            self.wake.clear()
            recent = list(self.lines)[-self.unseen:] if self.unseen else []
            # "응", "와 미쳤다 ㅋㅋ" 같은 짧은 말만 있으면 모아 뒀다가 다음 말과 함께 본다
            talk = " ".join(self.fresh)
            if self.paused or len(SOLID.findall(talk)) < 6:
                continue
            brain = self.brain
            if not brain:
                continue
            verdict = self.worth_asking(brain, talk)
            if verdict == "wait":
                continue
            self.unseen = 0
            self.fresh.clear()
            if verdict == "skip":
                continue
            cutoff = self.clock() - CONTEXT_SECONDS
            older = [l for l in list(self.lines)[: len(self.lines) - len(recent)] if l[0] > cutoff]
            older = [l[1:3] for l in older[-max(0, CONTEXT_LINES - len(recent)):]]
            latest = [l[1:3] for l in recent[-CONTEXT_LINES:]]
            if brain.frugal:
                # 말을 많이 모아 묻는 에이전트에게는 앞줄과 합쳐진 줄에서 이미 물어본 부분을 떼어 무엇이 새 말인지 알린다.
                # 바로바로 묻는 로컬 AI는 문장을 통째로 볼 때 더 잘 맞힌다 (tests/bench.py)
                older += [(who, text[:seen]) for _, who, text, seen in recent if seen]
                latest = [(who, text[seen:].strip()) for _, who, text, seen in recent[-CONTEXT_LINES:] if text[seen:].strip()]
            started = time.monotonic()
            self.thinking = True
            try:
                result = await brain.decide(
                    self.card and self.card["title"], older, latest
                )
                self.ai_error = ""
            except AgentError as e:
                self.ai_error = str(e)
                log.warning("%s", e)
                for _ in range(AGENT_REST):  # 로그인이나 한도 문제는 바로 다시 물어도 같다
                    if self.brain is not brain:
                        break
                    await asyncio.sleep(1)
                continue
            except Exception:
                log.exception("주제 판단 실패")
                continue
            finally:
                self.thinking = False
            log.info("판단 %.1f초: %s %s (%s)", time.monotonic() - started, result["action"], result["title"], result["prefer"])
            if result["action"] == "keep" and self.held and self.clock() - self.held[1] <= HOLD:
                # 화면은 그대로 두라지만, 방금 미뤄 둔 화제를 계속 얘기하는 중이면 그 화제가 중심이다
                if any(len(w) >= 2 and w in result["about"] for w in self.held[0]["title"].split()):
                    result = self.held[0]
                    self.held = None
                    if not self.card or worth_changing(self.card["title"], result, self.clock() - self.shown_at):
                        self.show(result)
                    continue
            if result["action"] == "keep" or self.paused or is_vague(result):
                continue
            try:
                if self.card and not worth_changing(self.card["title"], result, self.clock() - self.shown_at):
                    self.rewrite_board(result)
                elif brain.frugal or is_central(result, talk, self.held, self.clock()):
                    self.held = None
                    self.show(result)
                else:
                    self.held = (result, self.clock())
            except Exception:
                log.exception("화면을 바꾸지 못함")  # 한 번 실패해도 듣기는 계속한다

    def worth_asking(self, brain, talk):
        """AI에게 지금 물어볼지."""
        squeezed = "".join(SOLID.findall(talk)).lower()
        title = self.card["title"].lower().split() if self.card else []
        on_topic = any(len(w) >= 2 and w != "vs" and w in squeezed for w in title)
        now = self.clock()
        return brain.saver.verdict(len(squeezed), now - self.first_unseen, bool(ASKING.search(talk)), on_topic, now)

    # ---------- 판단 AI 고르기 ----------
    @staticmethod
    def ai_choices():
        """이 PC에서 쓸 수 있는 것만."""
        local = [("local", "로컬 AI (무료, 대화가 밖으로 나가지 않음)")] if all(Path(p).exists() for p in (SERVER_EXE, MODEL)) else []
        return local + [(name, label) for name, (label, find, _) in AGENTS.items() if find()]

    async def use_ai(self, name):
        async with self.ai_busy:
            old, self.brain, self.ai, self.ai_error = self.brain, None, name, ""
            if old:
                await old.close()  # 로컬 AI가 잡고 있던 VRAM을 돌려준다
            brain = Brain(SERVER_EXE, MODEL) if name == "local" else AgentBrain(name)
            try:
                await brain.start(DATA / "llama.log")
            except Exception as e:
                await brain.close()
                self.ai_error = str(e)
                log.error("AI를 켜지 못함: %s", e)
                return
            self.brain = brain
            self.unseen = 0
            self.fresh.clear()
            log.info("판단 AI: %s", name)

    # ---------- 화면 ----------
    def show(self, plan):
        if self.show_task:
            self.show_task.cancel()  # 주제가 또 바뀌면 이전 검색은 버린다
        self.shown_at = self.clock()
        self.show_task = asyncio.ensure_future(self._show(plan))

    async def _show(self, plan):
        started = time.monotonic()
        previous = self.card
        card = {"id": self.next_id, "title": plan["title"], "prefer": plan["prefer"], "wiki": plan["wiki"], "images": [], "videos": [], "board": None, "summary": None, "chips": [],
                "about": plan["about"], "rewritten": 0}
        self.next_id += 1
        self.card = card  # 검색 중에도 다음 판단이 새 주제를 기준으로 하도록 먼저 바꾼다
        visible = False

        async def publish():
            nonlocal visible
            if not (card["images"] or card["videos"] or card["board"]):
                return
            if not visible:
                visible = True
                self.history = [c for c in self.history if c["title"] != card["title"]][-11:] + [card]
                log.info("화면 전환 %.1f초: %s", time.monotonic() - started, card["title"])
                record("띄움", card["title"], time.monotonic() - started)
            await self.send(self.view())

        async def images():
            async def ready(paths):
                card["images"] = paths
                await publish()
            await self.media.images(urls, ready)

        async def videos():
            card["videos"] = await self.media.videos(plan["video_query"], [plan["title"], plan["image_query_en"]])
            await publish()

        async def board():
            await self.make_board(card, plan, publish)

        try:
            found = await self.media.look_up(plan)
            if not found:
                log.info("실제로 있는 이름인지 확인되지 않아 넘어감: %s", plan["title"])
                record("없는 이름", plan["title"])
                return
            plan, urls = found
            if previous and plan["title"] == previous["title"]:
                return
            card.update(title=plan["title"], wiki=plan["wiki"])
            for error in await asyncio.gather(images(), videos(), board(), return_exceptions=True):
                if isinstance(error, Exception):
                    log.error("자료 검색 중 오류: %r", error)
        finally:
            if not visible and self.card is card:
                self.card = previous  # 아무것도 못 찾았으면 이전 화면을 유지한다
        if not visible:
            log.warning("자료를 찾지 못함: %s", plan["title"])
            record("자료 없음", plan["title"])

    async def make_board(self, card, plan, publish):
        started = time.monotonic()
        if plan.get("made"):  # 에이전트는 판단할 때 설명까지 함께 보낸다. 모르는 대상이면 비어 있다
            made = plan["made"]
            card["summary"] = {"text": made["summary"], "sites": ["AI가 아는 내용 (검색 자료 아님)"]}
            if made["items"]:
                card.update(board={**made, "layout": plan["prefer"]}, prefer=plan["prefer"])
            await publish()
            return
        sources, sites = "", []
        if plan["prefer"] in ("facts", "compare"):  # 사양과 가격은 검색 요약문에 잘 안 나와서 페이지를 열어 표를 읽는다
            sources, sites = await self.media.pages(card["title"], plan.get("search") or card["title"] + " 스펙 가격")
        if not sources:
            sources, sites = await self.media.texts(card["title"], *board_queries(plan))
        if not sources:
            sources, sites = await self.ask_wiki(card["title"]), ["ko.wikipedia.org"]
        made = await self.brain.board(card["title"], plan.get("about", ""), plan["prefer"], sources) if sources and self.brain else None
        if not card["summary"] or made and made["summary"]:
            card["summary"] = {"text": made["summary"] if made else "", "sites": sites}  # 비어 있으면 화면이 위키백과 설명을 찾는다
        if made and made["items"] and plan["prefer"] in BOARD_HOW:
            card.update(board={**made, "layout": plan["prefer"], "sites": sites}, prefer=plan["prefer"])
        elif made:
            card["chips"] = made["items"]  # 사진과 영상에는 설명 밑에 짧은 정보만 붙인다
        log.info("설명 %.1f초: %s%s", time.monotonic() - started, card["title"], " (설명판)" if card["board"] else "")
        await publish()

    def rewrite_board(self, plan):
        """주제는 그대로인데 "그게 정확히 뭐야?"처럼 궁금한 것이 드러나면 설명판만 다시 쓴다."""
        card = self.card
        if plan["prefer"] == card["prefer"] == "facts" and card["board"]:
            return  # 사양은 얘기가 이어져도 그대로다. 읽는 중인 표를 바꾸지 않는다
        if plan["prefer"] not in BOARD_HOW or not same_topic(card["title"], plan["title"]) or plan["about"] == card["about"]:
            return
        if card["rewritten"] and self.clock() - card["rewritten"] < BOARD_GAP:
            return
        card.update(rewritten=self.clock(), about=plan["about"])

        async def publish():
            if self.card is card and card in self.history:
                await self.send(self.view())

        async def rewrite():
            try:
                await self.make_board(card, plan, publish)
            except Exception:
                log.exception("설명판을 다시 쓰지 못함")
        if self.board_task:
            self.board_task.cancel()
        self.board_task = asyncio.ensure_future(rewrite())

    def view(self):
        shown = self.card if self.card in self.history else (self.history[-1] if self.history else None)
        return {"type": "card", "card": shown, "history": [{"id": c["id"], "title": c["title"]} for c in self.history]}

    def save_settings(self, ai=None):
        self.saved_ai = ai or self.saved_ai
        sound = {s: {"device": c.device_id, "enabled": c.enabled} for s, c in self.captures.items()}
        SETTINGS.write_text(json.dumps({**sound, "ai": self.saved_ai, "update": self.news["on"]}), "utf-8")

    def status(self):
        return {
            "type": "status",
            "ai": {
                "name": self.ai, "ready": bool(self.brain), "error": self.ai_error,
                "usage": self.brain.usage if self.brain and self.brain.frugal else None,
            },
            "paused": self.paused,
            "sources": {
                s: {"level": round(c.level, 4), "enabled": c.enabled, "error": c.error, "name": c.device_name, "device": c.device_id}
                for s, c in self.captures.items()
            },
        }

    async def send(self, message):
        text = json.dumps(message, ensure_ascii=False)
        for ws in list(self.sockets):
            try:
                await ws.send_str(text)
            except (ConnectionError, RuntimeError):
                self.sockets.discard(ws)

    async def status_loop(self):
        """화면 창이 닫힌 채 20초가 지나면 끝난다. 몰래 계속 듣거나 VRAM을 잡고 있지 않게 하려는 것."""
        last_open = None
        while last_open is None or time.monotonic() - last_open < 20:
            if self.sockets:
                last_open = time.monotonic()
            await self.send(self.status())
            await asyncio.sleep(0.5)
        print("화면 창이 닫혀서 종료합니다.", flush=True)

    async def ask_wiki(self, title):
        """위키백과는 브라우저의 요청만 받아 주므로, 떠 있는 화면에 대신 읽어 달라고 한다."""
        if not self.sockets:
            return ""
        self.wiki_answer = self.loop.create_future()
        await self.send({"type": "wiki", "title": title})
        try:
            return (await asyncio.wait_for(self.wiki_answer, 5))[:3500]
        except asyncio.TimeoutError:
            return ""

    # ---------- 새 버전 ----------
    async def look_for_update(self):
        found = await update.check()
        self.news.update({"state": "found", **found} if found else {"state": "latest"})
        await self.send(self.news)

    async def install_update(self):
        self.news.update(state="working", error="")
        await self.send(self.news)
        try:
            error = await asyncio.to_thread(update.install, self.news["tag"])
        except Exception:
            log.exception("업데이트 실패")
            error = "알 수 없는 문제로 받지 못했습니다. 실행 창의 기록을 확인하세요."
        self.news.update(state="failed" if error else "done", error=error)
        await self.send(self.news)

    # ---------- 화면에서 오는 조작 ----------
    async def command(self, m):
        kind = m.get("type")
        if kind == "pause":
            self.paused = bool(m["value"])
            self.unseen = 0
            self.fresh.clear()
        elif kind == "wiki":
            if self.wiki_answer and not self.wiki_answer.done():
                self.wiki_answer.set_result(str(m["text"]))
        elif kind == "search" and m["text"].strip():
            t = m["text"].strip()[:60]
            self.show({"action": "search", "title": t, "image_query": t, "image_query_en": "", "video_query": t, "wiki": t, "prefer": "image", "about": ""})
        elif kind == "ai" and m["name"] in [name for name, _ in self.ai_choices()]:
            if m["name"] != self.ai or self.ai_error:
                self.save_settings(ai=m["name"])
                asyncio.ensure_future(self.use_ai(m["name"]))
        elif kind == "words":
            MY_WORDS.write_text(str(m["text"])[:4000], "utf-8")
            if isinstance(self.brain, Brain):  # 에이전트는 다음에 켤 때부터 쓴다
                self.brain.learn()
            self.media.learn()
        elif kind == "update" and self.news["state"] in ("found", "failed"):
            self.news_task = asyncio.create_task(self.install_update())
        elif kind == "update_on":
            self.news["on"] = bool(m["value"])
            self.save_settings()
            if self.news["on"] and not self.news["state"]:
                self.news_task = asyncio.create_task(self.look_for_update())
            await self.send(self.news)
        elif kind == "login" and self.brain and self.brain.frugal:
            self.brain.open_login()
        elif kind == "history":
            card = next((c for c in self.history if c["id"] == m["id"]), None)
            if card:
                if self.show_task:
                    self.show_task.cancel()
                self.card, self.shown_at = card, self.clock()
                await self.send(self.view())
        elif kind == "source" and m["source"] in self.captures:
            capture = self.captures[m["source"]]
            if "enabled" in m:
                capture.enabled = bool(m["enabled"])
            if "device" in m:
                capture.device_id = m["device"] or None
            self.save_settings()

    async def ws(self, request):
        # 다른 웹사이트가 이 소켓에 붙어 대화 내용을 읽지 못하게 한다
        if request.headers.get("Origin") != f"http://127.0.0.1:{PORT}":
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        self.sockets.add(ws)
        await ws.send_json({"type": "devices", **await asyncio.to_thread(list_devices)})
        await ws.send_json({"type": "ais", "choices": self.ai_choices()})
        await ws.send_json({"type": "words", "text": MY_WORDS.read_text("utf-8-sig") if MY_WORDS.exists() else ""})
        await ws.send_json(self.news)
        await ws.send_json(self.view())
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        await self.command(json.loads(msg.data))
                    except (KeyError, ValueError, AttributeError):
                        log.warning("잘못된 조작 메시지")
        finally:
            self.sockets.discard(ws)
        return ws

    async def image(self, request):
        item = self.media.cache.get(request.match_info["key"])
        if not item:
            raise web.HTTPNotFound()
        return web.Response(body=item[1], content_type=item[0], headers={"Cache-Control": "max-age=3600"})

    async def start(self, listen=True):
        self.loop = asyncio.get_running_loop()
        self.media = Media()
        print("음성 인식 모델과 주제 판단 AI를 불러오는 중입니다. 처음 실행은 다운로드 때문에 몇 분 걸립니다.", flush=True)
        choices = [name for name, _ in self.ai_choices()]
        # 대화를 외부로 보내는 AI는 사용자가 직접 골랐을 때만 쓴다
        name = self.saved_ai if self.saved_ai in choices else "local" if "local" in choices else None
        self.stt, _ = await asyncio.gather(asyncio.to_thread(Transcriber), self.use_ai(name) if name else asyncio.sleep(0))
        threading.Thread(target=self._stt_loop, daemon=True).start()
        if listen:
            for capture in self.captures.values():
                capture.start()
        if self.news["on"]:
            self.news_task = asyncio.create_task(self.look_for_update())
        return [asyncio.create_task(self.think_loop()), asyncio.create_task(self.status_loop())]


def open_window():
    """전용 창으로 연다. 다른 창에 가려져도 계속 그려야 화면 공유가 멈추지 않는다."""
    exe = next((b for b in BROWSERS if Path(b).exists()), None)
    if not exe:
        print(f"브라우저에서 http://127.0.0.1:{PORT} 을 여세요.")
        return
    subprocess.Popen([
        exe, f"--app=http://127.0.0.1:{PORT}", f"--user-data-dir={DATA / 'browser'}", "--window-size=1280,760",
        "--no-first-run", "--no-default-browser-check", "--autoplay-policy=no-user-gesture-required",
        "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
        "--disable-features=CalculateNativeWinOcclusion",
    ])


async def main(args):
    DATA.mkdir(exist_ok=True)
    app = App()
    server = web.Application()
    server.router.add_get("/", lambda r: web.FileResponse(ROOT / "web" / "index.html"))
    server.router.add_get("/ws", app.ws)
    server.router.add_get("/img/{key}", app.image)
    runner = web.AppRunner(server, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", PORT).start()
    except OSError:
        print("이미 실행 중이라 화면만 다시 엽니다.")
        open_window()
        return
    try:
        RECORD.write_text("", "utf-8")
        tasks = await app.start(listen=not args.no_audio)
        if not args.no_window:
            open_window()
        print(f"준비 끝. 통화 프로그램에서 '통화 자료화면' 창을 공유하세요. (주소: http://127.0.0.1:{PORT})", flush=True)
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        if app.brain:
            await app.brain.close()
        if app.media:
            await app.media.close()
        await runner.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-window", action="store_true")
    parser.add_argument("--no-audio", action="store_true")
    if os.name == "nt":  # start.bat에는 한글을 넣지 않으므로 창 제목은 여기서 단다
        ctypes.windll.kernel32.SetConsoleTitleW("실행 창 - 닫으면 통화 자료화면이 종료됩니다")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpx2", "faster_whisper", "primp", "ddgs"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    try:
        asyncio.run(main(parser.parse_args()))
    except KeyboardInterrupt:
        pass
