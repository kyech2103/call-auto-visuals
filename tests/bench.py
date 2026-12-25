"""실제 통화 글로 주제 추적을 채점한다. 사용법: bench.py local|stand-in|claude-haiku <글 폴더> [-v] [녹음 시작 끝]   (글은 "분:초 말" 한 줄씩, 정답은 gold.py)
진짜 에이전트는 구독 한도를 쓰므로 "JCLQ-MfTk5g 7:45 12:45"처럼 한 구간만 잴 수 있다.
시간을 아끼려고 녹음 3개를 반씩 잘라 6개를 한 서버에서 동시에 돌린다. 그래서 답 하나의 속도는 여기 말고 check_topics.py로 잰다."""
import asyncio, re, subprocess, sys, time
from pathlib import Path
sys.path[:0] = [".", "tests"]
import aiohttp
import app as m
from media import Media
from brain import Brain
from check_agent import StandIn, record
from agent import AGENTS, AgentBrain
from gold import GOLD, END, t as clock

kinds = {}  # 제목 -> 흔한 말인지, 무엇으로 보여 줄지 (자세히 볼 때만 쓴다)
EARLY = 10  # 정답의 시작은 말을 길게 끊어 받아쓰던 때의 시각이라, 짧게 끊는 지금은 그보다 몇 초 먼저 뜬다
notes = []
LATE = 15  # 주제가 끝나고 이만큼 안에 떠도 맞은 것으로 본다

async def run(name, first, last, mode, slot, folder, media):
    lines, now, shows = list(record(folder / f"{name}.txt")), [0.0], []
    a = m.App(); a.clock = lambda: now[0]; a.shown_at = -99.0; a.rewrite_board = lambda p: None
    b = a.brain = AgentBrain(mode) if mode in AGENTS else StandIn() if mode == "stand-in" else Brain(m.SERVER_EXE, m.MODEL)
    b.slot = slot; await b.start(m.DATA / "llama.log")
    b.usage.update(dict.fromkeys(b.usage, 0))
    checks = []
    for _, w, x in lines[:first][-20:]: a.hear(w, x.removeprefix("+"), x.startswith("+"))  # 중간부터 잴 때는 앞의 말을 들은 상태에서 시작한다
    a.unseen = 0; a.fresh.clear(); lines = lines[first:last]
    async def check(p, before):  # 진짜 프로그램처럼 검색에 나오는 이름일 때만 띄운다
        found = await media.look_up(p)
        if found: a.card = {"title": found[0]["title"]}; shows.append((now[0], found[0]["title"])); kinds[found[0]["title"]] = f"{p['kind']} {p['prefer']}"
        else: a.card = before
    def show(p): before, a.card, a.shown_at = a.card, {"title": p["title"]}, now[0]; checks.append(asyncio.ensure_future(check(p, before)))
    decide = b.decide
    async def noted(current, older, new):  # 자세히 볼 때, 화면이 안 바뀐 이유도 알 수 있게 판단을 모두 적어 둔다
        r = await decide(current, older, new)
        notes.append((name, now[0], current, r["kind"], r.get("focus"), r["action"], r["title"], r["about"], " / ".join(x for _, x in new)[-90:]))
        return r
    b.decide = noted
    a.show = show; loop = asyncio.create_task(a.think_loop())
    for at, who, text in lines:
        now[0] = at; a.hear(who, text.removeprefix("+"), text.startswith("+"))
        for _ in range(3): await asyncio.sleep(0)
        while a.wake.is_set() or a.thinking:
            if loop.done(): loop.result()
            await asyncio.sleep(.003)
        while checks: await checks.pop()
        if a.ai_error: break  # 로그인이나 한도 문제면 더 묻지 않는다
    loop.cancel(); await b.close()
    if a.ai_error: print("멈춤:", a.ai_error)
    return name, lines[-1][0] - lines[0][0], shows, b.usage

