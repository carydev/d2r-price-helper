"""옵션 대조·제목 숫자 읽기·팝업 판정 테스트 (캡처 없이, 게임 원본 범위표로 툴팁 줄을 만들어 넣는다).

사용:  python tools/overlay/tests/t_rolls.py
확인하는 것
1. 툴팁 줄(판독 오타를 섞은 것) → 변동옵 수치를 정확히 읽는가, 범위 안 비율이 맞는가
2. 다른 아이템의 줄을 넣으면 '이 아이템이 아닐 수 있음'으로 거르는가
3. 거래 글 제목의 숫자를 옳은 옵션에 맞추는가
4. 팝업: 룬워드 이름을 잘못 읽어도 흰템 내역을 보여 주지 않는가 / 대표 가격 한 줄이 남아 있지 않은가
끝나면 맞은 수/전체를 찍고, 틀린 것이 있으면 종료 코드 1.
"""
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import rolls as R  # noqa: E402

ok = n = 0


def check(name, cond, detail=""):
    global ok, n
    n += 1
    ok += bool(cond)
    if not cond:
        print(f"X {name} {detail}", flush=True)


NOISE = [("+", "*"), ("+", "田"), ("1", "I"), ("모", "꼬"), ("0", "O"), ("력", "럭")]


def noisy(text, rnd):
    for a, b in NOISE:
        if a in text and rnd.random() < 0.3:
            text = text.replace(a, b, 1)
    if rnd.random() < 0.3:
        text = text.replace(" ", "")
    return text


def tooltip(d, rnd, pick=None):
    """아이템 정의 → (판독 줄 목록, 넣은 변동옵 수치 {줄 번호: 값})."""
    rows, chosen = [[d["ko"]], [d.get("base_ko") or "베이스"]], {}
    for i, ln in enumerate(d["lines"]):
        if ln.get("note") == "perlevel":
            rows.append([noisy(R.show_value(ln, [rnd.randint(20, 90)]), rnd)])
            continue
        vals = []
        for j, (lo, hi) in enumerate(ln.get("v") or []):
            x = (pick or rnd.randint)(lo, hi) if lo != hi else lo
            vals.append(x)
            if lo != hi and j == R.var_slot(ln):
                chosen[i] = x
        rows.append([noisy(R.show_value(ln, vals), rnd)])
    rows.append(["소지품에 보관 시 보너스 획득"])
    return rows, chosen


rnd = random.Random(7)
ITEMS = ["어나이얼러스", "그리폰의 눈", "지옥불 횃불", "영혼", "소집", "통찰", "할리퀸 관모", "거미 그물띠",
         "마라의 만화경", "독사마술사의 가죽", "기드의 행운", "아르스 둘메피스토스", "무한", "슬픔", "참나무의 심장"]
for name in ITEMS:
    for kind in ("unique", "runeword", "set"):
        ds = R.defs(name, kind=kind)
        if ds:
            break
    check(f"{name} 범위표에 있음", ds)
    if not ds:
        continue
    for trial in range(6):
        rows, chosen = tooltip(ds[0], rnd)
        d, res = R.pick(ds, rows)
        good, why = R.verdict(res)
        check(f"{name}#{trial} 같은 아이템으로 인정", good, why)
        got = {x["i"]: x["vals"][R.var_slot(x["line"])] for x in res["lines"] if x["pct"] is not None}
        wrong = {i: (chosen[i], got.get(i)) for i in chosen if i in got and got[i] != chosen[i]}
        check(f"{name}#{trial} 변동옵 수치 일치", not wrong, f"넣음/읽음 {wrong}")
        if chosen:
            check(f"{name}#{trial} 변동옵 대부분 읽음", len(got) >= max(1, len(chosen) - 1), f"{len(got)}/{len(chosen)}")

# 최대치 → 100%, 최소치 → 0%
d = R.defs("그리폰의 눈")[0]
rows, _ = tooltip(d, random.Random(1), pick=lambda lo, hi: hi)
res = R.read_lines(d, rows)
check("최대치는 100%", all(abs(x["pct"] - 1) < 1e-9 for x in res["lines"] if x["pct"] is not None),
      [(x["vals"], x["pct"]) for x in res["lines"]])

# 다른 아이템의 줄 → 거름
for a, b in (("그리폰의 눈", "어나이얼러스"), ("영혼", "지옥불 횃불"), ("할리퀸 관모", "거미 그물띠")):
    rows, _ = tooltip(R.defs(a)[0], random.Random(3))
    good, why = R.verdict(R.read_lines(R.defs(b)[0], rows))
    check(f"{a} 줄을 {b}로 보면 거름", not good, why)

