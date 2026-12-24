"""이미지와 유튜브 영상을 찾는다. API 키가 필요 없다."""
import asyncio
import hashlib
import io
import logging
import re
import unicodedata
from collections import Counter, OrderedDict
from difflib import SequenceMatcher
from urllib.parse import urlsplit

import aiohttp
import av
import numpy as np
import yt_dlp
from ddgs import DDGS

log = logging.getLogger("media")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36"}
MAX_BYTES = 8_000_000
WANT = 8  # 주제당 이미지 수


def _image_type(head):
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"GIF8"):
        return "image/gif"
    return None


def _fingerprint(data):
    """크기만 다른 같은 그림을 걸러내기 위한 64비트 지문. 열리지 않는 그림이면 None."""
    try:
        with av.open(io.BytesIO(data)) as box:
            small = next(box.decode(video=0)).reformat(9, 8, "gray").to_ndarray().astype(int)
    except (av.FFmpegError, StopIteration, ValueError, IndexError):
        return None
    return np.packbits(small[:, 1:] > small[:, :-1]).tobytes()


def _same(a, b):
    return (int.from_bytes(a) ^ int.from_bytes(b)).bit_count() <= 8


def _similar(a, b):
    """자모 단위로 비교한다. '주오링고'와 '듀오링고'는 가깝고 '키실'과 '키스신'은 멀다."""
    return SequenceMatcher(None, unicodedata.normalize("NFD", a), unicodedata.normalize("NFD", b)).ratio()


def verify_names(title, found_titles):
    """음성 인식이 잘못 들은 이름을 검색 결과로 확인한다.

    실제로 있는 이름은 검색 결과 제목 대부분에 나오고, 잘못 들은 이름은 하나도 나오지 않는다.
    검색엔진이 비슷한 진짜 이름으로 바꿔 찾아 줬으면 그 이름으로 고친다.
    돌려주는 값: {틀린 말: 고친 말}. 제목의 첫 단어(핵심 이름)를 확인할 수 없으면 None.
    """
    fixes = {}
    if len(found_titles) < 5:
        return fixes
    squeezed = [re.sub(r"\s", "", t).lower() for t in found_titles]
    for i, word in enumerate(title.split()):
        if not re.fullmatch(r"[가-힣]{2,}", word) or any(word in t for t in squeezed):
            continue
        seen = Counter()
        for t in found_titles:
            seen.update({tok[: len(word)] for tok in re.findall(r"[가-힣]{2,}", t) if len(tok) >= len(word)})
        close = [(n, tok) for tok, n in seen.items() if n >= len(found_titles) * 0.25 and _similar(tok, word) >= 0.75]
        if close:
            fixes[word] = max(close)[1]
        elif i == 0:
            return None
    return fixes


