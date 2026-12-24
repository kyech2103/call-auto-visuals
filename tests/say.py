"""시험용 서버(run_ui_only.py)에 대사를 차례로 넣는다: say.py "첫 줄" "둘째 줄" """
import sys, time, urllib.parse, urllib.request
for t in sys.argv[1:]:
    urllib.request.urlopen("http://127.0.0.1:8790/say?text=" + urllib.parse.quote(t), timeout=5).read()
    time.sleep(2)