# 제목 숫자
ANNI = R.defs("어나이얼러스")[0]
GRIF = R.defs("그리폰의 눈")[0]
SPIRIT = R.defs("영혼", kind="runeword")[0]


def by_name(d, vals):
    return {R.name_of(d["lines"][i]): v for i, v in vals.items()}


for d, title, want in [
    (ANNI, "19/20/7 애니", {"모든 능력치": 19, "모든 저항": 20, "경험치 획득량": 7}),
    (ANNI, "경험치 10% 애니참", {"경험치 획득량": 10}),
    (ANNI, "애니참 20/20/8", {"모든 능력치": 20, "모든 저항": 20, "경험치 획득량": 8}),
    (ANNI, "미확 애니 3개 팝니다.", {}),
    (GRIF, "그리폰 15/20", {"번개 기술 피해": 15, "적의 번개 저항": 20}),
    (GRIF, "그리폰 -20 15", {"번개 기술 피해": 15, "적의 번개 저항": 20}),
    (GRIF, "5분 꽁경 20/13/196 다뎀", {"번개 기술 피해": 13, "적의 번개 저항": 20, "방어력": 196}),
    (SPIRIT, "148딮 35패캐 101마나 모너크 영혼", {"시전 속도": 35, "마나": 101}),
]:
    got = by_name(d, R.title_values(d, title))
    check(f"제목 '{title}'", got == want, f"got {got}")

# ---------- 팝업 ----------
import match  # noqa: E402

M = match.Matcher()
GOLD, GRAY, BLUE = (199, 179, 119), (150, 150, 150), (110, 110, 230)


def popup(rows, colors):
    return M.describe(rows, colors, [], [[] for _ in rows])


# 통찰을 '동찰'로 잘못 읽음 + 룬 글자 줄 → 룬 조합으로 통찰을 알아보거나, 적어도 흰템으로 보이지 않아야 한다
ins = R.defs("통찰", kind="runeword")[0]
opt_rows = [R.show_value(ln, [lo for lo, hi in ln["v"]]) for ln in ins["lines"] if ln.get("v")]
res = popup(["동찰", "쓰레셔", "'랄티르탈솔'", "양손 피해: 35 - 109"] + opt_rows,
            [GOLD, GRAY, GOLD, (220, 220, 220)] + [BLUE] * len(opt_rows))
check("룬워드 오독 + 룬 글자 → 통찰", res.startswith("[룬워드] 통찰"), res.splitlines()[0])
res = popup(["동찰", "쓰레셔", "양손 피해: 35 - 109"] + opt_rows,
            [GOLD, GRAY, (220, 220, 220)] + [BLUE] * len(opt_rows))
