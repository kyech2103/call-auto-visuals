"""로컬 AI에 필요한 것을 한 번에 받는다. install-local-ai.bat이 실행한다. 이미 있는 것은 건너뛰고, 끊기면 다시 실행하면 된다."""
import hashlib
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

from huggingface_hub import hf_hub_download

import stt
from app import DATA, MODEL, SERVER_EXE

LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13689/"
ZIPS = {  # 파일 이름: 깃허브가 알려 준 sha256. llama-server.exe가 든 것을 마지막에 풀어야, 중간에 끊겨도 다 된 것으로 착각하지 않는다
    "cudart-llama-bin-win-cuda-13.5-x64.zip": "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba",
    "llama-b13689-bin-win-cuda-13.5-x64.zip": "1d14fe71d320c65f087c172f346000b0af7f900ca834d7ffbdfdbfbcbf537889",
}
GEMMA = "unsloth/gemma-4-12b-it-GGUF", "gemma-4-12b-it-Q4_K_M.gguf"
GEMMA_VERSION = "fc034cfff751157913579611efad8462ac1be606"
VRAM = 11.5e9  # "12GB" 카드가 알려 주는 크기는 12e9보다 조금 작을 수 있다
DISK = 12e9


def get_llama(folder):
    """받은 파일이 원본과 같을 때만 푼다."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, digest in ZIPS.items():
        print("받는 중:", name, flush=True)
        path = folder / name
        with urllib.request.urlopen(LLAMA + name, timeout=60) as r, open(path, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        with open(path, "rb") as f:
            same = hashlib.file_digest(f, "sha256").hexdigest() == digest
        if not same:
            path.unlink()
            sys.exit(f"받은 파일이 원본과 다릅니다. 다시 실행해 주세요: {name}")
        with zipfile.ZipFile(path) as z:
            z.extractall(folder)
        path.unlink()


def main():
    card = stt.graphics_card()
    if not card or "NVIDIA" not in card.description or card.memory_total < VRAM:
        sys.exit(f"로컬 AI에는 VRAM 12GB 이상인 NVIDIA 그래픽카드가 필요합니다. 찾은 것: {card and card.description}\n"
                 "이 PC에서는 설치 없이 start.bat을 켜고, 설정에서 클로드 코드, 코덱스, 안티그래비티 중 하나를 고르세요.")
    if not Path(MODEL).exists() and shutil.disk_usage(Path.home()).free < DISK:
        sys.exit("디스크 여유 공간이 12GB 이상 필요합니다.")
    if not Path(SERVER_EXE).exists():
        get_llama(DATA / "llama.cpp")
    if not Path(MODEL).exists():
        print("주제 판단 모델(7.1GB)을 받습니다.", flush=True)
        hf_hub_download(*GEMMA, revision=GEMMA_VERSION, local_dir=DATA)
    stt.download()
    print("\n설치가 끝났습니다. start.bat을 실행하세요.")


if __name__ == "__main__":
    main()
