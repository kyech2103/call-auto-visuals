"""소리 캡처 + 발화 단위로 자르기.

- others: 스피커로 나가는 소리(통화 상대방 음성)를 WASAPI loopback으로 캡처
- me: 내 마이크

끊는 기준은 RealtimeSTT(무음 0.6초, 최소 0.5초)와 meetily(Silero 0.50/0.35,
앞쪽 여유 0.3초, 최소 발화 0.25초)의 값을 따른다.
"""
import threading
import time
import warnings

import numpy as np
import soundcard as sc
from faster_whisper.vad import get_vad_model

RATE = 16000
FRAME = 512  # Silero가 요구하는 프레임 크기 (32ms)
BLOCK = FRAME * 4  # 128ms씩 읽는다
FRAME_SEC = FRAME / RATE

warnings.filterwarnings("ignore", category=sc.SoundcardRuntimeWarning)


class Segmenter:
    """오디오 블록을 받아 완성된 발화(np.float32)를 돌려준다."""

    START, STOP = 0.50, 0.35
    SILENCE = 0.6
    MIN_SPEECH = 0.25
    PRE_ROLL = 0.5
    # 여럿이 쉬지 않고 떠들면 0.6초 틈이 거의 없다. 3초가 넘으면 숨 쉬는 틈에서도 끊어 화면이 따라가게 한다.
    # 짧게 끊어 틀리게 들은 말은 stt.py가 앞말과 합쳐 다시 듣고 바로잡는다
    LONG, SHORT_SILENCE = 3.0, 0.2
    MAX_LEN = 6.0

    def __init__(self):
        self.vad = get_vad_model()
        self.history = np.zeros(RATE, np.float32)  # VAD 워밍업용 직전 1초
        self.pre = np.zeros(0, np.float32)
        self._reset()

    def _reset(self):
        self.active = False
        self.chunks = []
        self.length = self.speech = self.silence = 0.0

    def _probs(self, block):
        window = np.concatenate([self.history, block])
        window = window[len(window) % FRAME:]
        self.history = window[-RATE:]
        return np.asarray(self.vad(window)).reshape(-1)[-(len(block) // FRAME):]

    def feed(self, block):
        for p in self._probs(block):
            if p >= self.START or (self.active and p >= self.STOP):
                self.speech += FRAME_SEC
                self.silence = 0.0
                if not self.active:
                    self.active = True
                    self.chunks = [self.pre]
            elif self.active:
                self.silence += FRAME_SEC
        if not self.active:
            self.speech = 0.0
            self.pre = np.concatenate([self.pre, block])[-int(self.PRE_ROLL * RATE):]
            return None
        self.chunks.append(block)
        self.length += len(block) / RATE
        enough = self.SILENCE if self.length < self.LONG else self.SHORT_SILENCE
        if self.silence < enough and self.length < self.MAX_LEN:
            return None
        audio = np.concatenate(self.chunks)
        long_enough = self.speech >= self.MIN_SPEECH
        self.pre = audio[-int(self.PRE_ROLL * RATE):] if self.silence < enough else np.zeros(0, np.float32)
        self._reset()
        return audio if long_enough else None


class Louder:
    """윈도우 볼륨을 낮추면 상대방 음성도 작게 들어온다. 최근에 가장 컸던 소리를 기준으로 키워 준다."""

    def __init__(self):
        self.peak = 0.0

    def __call__(self, block):
        now = float(np.abs(block).max())
        if now > 1e-4:  # 아무 소리도 없는 동안에는 기준을 바꾸지 않는다
            self.peak = max(now, self.peak * 0.998)  # 약 45초에 반으로
        return block * min(60.0, max(1.0, 0.4 / self.peak)) if self.peak else block


def list_devices():
    return {
        "others": [{"id": s.id, "name": s.name} for s in sc.all_speakers()],
        "me": [{"id": m.id, "name": m.name} for m in sc.all_microphones()],
    }


class Capture(threading.Thread):
    """기기 하나를 계속 녹음한다. 기본 기기가 바뀌거나 뽑히면 알아서 다시 연다."""

    def __init__(self, source, on_speech, device_id=None, enabled=True):
        super().__init__(daemon=True, name=f"capture-{source}")
        self.source, self.on_speech = source, on_speech
        self.device_id, self.enabled = device_id, enabled
        self.level = 0.0
        self.error = None
        self.device_name = None

    def _device(self):
        if self.source == "me":
            return sc.get_microphone(self.device_id) if self.device_id else sc.default_microphone()
        speaker = sc.get_speaker(self.device_id) if self.device_id else sc.default_speaker()
        return sc.get_microphone(speaker.id, include_loopback=True)

    def run(self):
        while True:
            if not self.enabled:
                self.level, self.error = 0.0, None
                time.sleep(0.3)
                continue
            try:
                self._record()
                self.error = None
            except Exception as e:  # 기기 분리, 절전 복귀 등
                self.error, self.level = f"{type(e).__name__}: {e}", 0.0
                time.sleep(2)

    def _record(self):
        device = self._device()
        self.device_name = device.name
        segmenter = Segmenter()
        louder = Louder() if self.source == "others" else lambda block: block  # 마이크는 그대로. 키우면 방 안의 다른 소리까지 들린다
        checked = time.monotonic()
        with device.recorder(samplerate=RATE, channels=1, blocksize=BLOCK) as rec:
            self.error = None
            while self.enabled:
                block = rec.record(numframes=BLOCK)[:, 0].astype(np.float32)
                self.level = float(np.sqrt(np.mean(block**2)))
                audio = segmenter.feed(louder(block))
                if audio is not None:
                    self.on_speech(self.source, audio)
                if time.monotonic() - checked > 3:
                    checked = time.monotonic()
                    if self._device().id != device.id:
                        return
