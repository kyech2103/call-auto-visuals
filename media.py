"""이미지와 유튜브 영상을 찾는다. API 키가 필요 없다."""
import asyncio
import hashlib
import io
import logging
import re
import time
import unicodedata
from collections import Counter, OrderedDict
from difflib import SequenceMatcher
from urllib.parse import urlsplit

import aiohttp
import av
import lxml.html
import numpy as np
import yt_dlp
from ddgs import DDGS

log = logging.getLogger("media")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36"}
MAX_BYTES = 8_000_000
WANT = 8  # 주제당 이미지 수
PATIENCE = 0.5  # 사진 3장이 모인 뒤에도 더 잘 맞는 사진을 이만큼(초) 기다린다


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


def stem(word):
    """조사를 뗀다. 두 글자 말은 '사과'처럼 그 자체로 이름일 수 있어 그대로 둔다."""
    return re.sub(r"(과|와|의|은|는|이|가)$", "", word) if len(word) > 2 else word


def verify_names(title, found_titles):
    """음성 인식이 잘못 들은 이름을 검색 결과로 확인한다.

    실제로 있는 이름은 검색 결과 제목 대부분에 나오고, 잘못 들은 이름은 하나도 나오지 않는다.
    검색엔진이 비슷한 진짜 이름으로 바꿔 찾아 줬으면 그 이름으로 고친다.
    돌려주는 값: {틀린 말: 고친 말}. 확인할 수 없는 말이 있으면 None.
    """
    fixes = {}
    if len(found_titles) < 5:
        return fixes
    squeezed = [re.sub(r"\s", "", t).lower() for t in found_titles]
    for i, word in enumerate(title.split()):
        if not re.fullmatch(r"[가-힣]{2,}", word) or any(word in t or stem(word) in t for t in squeezed):
            continue
        seen = Counter()
        for t in found_titles:
            seen.update({tok[: len(word)] for tok in re.findall(r"[가-힣]{2,}", t) if len(tok) >= len(word)})
        close = [(n, tok) for tok, n in seen.items() if n >= len(found_titles) * 0.25 and _similar(tok, word) >= 0.75]
        if close:
            fixes[word] = max(close)[1]
        else:
            return None
    return fixes


def rename(value, wrong, right):
    """계획 속의 모든 글(에이전트가 써 준 설명판 포함)에서 잘못 들은 이름을 고친다."""
    if isinstance(value, dict):
        return {k: rename(v, wrong, right) for k, v in value.items()}
    if isinstance(value, list):
        return [rename(v, wrong, right) for v in value]
    return value.replace(wrong, right) if isinstance(value, str) else value


def _fits(names, found):
    """찾은 것의 제목이 주제와 맞는 정도(0~1). names는 같은 주제의 다른 이름들(한국어, 영어)이고, 가장 잘 맞는 것을 쓴다."""
    text = re.sub(r"[^가-힣a-z0-9]", "", found.lower())
    best = 0
    for name in names:
        words = [w for w in re.findall(r"[가-힣]+|[a-z0-9]+", name.lower()) if w != "vs"]
        if words:
            best = max(best, sum(w in text for w in words) / len(words))
    return best


def pick_images(names, found, busy=("ytimg.com",)):
    """(주소, 제목)들을 주제에 맞는 순서로. 제목에 주제 이름이 다 있는 것이 넉넉하면 나머지는 버린다."""
    fit = {url: _fits(names, title) for url, title in found}
    # 영상 표지는 낚시 글자가 크게 박혀 있어 같은 점수면 뒤로 보낸다
    order = sorted(fit, key=lambda url: (-fit[url], any(b in url for b in busy)))
    sure = [url for url in order if fit[url] == 1]
    return (sure if len(sure) >= WANT else order)[:16]


NOT_READ = ("youtube.com", "namu.wiki", "instagram.com", "facebook.com", "x.com", "tiktok.com")  # 글이 없거나 프로그램이 읽는 것을 막는 곳


def readable(url):
    """직접 열어 읽을 만한 웹 문서인지. 광고 링크와 내부 주소는 뺀다."""
    u = urlsplit(url)
    host = u.hostname or ""
    return u.scheme in ("http", "https") and "." in host and not re.fullmatch(r"[\d.]+|.*:.*|.*\.(local|internal)", host) and not host.endswith(NOT_READ)


