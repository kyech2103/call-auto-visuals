"""한국어 음성 → 글자 (faster-whisper). NVIDIA 그래픽카드가 없으면 CPU로 한다."""
import os
import re
import sysconfig
from pathlib import Path

# pip로 받은 CUDA DLL을 ctranslate2가 찾을 수 있게 한다
_nvidia = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
for _bin in _nvidia.glob("*/bin"):
    os.add_dll_directory(str(_bin))
    os.environ["PATH"] = f"{_bin};{os.environ['PATH']}"

import numpy as np  # noqa: E402
from ctranslate2 import get_cuda_device_count  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

# 잡음이나 무음에서 Whisper가 지어내는 대표 문구 (유튜브 자막 학습의 흔적)
HALLUCINATION = re.compile(
    r"시청해\s*주셔서|구독과?\s*(,|좋아요|알림)|좋아요와?\s*구독|다음\s*영상에서|한글\s*자막|자막\s*(제공|by)|"
    r"MBC\s*뉴스|KBS\s*뉴스|이덕영입니다|thank(s| you) for watching|subtitles? by|amara\.org",
    re.I,
)


def is_garbage(text):
    if len(re.sub(r"[\W_]", "", text)) < 2 or HALLUCINATION.search(text):
        return True
    words = text.split()
    if len(words) >= 6 and len(set(words)) / len(words) < 0.3:  # meetily: 반복 비율 0.7 초과면 버림
        return True
    return bool(re.search(r"(.{1,6}?)\1{7,}", text))


RATE = 16000
TOGETHER = 16  # 이어진 말은 이만큼(초)까지 합쳐서 다시 듣는다
CONNECTED = 2  # 앞말이 끝나고 이만큼(초) 안에 시작했으면 이어진 말로 본다


class Transcriber:
    def __init__(self, model="large-v3-turbo", language="ko", device=None):
        self.language = language
        device = device or ("cuda" if get_cuda_device_count() else "cpu")
        self.beam = 5 if device == "cuda" else 1  # CPU에서는 조금 덜 정확해도 대화 속도를 따라가야 한다
        self.model = WhisperModel(model, device=device, compute_type="float16" if device == "cuda" else "int8")

        self.last = {}  # 화자 -> (소리, 글, 끝난 시각)

    def listen(self, source, audio, ended):
        """(글, 앞줄을 대신하는지). 말을 짧게 끊어 들으면 "자바 버전"이 "잡아 버전"이 된다.
        그래서 이어진 말은 앞 토막과 합쳐 다시 듣고, 앞줄을 더 정확한 글로 바꾼다."""
        text = ""
        before, said, until = self.last.get(source, (None, "", 0))
        gap = ended - len(audio) / RATE - until
        if said and gap < CONNECTED and (len(before) + len(audio)) / RATE <= TOGETHER:
            if gap < 0:  # 쉬지 않고 이어진 말은 앞 토막의 끝이 새 토막에 겹쳐 있다
                before = before[: max(0, len(before) + int(gap * RATE))]
            whole = np.concatenate([before, np.zeros(int(max(gap, 0) * RATE), np.float32), audio])
            text = self(whole)
            alone = "" if len(text) > len(said) * 1.15 else self(audio)
            if len(text) >= (len(said) + len(alone)) * 0.8:  # 합쳐 듣다가 말을 빠뜨렸으면 따로 들은 것을 쓴다
                self.last[source] = whole, text, ended
                return text, True
            text = alone
        text = text or self(audio)
        self.last[source] = audio, text, ended
        return text, False

    def __call__(self, audio):
        segments, _ = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=self.beam,
            condition_on_previous_text=False,
            without_timestamps=True,
            temperature=0.0,
        )
        text = " ".join(
            s.text.strip() for s in segments if not (s.no_speech_prob > 0.55 and s.avg_logprob < -0.7)
        ).strip()
        return "" if is_garbage(text) else text
