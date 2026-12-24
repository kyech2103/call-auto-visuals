import sys; sys.path.insert(0, ".")
from media import verify_names
duo = ["듀오링고 후기", "듀오링고 한국어 서비스", "마케팅 고수 초록 부엉이", "듀오링고의 특징", "앱 추천"]
assert verify_names("주오링고 앱", duo) == {"주오링고": "듀오링고"}
assert verify_names("듀오링고 앱", duo) == {}
assert verify_names("키실 비하인드", ["비하인드 컷", "촬영 비하인드", "무신사 비하인드", "드라마 비하인드", "컨텐츠"]) is None
assert verify_names("카파도키아 열기구 체험", ["카파도키아 열기구"] * 6) == {}  # 핵심 이름이 확인되면 나머지 말은 봐준다
assert verify_names("아무거나", []) == {}  # 검색이 실패했을 때는 판단하지 않는다
print("이름 확인 테스트 통과")
from brain import drop_invented
made = lambda: {"summary": "2024년에 시작", "items": [{"name": "a", "text": "금리 3.5%"}, {"name": "b", "text": "금리 9.9%"}, {"name": "c", "text": "쉬운 말"}]}
kept = drop_invented(made(), "기준금리는 3.5% 이다")
assert [i["name"] for i in kept["items"]] == ["a", "c"] and kept["summary"] == ""  # 자료에 없는 9.9와 2024는 빠진다
assert drop_invented(made(), "숫자 없는 자료")["items"] == []
print("지어낸 숫자 거르기 테스트 통과")

from app import is_central
lamb, duo = {"title": "양고기"}, {"title": "듀오링고 앱"}
assert not is_central(lamb, "양고기 새우 보고", None, 100)  # 한마디
assert is_central(lamb, "양고기 냄새 나잖아", (lamb, 95), 100)  # 이어진 화제
assert not is_central(lamb, "양고기 냄새 나잖아", (lamb, 60), 100)  # 너무 오래된 언급
assert not is_central(duo, "듀오링고 깔았어", (lamb, 95), 100)  # 다른 화제
assert is_central(duo, "듀오링고가 뭐야", None, 100)  # 물어봄
assert is_central({"title": "아이폰 17 vs 갤럭시 S25"}, "카메라는", ({"title": "아이폰 vs 갤럭시"}, 95), 100)
assert not is_central({"title": "라면 vs 우동"}, "우동", ({"title": "아이폰 vs 갤럭시"}, 95), 100)
print("중심 화제 규칙 테스트 통과")
