"""합성 대화를 스피커로 작게 튼다. 앱을 켜 둔 상태에서 실행. 사용법: play.py 1 2 4 5"""
import sys, time, wave
import numpy as np, soundcard as sc
for n in sys.argv[1:]:
    with wave.open(f"tests/wav/{n}.wav") as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    sc.default_speaker().play(a * 0.06, samplerate=16000); print(time.strftime("%H:%M:%S"), "재생 끝", n, flush=True); time.sleep(6)
