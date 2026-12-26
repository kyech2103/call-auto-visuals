"""배치 파일에 한글이 있으면 cmd가 가끔 줄을 잘못 잘라 설치가 실패한다. 그래서 영문만 있는지 확인한다."""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
for bat in ROOT.glob("*.bat"):
    text = bat.read_bytes()
    assert text.isascii(), f"{bat.name}에 한글이 있습니다. messages 폴더로 옮기세요."
    used = re.findall(r"type (messages\\[\w.-]+)", text.decode())
    assert used and all((ROOT / m.replace("\\", "/")).read_text("utf-8").strip() for m in used), bat.name
print("배치 파일 시험 통과")
