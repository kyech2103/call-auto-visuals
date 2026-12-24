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


class Transcriber:
    def __init__(self, model="large-v3-turbo", language="ko", device=None):
        self.language = language
        device = device or ("cuda" if get_cuda_device_count() else "cpu")
        self.beam = 5 if device == "cuda" else 1  # CPU에서는 조금 덜 정확해도 대화 속도를 따라가야 한다
        self.model = WhisperModel(model, device=device, compute_type="float16" if device == "cuda" else "int8")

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