def pull_facts(page, words, room=1500):
    """웹 문서에서 사양표의 줄과 숫자가 든 문장만 순서대로 뽑는다. words는 찾는 대상의 이름들."""
    try:
        tree = lxml.html.fromstring(page)
    except (lxml.etree.LxmlError, ValueError):
        return ""
    for e in tree.xpath("//script|//style|//noscript|//nav|//footer|//aside|//form|//button|//select"):
        e.drop_tree()
    clean = lambda e: re.sub(r"\s+", " ", e.text_content()).strip()
    found = []
    for e in tree.iter("tr", "dt", "li", "p", "h1", "h2", "h3"):
        if e.tag == "tr":
            text, worth = " | ".join(t for c in e.iterchildren("td", "th") if (t := clean(c))), 2
        elif e.tag == "dt":
            after = e.getnext()
            text, worth = clean(e) + " | " + (clean(after) if after is not None and after.tag == "dd" else ""), 2
        elif next(e.iterancestors("tr"), None) is not None:  # 표 안의 문단은 위에서 이미 읽었다
            continue
        else:
            text, worth = clean(e), 0
        if 6 <= len(text) <= 320:
            worth += 2 * any(w in text.lower() for w in words) + bool(re.search(r"\d", text)) + (e.tag in ("h1", "h2", "h3"))
            found.append((worth, len(found), text))
    picked = []
    for worth, at, text in sorted(found, key=lambda f: (-f[0], f[1])):
        if worth >= 2 and room > len(text) and all(text != t for _, t in picked):
            picked.append((at, text))
            room -= len(text)
    return "\n".join(t for _, t in sorted(picked))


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
                plan = rename(plan, wrong, right)
        # 한국어 결과를 우선하되 영어 결과를 섞어 한쪽이 빈약해도 채워지게 한다
        return plan, pick_images([plan["title"], plan["image_query_en"]], [*ko[:8], *en[:5], *ko[8:], *en[5:]])

    async def images(self, urls, on_ready):
        """주제에 잘 맞는 순서(urls)대로 채우되, 느린 사진 하나 때문에 첫 화면이 늦지 않게 한다."""
        ready, marks, shown = {}, [], []
        rank = {asyncio.create_task(self._download(u)): i for i, u in enumerate(urls)}
        left, enough_at = set(rank), None

        def best():
            return shown + [ready[i] for i in sorted(ready) if ready[i] not in shown]  # 이미 뜬 사진의 자리는 바꾸지 않는다
        try:
            while left and len(ready) < WANT:
                done, left = await asyncio.wait(left, timeout=PATIENCE / 2, return_when=asyncio.FIRST_COMPLETED)
                for task in sorted(done, key=rank.get):
                    got = task.result()
                    if got and not any(_same(got[1], m) for m in marks):
                        ready[rank[task]] = got[0]
                        marks.append(got[1])
                if len(ready) >= 3 and not shown:
                    enough_at = enough_at or time.monotonic()
                    top_done = all(rank[t] > sorted(ready)[2] for t in left)
                    if top_done or time.monotonic() - enough_at > PATIENCE:
                        shown = best()[:3]
                        await on_ready(list(shown))
        finally:
            for t in rank:
                t.cancel()
        final = best()[:WANT]
        if final and final != shown:
            await on_ready(final)
        return final

    # ---------- 글 자료 ----------
    @staticmethod
    def _search_text(query, engine):
        try:
            found = DDGS(timeout=5).text(query, region="kr-kr", safesearch="on", max_results=7, backend=engine)
            return [x for x in found if "bing.com/aclick" not in x["href"]]  # 광고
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

    async def _read(self, url, words):
        url = re.sub(r"^https?://blog\.naver\.com/", "https://m.blog.naver.com/", url)  # PC용 주소는 본문이 다른 틀 안에 있다
        try:
            async with self.http.get(url) as r:
                if r.status != 200 or "html" not in r.headers.get("Content-Type", ""):
                    return ""
                data = b""
                async for chunk in r.content.iter_chunked(65536):
                    data += chunk
                    if len(data) > 2_500_000:
                        break
                text = data.decode(r.charset or "utf-8", "replace")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, LookupError):
            return ""
        return await asyncio.to_thread(pull_facts, text, words)

    async def pages(self, title, query, enough=3):
        """사양이나 가격처럼 검색 요약문에는 잘 안 나오는 것을 페이지를 열어 읽는다. (자료, 출처 사이트들)"""
        words = [w for w in title.lower().split() if len(w) >= 2 and w != "vs"]
        hits = []
        for wait in (0, 0.4, 0.8):  # 검색이 무작위로 빈 결과를 줄 때가 있다
            await asyncio.sleep(wait)
            asks = [asyncio.to_thread(self._search_text, q, e) for q, e in dict.fromkeys([(query, "yahoo"), (query, "startpage"), (title, "yahoo")])]
            for got in await asyncio.gather(*asks):
                hits += [x for x in got if x["href"] not in {h["href"] for h in hits} and readable(x["href"])]
            if hits:
                break
        # 이름이 제목에 많이 든 문서부터. 다른 제품의 사양을 가져오지 않게 한다. 같으면 한국어 문서부터 (원화 가격, 한글 이름)
        hits.sort(key=lambda x: (-sum(w in x["title"].lower() for w in words), not re.search(r"[가-힣]", x["title"] + x["body"])))
        hits = hits[:6]
        jobs = {asyncio.ensure_future(self._read(x["href"], words)): x for x in hits}
        left, read, until = set(jobs), [], time.monotonic() + 3
        while left and len(read) < enough and (rest := until - time.monotonic()) > 0:
            done, left = await asyncio.wait(left, timeout=rest, return_when=asyncio.FIRST_COMPLETED)
            read += [(jobs[t], t.result()) for t in done if len(t.result()) >= 80]
        for t in left:
            t.cancel()
        parts = [f"## {x['title']}\n{x['body'][:200]}\n{text}" for x, text in read] + [f"- {x['title']}: {x['body'][:260]}" for x in hits if x not in [r[0] for r in read]]
        sites = [urlsplit(x["href"]).netloc.removeprefix("www.") for x in ([r[0] for r in read] or hits)]
        return "\n".join(parts)[:6000], list(dict.fromkeys(sites))[:3]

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
            # 앞부분은 인사와 로고라 건너뛴다
            {"id": e["id"], "title": e.get("title") or "", "start": int(min(60, e["duration"] / 6)) if e["duration"] > 60 else 0}
            for e in entries
            if e.get("duration") and 15 <= e["duration"] <= 1500
        ]

    async def videos(self, query, names=()):
        """names(주제 이름들)가 제목에 있는 영상을 앞에 둔다."""
        found = await asyncio.to_thread(self._search_videos, query) if query else []
        return sorted(found, key=lambda v: -_fits(names, v["title"]) - _fits([query], v["title"]))[:5]