check("룬워드 오독(룬 글자 없음) → 흰템으로 안 보임", "[흰템]" not in res, res.splitlines()[0])
# 이름은 그리폰인데 줄은 애니 → 판정하지 않음
anni_rows = [R.show_value(ln, [lo for lo, hi in ln["v"]]) for ln in ANNI["lines"] if ln.get("v")]
res = popup(["그리폰의 눈", "다이어뎀"] + anni_rows, [GOLD, GOLD] + [BLUE] * len(anni_rows))
check("이름과 옵션이 안 맞으면 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
# 정상 유니크 → 분류 + 옵션 대조 + 내역, 대표 가격 한 줄 없음
rows, _ = tooltip(ANNI, random.Random(5))
res = popup([r[0] for r in rows], [GOLD, GRAY] + [BLUE] * (len(rows) - 2))
check("애니 팝업: 분류 줄", re.search(r"^▶ (싸고|비싸고|거래 기록 없음)", res, re.M), res)
check("애니 팝업: 옵션 대조", "옵션 대조" in res, res)
check("애니 팝업: 낙찰 내역", "최근 낙찰" in res, res)
check("애니 팝업: 래더 소프트코어 표기", "래더 소프트코어" in res, res)
check("대표 가격 한 줄 없음", not re.search(r"가격 약|보통 [\d.]+[만천]? ?CP", res), res)
# 매직/레어: 글자색과 이름 모양(매직 한 줄 / 레어 두 줄)이 엇갈리면 판정하지 않는다
YELLOW = (255, 255, 100)
res = popup(["죽음의 눈", "주얼", "모든 저항 +10"], [BLUE, BLUE, BLUE])
check("파란색인데 이름이 두 줄(레어 모양) → 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
res = popup(["날카로운 주얼", "모든 저항 +10"], [YELLOW, BLUE])
check("노란색인데 이름이 한 줄(매직 모양) → 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
res = popup(["날카로운 주얼", "모든 저항 +10"], [BLUE, BLUE])
check("파란색 + 한 줄 → 매직", res.startswith("[매직] 주얼"), res.splitlines()[0])
res = popup(["죽음의 눈", "주얼", "모든 저항 +10"], [YELLOW, YELLOW, BLUE])
check("노란색 + 두 줄 → 레어", res.startswith("[레어] 주얼"), res.splitlines()[0])
# 분류 규칙 (2026-12-09 사용자 결정): 거래가 없거나 적은 것을 '판단 보류'로 두지 않는다
import history as H  # noqa: E402
check("올라온 글 없음 → 거래 기록 없음", H.classify([], 0)[0] == "none")
cat, info = H.classify([], 5, [1500, 1400, 1600, 1500, 1500])
check("글 5건 · 하나도 안 팔림 → 비싸고 잘 안 팔림 (시작가로)", cat == "rich_bad" and info.get("ask") == 1500, (cat, info))
check("글 2건 · 하나도 안 팔림 · 싼 시작가 → 싸고 잘 안 팔림", H.classify([], 2, [300, 500])[0] == "cheap_bad")
check("1건 팔림 · 글 36건 → 잘 안 팔림", H.classify([5000], 36)[0] == "rich_bad")
check("1건 팔림 · 글 1건 → 잘 안 팔림 (건수가 적다)", H.classify([500], 1)[0] == "cheap_bad")
check("25건 팔림 → 잘 팔림", H.classify([2000] * 25, 60)[0] == "rich_good")
lines = M.verdict_lines("rich_bad", {"n": 0, "listed": 2, "rate": 0.0, "ask": 1500})
check("팝업: 안 팔림 문구에 시작가 근거", "하나도 안 팔림" in lines[1] and "시작가" in "".join(lines), lines)
lines = M.verdict_lines("cheap_bad", {"n": 1, "listed": 4, "rate": 0.25})
check("팝업: 1~2건만 팔림 문구", "4건 중 1건만 팔림" in lines[1], lines)
lines = M.verdict_lines("none", {"n": 0, "listed": 0})
check("팝업: 거래 기록 없음 문구 (제목으로 알아본 글만 센다는 단서)",
      lines[0] == "▶ 거래 기록 없음" and "찾지 못했습니다" in lines[1] and "알아본 글만" in lines[1], lines)
_hist = M.hist
M.hist = {"items": {}, "magic": {}, "data_to": None, "judge_days": 14}  # 거래 자료 자체가 없다 (첫 받기 전·파일 깨짐)
lines = M.verdict_lines("none", {"n": 0, "listed": 0})
check("팝업: 거래 자료가 없으면 '거래 기록 없음'이 아니라 판단 보류", lines[0] == "▶ 판단 보류" and "자료가 아직 없" in lines[1], lines)
M.hist = _hist
block = M.unsold_block({"n": 0, "unsold": [["2026-12-08T10:00", 1500, "공허 블레이드 팝니다", 1, 0, None]]})
check("팝업: 안 팔린 글 내역", block[:1] == ["안 팔린 글 (날짜 · 시작가 · 글 제목)"] and "1.5천 CP" in block[1], block)
# 룬 (배포 검토 2장): 이름이 갈리면 정하지 않는다, 흐린 룬 이름은 받지 않는다
OR = (255, 165, 0)
GRAY = (200, 200, 200)
res = M.describe(["말 룬", "삽입 가능"], [OR, GRAY], alts=[["팔 룬", "팔 룬", "팔 룬"], []])
check("룬 말/팔로 갈림 → 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
res = M.describe(["이스트", "굴", "삽입 가능"], [GRAY, OR, GRAY])
check("이름표 '이스트' + '굴' → 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
res = M.describe(["이스트", "삽입 가능"], [GRAY, GRAY])
check("'삽입 가능'인데 흰템으로 읽힘 → 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
res = M.describe(["아이드"], [GRAY])  # 툴팁 없이 아이콘 위 룬 이름 글자만 읽힘 (실제 캡처 20261124-120631)
check("툴팁 없이 '아이드'만 → 아이드 룬", res.startswith("아이드 룬"), res.splitlines()[0])
res = M.describe(["굴 룬", "삽입 가능"], [OR, GRAY], alts=[["굴 룬"], []])
check("굴 룬 두 번 같게 읽힘 → 굴 룬", res.startswith("굴 룬"), res.splitlines()[0])
res = M.describe(["(x2+사파=굴)", "(25) 굴 룬", "삽입 가능"], [GRAY, OR, GRAY])
check("모드 번호·조합식 → 굴 룬", res.startswith("굴 룬"), res.splitlines()[0])
# 미확인 유니크: 이름 줄에 베이스 이름만 금색 → 그 베이스의 유니크가 하나면 그것, 여럿이면 후보
GOLD_ = (199, 179, 119)
REDT = (255, 80, 80)
res = M.describe(["작은 부적", "인벤토리에 보관하면 효과가 있음", "미확인"], [GOLD_, GRAY, REDT])
check("미확인 작은 부적(금색) → 어나이얼러스 미확", res.startswith("[유니크] 어나이얼러스") and "미확인" in res.splitlines()[0], res.splitlines()[0])
res = M.describe(["반지", "미확인"], [GOLD_, REDT])
check("미확인 반지(금색) → 후보 목록, 판단 보류", res.startswith("[미확인 유니크] 반지") and "▶ 판단 보류" in res, res.splitlines()[:2])
res = M.describe(["작은 부적", "인벤토리에 보관하면 효과가 있음"], [GOLD_, GRAY])
check("금색 작은 부적인데 미확인 줄 없음 → 판정 안 함", "판정하지 않았습니다" in res, res.splitlines()[0])
# 거래 제목 해석 (배포 검토 A7·2장): 묶음·구매 글은 빼고, 비에테·노업/업·오팔맥 원소를 바르게
import prices as P  # noqa: E402
_cat, _al = P.build_catalog()
TITLES = [
    ("조던 외 10종 일괄", None), ("창고정리 조던 잡템 일괄", None), ("조던 삽니다", None),
    ("애니참 여러개  꽁", None), ("면죄 2개 일괄 판매", None), ("노업 마파참+오팔맥", None),
    ("조던 2개", ("The Stone of Jordan", "감정", 2)),
    ("비에테 타이탄", ("Titan's Revenge", "감정", 1)), ("타이탄 에테 아님", ("Titan's Revenge", "감정", 1)),
    ("노업 번파참", ("Latent Crack of the Heavens", "감정", 1)), ("업번파참", ("Renewed Crack of the Heavens", "감정", 1)),
    ("번파참", None),
    ("화피 오팔맥", ("Opalvein Ring (Fire Skill Damage) ", "감정", 1)),
    ("물리오팔맥 1개 ㅍㅍ", ("Opalvein Ring(Physical Damage)", "감정", 1)),
    ("오팔맥 반지", None),
    ("영혼 베이스 4솟 모너크", None),
    # 2026-12-17 (2차 적대 리뷰 #14, 1차 F-10·F-11, 사이트 사전의 파괴참 영문명 겹침)
    ("에테 아닌 통찰 쓰레셔", ("Insight", "쓰레셔", 1)), ("통찰용 에테 4솟 쓰레셔", None), ("작업용 4솟 모너크 영혼", None),
    ("영혼 뼈대", None), ("미사용 통찰 쓰레셔", ("Insight", "쓰레셔", 1)), ("용 아콘 에테", None),
    ("4굴 1움 1풀룬", None), ("풀룬 2개", ("Pul Rune", "", 2)), ("베르 2알", ("Ber Rune", "", 2)),
    ("자룬 40EA", ("Jah Rune", "", 40)), ("키셋 공포 열쇠 증오 열쇠 파괴 열쇠", None),
    ("잠복하는 칠흑의 천공", ("Latent Black Cleft", "감정", 1)), ("새로워진 칠흑의 천공 -65", ("Renewed Black Cleft", "감정", 1)),
    ("잠복하는 뼈의 분쇄", ("Latent Bone Break", "감정", 1)),
]
for t, want in TITLES:
    got = P.parse(t, _cat, _al)
    check(f"제목 해석: {t}", got == want, got)
import history as HS  # noqa: E402
import magic_rare as MR  # noqa: E402
for t, want in [("공속20 장갑 2자벨", 1), ("2줄레지 부츠 20달려", 1), ("주얼 3장", 1), ("잡주얼 10개", 10), ("스몰참 x3 5올레", 3)]:
    got = HS.qty_of("magic", t, 1)
    check(f"매직·레어 수량: {t}", got == want, got)
for t, want in [("팔라 전투참", ("스킬참", "팔라전투")), ("바바 전투 스킬참", ("스킬참", "바바전투")), ("전투참 팝니다", None),
                ("네크 소환참 45피", ("스킬참", "네크소환 +피")), ("소환참", None), ("번개참", ("스킬참", "번개"))]:
    got = MR.classify(t)
    check(f"스킬참 직업 나눔: {t}", got == want, got)
t = M.jargon("스몰참", [["최대피해+3"], ["명중률+20"], ["생명력+20"]])
check("작은 부적 낱말이 거래 쪽과 같음(맥·어레)", t == "작은부적 3맥 20어레 20피", t)
print(f"{ok}/{n}")
sys.exit(0 if ok == n else 1)
