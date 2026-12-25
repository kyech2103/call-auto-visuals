"""에이전트 연결부의 규칙을 가짜 답으로 확인한다. 토큰을 쓰지 않는다."""
import sys
sys.path.insert(0, ".")
from agent import AgentBrain, explain_failure, read_json, to_plan

assert to_plan(read_json('{"keep":1}'))["action"] == "keep"
p = to_plan(read_json('네!\n```json\n{"title":"공매도","show":"explain","summary":"설명입니다.","items":[{"name":"a","text":"b"},{"name":"c","text":"d"}]}\n```'))
assert p["action"] == "switch" and p["image_query"] == "공매도" and len(p["made"]["items"]) == 2 and p["about"]
assert to_plan({"title": "A vs B", "show": "compare", "items": [{"name": "x", "a": "1", "b": "2"}] * 3})["made"]["items"] == []  # 비교할 이름이 없다
assert to_plan({"title": "라면", "show": "이상한값", "items": "글자", "common": True})["prefer"] == "image"
assert "한도" in explain_failure("antigravity", "RESOURCE_EXHAUSTED (code 429): Individual quota reached")
assert "로그인" in explain_failure("claude", "Failed to authenticate: this login reached its time limit")
from brain import Saver
broken = to_plan(read_json('{"title":"나나이모(Nanaimo)","ko":"나나이모 바","show":"image","summary":"캐나다 도시입니다.","items":[{"name":"a" "b"}'))
assert broken["title"] == "나나이모" and broken["image_query"] == "나나이모 바" and broken["action"] == "switch"  # 깨진 답에서도 건진다
s = Saver(enough=90, wait=12, least=25, gap=6, skip=True)
assert s.verdict(30, 3, False, False, 100) == "wait"  # 조금 말했다
assert s.verdict(30, 13, False, False, 110) == "ask"  # 시간이 지났다
assert s.verdict(200, 20, True, False, 113) == "wait"  # 방금 물었다
assert s.verdict(200, 20, False, True, 120) == "skip"  # 지금 화면 얘기를 계속한다
assert s.verdict(200, 20, False, True, 121) == "skip" and s.verdict(200, 20, False, True, 122) == "ask"  # 두 번 넘겼으면 묻는다
assert s.verdict(12, 1, True, True, 130) == "ask"  # "그게 뭐야?"
print("에이전트 연결부 테스트 통과")
