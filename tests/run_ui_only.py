"""소리 없이 AI와 화면만 켠다. 대화는 http://127.0.0.1:8790/say?text=... 로 넣는다."""
import asyncio, logging, sys
from types import SimpleNamespace
sys.path.insert(0, ".")
import app as m
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
m.Transcriber = lambda: None
holder, make = [], m.App
def App():
    holder.append(make()); return holder[0]
m.App = App
async def say(request):
    holder[0].add_line("others", request.query["text"]); return m.web.Response(text="ok")
real = m.web.Application
def Application(*a, **k):
    x = real(*a, **k); x.router.add_get("/say", say); return x
m.web.Application = Application
asyncio.run(m.main(SimpleNamespace(no_window=True, no_audio=True)))
