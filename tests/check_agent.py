"""에이전트 방식의 질문 횟수, 토큰, 주제 추적을 대본 대화로 잰다.
사용법: check_agent.py [stand-in|claude-haiku|claude-sonnet|codex|antigravity] [대화.txt]
stand-in은 같은 지시문을 로컬 AI에게 보내므로 구독 한도를 쓰지 않는다. 대화.txt는 한 줄에 "분:초 말"."""
import asyncio, re, sys, time
sys.path.insert(0, ".")
import app as m
from agent import PROMPT, AgentBrain, read_json
from brain import Brain

class StandIn(AgentBrain):
    def __init__(self):
        super().__init__("claude-haiku"); self.slot = 1; self.local = Brain(m.SERVER_EXE, m.MODEL)
    async def start(self, log=None): await self.local.start(m.DATA / "llama.log")
    async def ask(self, system, question):
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": question}], "temperature": 0, "max_tokens": 500,
                "id_slot": self.slot, "chat_template_kwargs": {"enable_thinking": False}}
        async with self.local.http.post(f"{self.local.base}/v1/chat/completions", json=body) as r: d = await r.json()
        self._count(d["usage"]["prompt_tokens"], 0, d["usage"]["completion_tokens"]); return read_json(d["choices"][0]["message"]["content"])
    async def close(self): await self.local.close()

def script():
    src = open("tests/check_topics.py", encoding="utf-8").read(); space = {}
    exec(src[src.index("TALKS = {}"):src.index("async def main")], space); at = 0
    for talk in space["TALKS"].values():
        for who, text, _ in talk: at += len(text) / 6 + .8; yield at, who, text
def record(path):
    for line in open(path, encoding="utf-8"):
        t, text = line.strip().split(" ", 1); mm, ss = t.split(":"); yield int(mm) * 60 + int(ss), "상대", text  # "+"로 시작하면 앞줄을 합쳐 다시 들은 것

async def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "stand-in"; lines = list(record(sys.argv[2]) if len(sys.argv) > 2 else script())
    a = m.App(); now = [0.0]; a.clock = lambda: now[0]; a.shown_at = -99.0; a.rewrite_board = lambda p: None
    m.DATA.mkdir(exist_ok=True); a.brain = StandIn() if name == "stand-in" else AgentBrain(name); await a.brain.start(); spent, shows = [], []
    real = a.brain.decide
    async def decide(*x):
        t = time.monotonic(); r = await real(*x); spent.append(time.monotonic() - t); return r
    a.brain.decide = decide
    def show(p):
        a.card = {"title": p["title"]}; a.shown_at = now[0]; shows.append(p["title"])
        print(f"★ {now[0]:.0f}초 [{p['title']}] {p['prefer']} | {p['made']['summary']} | {[i['name'] for i in p['made']['items']]}", flush=True)
    a.show = show; loop = asyncio.create_task(a.think_loop())
    for at, who, text in lines:
        now[0] = at; a.hear(who, text.removeprefix("+"), text.startswith("+"))
        for _ in range(3): await asyncio.sleep(0)
        while a.wake.is_set() or a.thinking:
            if loop.done(): loop.result()
            await asyncio.sleep(.005)
        if a.ai_error: print("실패:", a.ai_error); break
    loop.cancel(); u = a.brain.usage; hours = (lines[-1][0] - lines[0][0]) / 3600
    if spent: print(f"{hours * 60:.1f}분 대화, 말 {len(lines)}개 → 질문 {u['calls']}번, 전환 {len(shows)}번, 답 평균 {sum(spent) / len(spent):.1f}초. 1시간이면 질문 {u['calls'] / hours:.0f}번, 읽기 {u['input'] / hours:,.0f}(재사용 {u['cached'] / hours:,.0f}), 쓰기 {u['output'] / hours:,.0f}토큰")
    await a.brain.close()
if __name__ == "__main__": asyncio.run(main())
