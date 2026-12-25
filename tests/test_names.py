import sys; sys.path.insert(0, ".")
from media import confirm, pick_images, rename, verify_names
duo = ["듀오링고 후기", "듀오링고 한국어 서비스", "마케팅 고수 초록 부엉이", "듀오링고의 특징", "앱 추천"]
assert verify_names("주오링고 앱", duo) == {"주오링고": "듀오링고"}
assert verify_names("듀오링고 앱", duo) == {}
assert verify_names("키실 비하인드", ["비하인드 컷", "촬영 비하인드", "무신사 비하인드", "드라마 비하인드", "컨텐츠"]) is None
assert verify_names("카파도키아 열기구", ["카파도키아 열기구"] * 6) == {}
assert verify_names("게임 캐릭터 또니", ["게임 캐릭터 순위"] * 6) is None  # 검색에 나오지 않는 말이 섞여 있다
assert verify_names("파월과 연준", ["연준 파월 의장"] * 6) == {}  # 조사는 떼고 찾는다
assert rename({"title": "주오링고", "made": {"items": [{"name": "주오링고 앱"}]}, "common": True}, "주오링고", "듀오링고") == {"title": "듀오링고", "made": {"items": [{"name": "듀오링고 앱"}]}, "common": True}
assert pick_images(["파인애플 피자", "Hawaiian pizza"], [("a", "파인애플 사진"), ("https://i.ytimg.com/b", "파인애플 피자 먹방"), ("c", "Best Hawaiian Pizza")]) == ["c", "https://i.ytimg.com/b", "a"]
assert pick_images(["환율", "exchange rate"], [("a", "Dole Fruit Pouch Peach"), ("b", "늑대")]) == []  # 상관없는 사진을 띄우느니 비운다
videos = ["Remnant 2 Sold 1 Million Copies", "Short Gameplay Review - Remnant 2", "✔ 렘넌트 2 | 심플한 영상 리뷰", "소울라이크 램넌트2 완벽리뷰", "총 쏘는 다크소울"]
junk = ["Girl Middle Names that Start with A"] * 12
assert confirm("렘넌트 2", "Remnant 2", junk, videos) == {} == confirm("렘넌트 2", "", [], videos)  # 사진 검색이 엉뚱해도 영상에 있으면 진짜
assert confirm("렘런트 2", "Remnant 2", junk, videos) == {}  # 조금 잘못 들었어도 영어 이름이 맞으면 진짜
assert confirm("키실 비하인드", "", [], ["촬영 비하인드", "배그 모바일", "한강공원", "드라마 비하인드", "키 크는 법"]) is None
assert confirm("키실 비하인드", "", ["촬영 비하인드"] * 6, []) is None
assert verify_names("아무거나", []) == {}  # 검색이 실패했을 때는 판단하지 않는다
print("이름 확인 테스트 통과")
from brain import drop_invented
made = lambda: {"summary": "2024년에 시작", "items": [{"name": "a", "text": "금리 3.5%"}, {"name": "b", "text": "금리 9.9%"}, {"name": "c", "text": "쉬운 말"}]}
kept = drop_invented(made(), "기준금리는 3.5% 이다")
assert [i["name"] for i in kept["items"]] == ["a", "c"] and kept["summary"] == ""  # 자료에 없는 9.9와 2024는 빠진다
assert drop_invented(made(), "숫자 없는 자료")["items"] == []
print("지어낸 숫자 거르기 테스트 통과")

from app import is_central, same_topic
assert same_topic("카파도키아 열기구", "카파도키아 열기구 가격") and same_topic("밴쿠버", "벤쿠버") and same_topic("좀비 디펜스 2", "얼티밋 좀비 디펜스 2")
assert not same_topic("피자", "피자라면") and not same_topic("피자", "파인애플 피자") and not same_topic("환율", "관세")
lamb, duo = {"title": "양고기"}, {"title": "듀오링고 앱"}
assert not is_central(lamb, "양고기 새우 보고", None, 100)  # 한마디
assert is_central(lamb, "양고기 냄새 나잖아", (lamb, 95), 100)  # 이어진 화제
assert not is_central(lamb, "양고기 냄새 나잖아", (lamb, 60), 100)  # 너무 오래된 언급
assert not is_central(duo, "듀오링고 깔았어", (lamb, 95), 100)  # 다른 화제
assert is_central(duo, "듀오링고가 뭐야", None, 100)  # 물어봄
assert is_central({"title": "아이폰 17 vs 갤럭시 S25"}, "카메라는", ({"title": "아이폰 vs 갤럭시"}, 95), 100)
assert not is_central({"title": "라면 vs 우동"}, "우동", ({"title": "아이폰 vs 갤럭시"}, 95), 100)
from app import is_vague
for t in ("", "none", "게임 내 절벽 위치", "디스코드 서버", "날짜 계산", "서류 전형 결과", "저녁 메뉴", "엘리스님", "유튜버", "새해 목표"): assert is_vague({"title": t, "wiki": ""}), t
for t in ("오징어 게임", "게임보이", "듀오링고", "성과급", "손님", "마피아 게임"): assert not is_vague({"title": t, "wiki": ""}), t
assert is_vague({"title": "none", "wiki": "none"})
assert not is_vague({"title": "게임 오브 스론즈", "wiki": "게임 오브 스론즈"})
print("중심 화제 규칙 테스트 통과")

from brain import lookalikes
source = "아이폰 17 프로 맥스는 5,088mAh, 아이폰17 프로는 배터리가. GTX 1080 Ti 11GB, GTX 1080 title 8GB"
assert lookalikes("갤럭시 S26 울트라 vs 아이폰 17 프로", source) == ["아이폰 17 프로 맥스"]
assert lookalikes("아이폰 17 프로 vs 아이폰 17 프로 맥스", source) == [] and lookalikes("GTX 1080", source) == ["GTX 1080 Ti"]
print("비슷한 이름의 다른 모델 테스트 통과")

from app import App
a = App.__new__(App); a.clock = lambda: 1.0; a.lines, a.unseen, a.fresh, a.wake = [], 0, [], type("W", (), {"set": lambda s: None})()
a.hear("상대", "이거 잡아"); a.unseen = 0; a.fresh.clear()  # 여기까지 판단했다
a.hear("나", "응"); new = a.hear("상대", "이거 자바 버전 바꿔줘", again=True)
assert new == "버전 바꿔줘" and [l[1:] for l in a.lines] == [("나", "응", 0), ("상대", "이거 자바 버전 바꿔줘", 5)] and a.unseen == 2
a.hear("상대", "이거 자바 버전 바꿔줘 빨리", again=True)
assert a.unseen == 2 and a.lines[-1][3] == 5 and a.fresh == ["응", "버전 바꿔줘", "빨리"]
print("앞줄 바꾸기 테스트 통과")
