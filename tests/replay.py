"""실제 대화 녹음을 앱의 진짜 처리 과정(자르기 → 인식 → 판단)에 넣고 화면 전환 기록을 본다.
사용법: replay.py 파일 [시작분] [길이분] [--lines]   (이름 확인까지 하고 그림은 받지 않는다)"""
import asyncio, sys, time
sys.path.insert(0, ".")
import av, numpy as np
import app as m
from audio import BLOCK, RATE, Segmenter
from stt import Transcriber

def load(path, start, length):
    out, sampler = [], av.AudioResampler("flt", "mono", RATE)
    with av.open(path) as box:
        box.seek(int(start * 60 * av.time_base))
        total = 0
        for frame in box.decode(audio=0):
            for r in sampler.resample(frame):
                out.append(r.to_ndarray()[0]); total += len(out[-1])
            if total > length * 60 * RATE: break
    return np.concatenate(out).astype(np.float32)

async def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]; lines = "--lines" in sys.argv
    start = float(args[1]) if len(args) > 1 else 0; audio = load(args[0], start, float(args[2]) if len(args) > 2 else 5)
    a = m.App(); now = [0.0]; a.clock = lambda: now[0]; a.shown_at = -99.0
    stamp = lambda: f"{int(start + now[0] // 60):02d}:{int(now[0] % 60):02d}"
    shows, decided, lengths, spent = [], [], [], [0.0, 0.0]
    m.DATA.mkdir(exist_ok=True); a.brain = m.Brain(m.SERVER_EXE, m.MODEL); await a.brain.start(m.DATA / "llama.log"); stt = Transcriber()
    real = a.brain.decide
    async def decide(*x):
        t = time.monotonic(); r = await real(*x); spent[1] += time.monotonic() - t; decided.append(r["action"]); return r
    a.brain.decide = decide
    a.media = m.Media(); pending = []
    def show(plan):
        async def go():
            when, before = stamp(), a.card
            a.card = {"title": plan["title"]}; a.shown_at = now[0]
            found = await a.media.look_up(plan)
            if not found: a.card = before; print(f"  ✕ {when} 없는 이름이라 버림 [{plan['title']}]", flush=True); return
            p = found[0]; a.card = {"title": p["title"]}
            if before and before["title"] == p["title"]: return
            shows.append(now[0]); print(f"  ★ {when} {p['kind']} {p['action']} [{p['title']}] {p["about"]} ({p["prefer"]})", flush=True)
        pending.append(asyncio.ensure_future(go()))
    a.show = show; a.rewrite_board = lambda plan: None
    thinker = asyncio.create_task(a.think_loop()); seg = Segmenter(); n = 0
    for i in range(0, len(audio) - BLOCK, BLOCK):
        now[0] = i / RATE; piece = seg.feed(audio[i:i + BLOCK])
        if piece is None: continue
        lengths.append(len(piece) / RATE)
        t = time.monotonic(); text, again = stt.listen("others", piece, now[0] + BLOCK / RATE); spent[0] += time.monotonic() - t
        if not text: continue
        n += 1
        if lines: print(f"{stamp()} {text}", flush=True)
        before = len(decided); a.add_line("others", text, again=again)
        for _ in range(3): await asyncio.sleep(0)
        while a.wake.is_set() or getattr(a, "thinking", False):
            if thinker.done(): thinker.result()
            await asyncio.sleep(0.01)
        if pending: await asyncio.gather(*pending); pending.clear()
    thinker.cancel()
    mins = len(audio) / RATE / 60
    print(f"{mins:.1f}분: 말 {n}개, 판단 {len(decided)}번, 화면 전환 {len(shows)}번(분당 {len(shows)/mins:.1f}), 인식 {spent[0]:.0f}초, 판단 {spent[1]:.0f}초, 한 토막 평균 {np.mean(lengths):.1f}초 최대 {max(lengths):.1f}초")
    await a.brain.close(); await a.media.close()
asyncio.run(main())
