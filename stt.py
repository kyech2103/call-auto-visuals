"""한국어 음성 → 글자 (transcribe.cpp로 돌리는 Cohere Transcribe 2.0). 그래픽카드가 없으면 CPU로 한다."""
import re
from pathlib import Path

import numpy as np
import transcribe_cpp
from huggingface_hub import hf_hub_download

FOLDER = Path.home() / ".talk-visuals" / "models" / "cohere-transcribe-2.0"
COHERE = "handy-computer/cohere-transcribe-2.0-gguf", "cohere-transcribe-2.0-Q8_0.gguf"
VERSION = "c5ee570b152bafdede71a08da15a10526d889209"  # 시험해 본 그 파일만 받는다
ROOM = 5e9  # 모델이 쓰는 그래픽 메모리는 약 2.5GB. 이보다 작은 카드에서는 다른 프로그램과 다투므로 CPU를 쓴다

# 음성 인식 모델이 잡음이나 무음에서 지어내는 대표 문구 (유튜브 자막 학습의 흔적)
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


def graphics_card():
    """음성 모델을 올릴 그래픽카드. 없으면 None."""
    return next((d for d in transcribe_cpp.backends() if d.device_type == "gpu" and d.memory_total > ROOM), None)


def download():
    path = FOLDER / COHERE[1]
    if not path.exists():  # 다 받은 뒤에야 이 이름으로 바뀌므로, 있으면 온전한 파일이다
        print("음성 인식 모델(2.4GB)을 받습니다. 처음 한 번만 받습니다.", flush=True)
        hf_hub_download(*COHERE, revision=VERSION, local_dir=FOLDER)
    return path


class Transcriber:
    def __init__(self):
        path, card = download(), graphics_card()
        try:
            self._load(path, card or self._cpu())
        except transcribe_cpp.errors.TranscribeError as e:
            if not card:
                raise
            print(f"그래픽카드로 음성 인식을 시작하지 못해 CPU로 합니다: {e!r}", flush=True)
            self._load(path, self._cpu())
        self.last = {}  # 화자 -> (소리, 글, 끝난 시각)

    @staticmethod
    def _cpu():
        return next(d for d in transcribe_cpp.backends() if d.device_type == "cpu")

    def _load(self, path, device):
        self.model = transcribe_cpp.Model(path, device=device)
        self.session = self.model.session()
        self.session.run(np.zeros(RATE, np.float32), language="ko")  # 첫 실행은 준비 때문에 느리므로 미리 한 번 돌린다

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
        try:
            text = self.session.run(audio, language="ko").text
        except transcribe_cpp.errors.OutputTruncated as e:  # 알아듣기 힘든 소리에서 같은 말을 끝없이 되풀이한 경우. is_garbage가 거른다
            text = e.partial_result.text if e.partial_result else ""
        text = text.strip()
        return "" if is_garbage(text) else text
