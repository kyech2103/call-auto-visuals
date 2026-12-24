import asyncio, sys, time
sys.path.insert(0, ".")
from media import Media
CASES=[("초롱아귀 심해어","anglerfish deep sea","심해 초롱아귀 영상","초롱아귀"),("사그라다 파밀리아 성당","Sagrada Familia","사그라다 파밀리아 내부","사그라다 파밀리아"),("하코네 오와쿠다니 검은 달걀","Owakudani black eggs","오와쿠다니 검은 달걀","오와쿠다니")]
async def pics(m,ko,en,ready):
    plan,urls=await m.look_up({"action":"switch","title":ko,"image_query":ko,"image_query_en":en}); await m.images(urls,ready)
async def main():
    m=Media()
    for ko,en,v,w in CASES:
        t=time.monotonic(); marks=[]
        async def ready(p): marks.append((len(p),round(time.monotonic()-t,1)))
        async def vid():
            r=await m.videos(v); return round(time.monotonic()-t,1), [x["title"][:30] for x in r]
        r=await asyncio.gather(pics(m,ko,en,ready),vid())
        print(ko,"| 이미지(개수,초)",marks,"| 영상",r[1])
    await m.close()
asyncio.run(main())
