"""실제 캡처 50장의 옵션 수치(변동옵) 회귀 테스트. 화면 판독 없이 판정만 다시 돌린다 (몇 초).

정답표(expected_state.json)는 종류·이름·상태만 보고 옵션 수치·등급은 보지 않는다 → 그 사이 틀린 수치가 98/98 뒤에 숨었다
(2026-12-13 적대 리뷰: 키라의 수호자 기본 방어력 154 를 옵션으로 읽어 '하급', 영혼의 모드 메모 '25~35'를 내 시전 속도로).
입력은 fixtures/rolls_real.json (리뷰가 저장 캡처에서 뽑은 describe 입력과 정답 수치).

사용:  python tools/overlay/tests/t_rolls_real.py
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import apppaths  # noqa: E402

apppaths.log = lambda m: None
import match  # noqa: E402

data = json.loads((HERE / "fixtures" / "rolls_real.json").read_text(encoding="utf-8"))["cases"]
m = match.Matcher()
bad = 0
for name, c in data.items():
    m.last = None
    colors = [tuple(x) if x else None for x in c["colors"]]
    m.describe(c["rows"], colors, c["extra"], c["alts"])
    got = m.last or {}
    why = []
    if (got.get("kind"), got.get("ko")) != (c["kind"], c["ko"]):
        why.append(f"아이템 {got.get('kind')} {got.get('ko')} ≠ {c['kind']} {c['ko']}")
    elif got.get("mine") != c["mine"]:
        why.append(f"옵션 수치 {got.get('mine')} ≠ {c['mine']}")
    if why:
        bad += 1
        print(f"X {name}: {'; '.join(why)}")
# 리뷰가 짚은 두 가지는 따로 한 번 더 (정답 자료가 바뀌어도 이것만은 지킨다)
kira = data["20261128-142715"]["mine"]
spirit = data["20261124-132856"]["mine"]
for ok, what in ((kira.get("방어력 %+d") == 109, "키라의 수호자 방어력 +109 (기본 방어력 154 가 아님)"),
                 (spirit.get("시전 속도 %+d%%") != 25, "영혼 시전 속도가 모드 메모의 25 가 아님")):
    if not ok:
        bad += 1
    print(("OK " if ok else "X  ") + what)
# 2026-12-13 적대 리뷰(Fable)의 합성 사례: 이름 판정이 다른 아이템으로 확정되던 것들
W, U = (125, 124, 124), (181, 166, 122)
SYN = [
    ("정확히 읽은 다이아몬드 보우는 보석 '다이아몬드'가 아니다", ["다이아몬드 보우", "양손 피해: 23 ~ 55", "홈 있음 (4)"], [W, W, W],
     lambda t, l: l and l.get("ko") == "다이아몬드 보우"),
    ("미확인 금색 '마울'은 유니크 '망울'로 짐작하지 않는다", ["마울", "양손 피해: 30 ~ 70", "미확인"], [U, W, (200, 60, 60)],
     lambda t, l: not (l and l.get("ko") == "망울")),
    ("이름 줄 없이 룬 글자 한 자 틀림('탈주을오르트앰')은 흰템으로 확정하지 않는다",
     ["모너크", "'탈주을오르트앰'", "방어력: 150", "홈 있음 (4)"], [W, U, W, W], lambda t, l: not t.startswith("[흰템]")),
    ("흰템 위에 못 알아본 이름 줄이 있으면 확정하지 않는다", ["(영은)", "모너크", "방어력: 150", "홈 있음 (4)"], [U, W, W, W],
     lambda t, l: not t.startswith("[흰템]")),
    ("홈 표가 (4)·(3)으로 갈리면 홈 수 못 읽음", ["모너크", "방어력: 150", "홈 있음 (4)", "홈 있음 (3)"], [W, W, W, W],
     lambda t, l: "홈 수 못 읽음" in t),
    ("'흠 있옴 (4)'를 0솟으로 단정하지 않는다", ["쓰레셔", "양손 피해: 12 ~ 141", "흠 있옴 (4)"], [W, W, W],
     lambda t, l: "(0솟)" not in t),
    ("진짜 흰템 4솟 모너크는 그대로", ["모너크", "방어력: 150", "필요 힘: 156", "홈 있음 (4)"], [W, W, W, W],
     lambda t, l: t.startswith("[흰템] 모너크 (4솟)")),
]
for what, rows, cols, ok in SYN:
    m.last = None
    text = m.describe(rows, cols, (), [[] for _ in rows])
    good = bool(ok(text, m.last))
    bad += not good
    print(("OK " if good else "X  ") + what + ("" if good else f" → {text.splitlines()[0][:60]}"))
import prices  # noqa: E402
cat, al = prices.build_catalog()
for title, want, what in (("무형의 날붙이 팝니다", ("Ethereal Edge", "감정"), "제목 '무형의 날붙이'는 에테가 아니다"),
                          ("퍼다작 유니크 자카룸 ㅍㅍ", None, "'X작'(X를 박은 장비) 글은 룬·보석 거래가 아니다"),
                          ("베르 싸게 시작", ("Ber Rune", ""), "'시작'의 '작'은 'X작'이 아니다")):
    got = prices.parse(title, cat, al)
    good = (got[:2] if got else None) == want
    bad += not good
    print(("OK " if good else "X  ") + what + ("" if good else f" → {got}"))
total = len(data) + len(SYN) + 3
print(f"{total - bad}/{total}" if bad else f"통과 (실제 {len(data)}건 + 합성 {len(SYN) + 3}건)")
sys.exit(1 if bad else 0)
