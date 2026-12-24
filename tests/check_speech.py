"""합성 음성을 (1) 발화 자르기+인식에 직접 넣고 (2) 작은 소리로 스피커에 틀어 loopback으로 잡아 본다."""
import sys, time, wave, threading
sys.path.insert(0, ".")
import numpy as np, soundcard as sc
from audio import Segmenter, Capture, BLOCK, RATE
from stt import Transcriber
def load(n):
    with wave.open(f"tests/wav/{n}.wav") as w: return np.frombuffer(w.readframes(w.getnframes()),np.int16).astype(np.float32)/32768
t=time.monotonic(); stt=Transcriber(); print("모델 로딩",round(time.monotonic()-t,1),"초")
gap=np.zeros(RATE,np.float32); clip=np.concatenate([gap,load(1),gap,load(2),gap,load(3),gap])
seg=Segmenter(); cost=[]
for i in range(0,len(clip)-BLOCK,BLOCK):
    t=time.monotonic(); a=seg.feed(clip[i:i+BLOCK]); cost.append(time.monotonic()-t)
    if a is not None:
        t=time.monotonic(); x=stt(a); print(f"[직접] {len(a)/RATE:.1f}초 음성 → {time.monotonic()-t:.2f}초: {x}")
print("VAD 블록당 ms",round(1000*np.mean(cost),1))
rng=np.random.default_rng(0)
print("[잡음]",repr(stt((rng.normal(0,.01,RATE*3)).astype(np.float32))))
got=[]; c=Capture("others",lambda s,a:got.append(a)); c.start(); time.sleep(1.5)
sc.default_speaker().play(np.concatenate([load(2),gap])*0.06,samplerate=RATE); time.sleep(1)
print("[스피커 캡처]",c.device_name,c.error,[stt(a) for a in got])