def grade(name, shows, verbose, start, end):
    gold = [r for r in GOLD[name] if start <= r[0] and r[1] <= end]
    fits = lambda title, row: bool(re.search(row[2], title, re.I))
    hit, delays, wrong = 0, [], []
    for row in (r for r in gold if r[3]):
        # 앞서 뜬 화면이 아직 떠 있어도 그 주제를 보여 주는 중이다
        first = [max(t, row[0]) for t, title in shows if row[0] - EARLY <= t <= row[1] + LATE and fits(title, row)]
        before = [title for t, title in shows if t < row[0]][-1:]
        if before and fits(before[0], row): first = [row[0]]
        if first: hit += 1; delays.append(first[0] - row[0])
        elif verbose: print(f"   놓침 {row[0] // 60}:{row[0] % 60:02} {row[2]}")
    for t, title in shows:
        good = any(r[0] - EARLY <= t <= r[1] + LATE and fits(title, r) for r in GOLD[name])
        if not good: wrong.append(title)
        if verbose: print(f"   {'O' if good else 'X'} {t // 60:.0f}:{t % 60:02.0f} {title} ({kinds.get(title)})")
    side = [r for r in gold if not r[3]]  # 꼭은 아닌 주제까지 얼마나 따라가는지. 민감할수록 높다
    follow = sum(any(r[0] - EARLY <= t <= r[1] + LATE and fits(title, r) for t, title in shows) for r in side)
    return hit, sum(r[3] for r in gold), delays, wrong, follow, len(side)

async def main():
    mode, folder, *part = [x for x in sys.argv[1:] if x != "-v"]; folder, verbose = Path(folder), "-v" in sys.argv
    spans = {part[0]: (clock(part[1]), clock(part[2]))} if part else {n: (0, END.get(n, 1e9)) for n in GOLD if (folder / f"{n}.txt").exists()}; jobs = []
    for name, (start, end) in spans.items():
        at = [t for t, _, _ in record(folder / f"{name}.txt")]; a, z = sum(t < start for t in at), sum(t <= end for t in at); mid = (a + z) // 2
        jobs += [(name, a, mid), (name, mid, z)]
    server = None if mode in AGENTS else subprocess.Popen([m.SERVER_EXE, "-m", m.MODEL, "--port", "8791", "-ngl", "99", "-c", "27648", "--parallel", "6", "--reasoning", "off", "--no-ui", "--cache-ram", "0"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with aiohttp.ClientSession() as http:
            for _ in range(120 if server else 0):
                try:
                    async with http.get("http://127.0.0.1:8791/health") as r:
                        if r.status == 200: break
                except aiohttp.ClientError: pass
                await asyncio.sleep(.5)
        media = Media(); started = time.monotonic(); done = await asyncio.gather(*(run(*job, mode, i, folder, media) for i, job in enumerate(jobs))); await media.close()
    finally: server and server.terminate()
    hits = musts = shown = extra = sides = 0; delays, wrong, use, secs = [], [], {}, 0
    for (name, long1, early, use1), (_, long2, late, use2) in zip(done[::2], done[1::2]):
        length, shows, usage = long1 + long2, early + late, {k: use1[k] + use2[k] for k in use1}
        if verbose: print(name)
        h, n, d, w, f, k = grade(name, shows, verbose, *spans[name])
        hits += h; musts += n; delays += d; wrong += w; shown += len(shows); extra += f; sides += k; secs += length
        for k, v in usage.items(): use[k] = use.get(k, 0) + v
    if verbose: (folder / "판단.txt").write_text("\n".join(f"{n} {t // 60:.0f}:{t % 60:02.0f} [{c}] {' '.join(map(str, r))}" for n, t, c, *r in sorted(notes, key=lambda x: x[:2])), encoding="utf-8")
    per = lambda v: v / secs * 3600
    print(f"[{mode}] 통화 {secs / 60:.0f}분 · 중심 주제 {hits}/{musts} 맞힘 · 가벼운 주제 {extra}/{sides} 따라감 · 화면 {shown}번 중 오답 {len(wrong)}번 {wrong}")
    print(f"  뜨기까지 평균 {sum(delays) / max(1, len(delays)):.0f}초 · 1시간에 질문 {per(use['calls']):.0f}번, 읽기 {per(use['input']):,.0f}(재사용 {per(use['cached']):,.0f}), 쓰기 {per(use['output']):,.0f}토큰 · 시험 {time.monotonic() - started:.0f}초")
if __name__ == "__main__": asyncio.run(main())