class Media:
    def __init__(self):
        self.http = aiohttp.ClientSession(headers=UA, timeout=aiohttp.ClientTimeout(total=5))
        self.cache = OrderedDict()  # 이미지 id -> (종류, 바이트)

    async def close(self):
        await self.http.close()

    # ---------- 이미지 ----------
    async def _download(self, url):
        """서버가 미리 받아 확인한다. 깨진 그림이 화면 공유에 나오지 않게 하려는 것."""
        try:
            async with self.http.get(url) as r:
                if r.status != 200:
                    return None
                data = b""
                async for chunk in r.content.iter_chunked(65536):
                    data += chunk
                    if len(data) > MAX_BYTES:
                        return None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None
        kind = _image_type(data[:16])
        if not kind or len(data) < 8000:
            return None
        mark = await asyncio.to_thread(_fingerprint, data)
        if mark is None:
            return None
        key = hashlib.sha1(data).hexdigest()[:16]
        self.cache[key] = (kind, data)
        while len(self.cache) > 120:
            self.cache.popitem(last=False)
        return f"/img/{key}", mark

    @staticmethod
    def _search_images(query):
        found = []
        for engine in ("bing", "duckduckgo"):  # duckduckgo는 한글 검색이 자주 실패해서 예비로만 쓴다
            try:
                found = DDGS(timeout=6).images(query, region="kr-kr", safesearch="on", max_results=20, backend=engine)
            except Exception as e:  # ddgs는 결과가 없을 때도 예외를 던진다
                log.warning("이미지 검색 실패 %s %r: %s", engine, query, str(e)[:120])
            if found:
                break
        good = []
        for item in found:
            w, h = int(item.get("width") or 0), int(item.get("height") or 0)
            if w and h and (w < 400 or h < 300 or not 0.45 < w / h < 2.6):
                continue
            good.append((item["image"], item.get("title") or ""))
        return good

    async def look_up(self, plan):
        """이미지를 찾으면서 이름이 진짜인지 확인한다. (고친 plan, 이미지 주소들)을 돌려주고, 가짜 이름이면 None."""
        ko, en = await asyncio.gather(
            asyncio.to_thread(self._search_images, plan["image_query"]),
            asyncio.to_thread(self._search_images, plan["image_query_en"]) if plan["image_query_en"] else asyncio.sleep(0, []),
        )
        if not ko and plan["title"] != plan["image_query"]:
            ko = await asyncio.to_thread(self._search_images, plan["title"])
        if plan["action"] != "search":  # 사람이 직접 입력한 말은 의심하지 않는다
            fixes = verify_names(plan["title"], [title for _, title in ko])
            if fixes is None:
                return None
            if fixes:
                en = []  # 영어 검색어도 잘못 들은 이름으로 만든 것이다
            for wrong, right in fixes.items():
                log.info("이름 교정: %s → %s", wrong, right)
                plan = {k: v.replace(wrong, right) for k, v in plan.items()}
        # 한국어 결과를 우선하되 영어 결과를 섞어 한쪽이 빈약해도 채워지게 한다
        ko, en = [u for u, _ in ko], [u for u, _ in en]
        return plan, list(dict.fromkeys([*ko[:8], *en[:5], *ko[8:], *en[5:]]))[:16]

    async def images(self, urls, on_ready):
        """받아지는 대로 on_ready(목록)을 불러 첫 그림을 빨리 띄운다."""
        ready, marks = [], []
        tasks = [asyncio.create_task(self._download(u)) for u in urls]
        try:
            for done in asyncio.as_completed(tasks):
                got = await done
                if got and not any(_same(got[1], m) for m in marks):
                    ready.append(got[0])
                    marks.append(got[1])
                    if len(ready) in (3, WANT):
                        await on_ready(list(ready))
                    if len(ready) >= WANT:
                        break
        finally:
            for t in tasks:
                t.cancel()
        if ready and len(ready) not in (3, WANT):
            await on_ready(list(ready))
        return ready

    # ---------- 글 자료 ----------
    @staticmethod
    def _search_text(query, engine):
        try:
            return DDGS(timeout=5).text(query, region="kr-kr", safesearch="on", max_results=7, backend=engine)
        except Exception as e:
            log.warning("글 검색 실패 %s %r: %s", engine, query, str(e)[:80])
            return []

    async def texts(self, title, basic, asked):
        """설명의 근거가 될 검색 요약문: 기본 뜻(basic), 대화에서 궁금해한 것(asked), 나무위키. (자료, 출처 사이트들)"""
        # 야후가 한글 검색에 가장 낫지만 무작위로 빈 결과를 준다. 다 비면 한 번 더 묻는다
        asks = list(dict.fromkeys([("yahoo", basic), ("yahoo", asked), ("yahoo", title + " 나무위키"), ("startpage", basic)]))
        for wait in (0, 0.5):
            await asyncio.sleep(wait)
            left = [asyncio.ensure_future(asyncio.to_thread(self._search_text, q, e)) for e, q in asks]
            got, left = await asyncio.wait(left, timeout=1.5)
            while left and not any(t.result() for t in got):  # 1.5초 안에 온 것이 있으면 나머지는 기다리지 않는다
                more, left = await asyncio.wait(left, return_when=asyncio.FIRST_COMPLETED)
                got |= more
            found = {}
            for hits in sorted((t.result() for t in got), key=len, reverse=True)[:3]:
                found.update((x["href"], x) for x in hits[:5])
            if len(found) >= 3:
                sites = [urlsplit(x["href"]).netloc.removeprefix("www.") for x in found.values()]
                return "\n".join(f"- {x['title']}: {x['body'][:260]}" for x in found.values())[:3500], sorted(dict.fromkeys(sites), key=lambda s: s != "namu.wiki")[:3]
        return "", []

    # ---------- 유튜브 ----------
    @staticmethod
    def _search_videos(query):
        options = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "socket_timeout": 6}
        try:
            with yt_dlp.YoutubeDL(options) as y:
                entries = y.extract_info(f"ytsearch8:{query}", download=False)["entries"]
        except Exception as e:
            log.warning("영상 검색 실패 %r: %s", query, e)
            return []
        return [
            {"id": e["id"], "title": e.get("title") or ""}
            for e in entries
            if e.get("duration") and 15 <= e["duration"] <= 1500
        ][:5]

    async def videos(self, query):
        return await asyncio.to_thread(self._search_videos, query) if query else []
