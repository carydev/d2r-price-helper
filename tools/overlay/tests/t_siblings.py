"""이름이 비슷한 형제 아이템 테스트 (2026-12-17, 2차 적대 리뷰 #6).
이름을 흐리게 읽었을 때 옵션 표가 같은 형제는 '추정 · 비슷한 아이템'을 붙이고, 옵션이 형제 쪽에 더 맞으면 판정하지 않는다.
옵션 줄 짝짓기는 원소 낱말(냉기·번개·마법…)이 다르면 붙이지 않는다.
사용: python tools/overlay/tests/t_siblings.py
"""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools" / "overlay" / "tests"), str(ROOT / "tools" / "overlay"), str(ROOT / "tools")]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import apppaths  # noqa: E402

apppaths.log = lambda m: None
import legacy  # noqa: E402
import match  # noqa: E402
import rolls as R  # noqa: E402

legacy.install()
GOLD, MAGIC = (199, 179, 119), (105, 105, 255)
rnd = random.Random(3)


def tip(ko, name_read):
    d = R.defs(ko)[0]
    rows = [name_read, d.get("base_ko") or "거대 부적"]
    for ln in d["lines"]:
        vals = [rnd.randint(lo, hi) if lo != hi else lo for lo, hi in (ln.get("v") or [])]
        rows.append(R.show_value(ln, [30] if ln.get("note") == "perlevel" else vals))
    return rows


CASES = [  # (실제 아이템, 이름 판독, 팝업 첫 줄에 있어야 할 글)
    ("잠복하는 칠흑의 천공", "잠복하는 칠흑의 첨공", "비슷한 아이템: 칠흑의 천공"),
    ("칠흑의 천공", "칠흑의 첨공", "비슷한 아이템: 잠복하는 칠흑의 천공"),
    ("보호자의 돌", "보호자의 서", "옵션은 '보호자의 돌'에 더 맞습니다"),
    ("감시자의 빛", "감시자의 천", "옵션은 '감시자의 빛'에 더 맞습니다"),
    ("보호자의 서리", "보호자의 서", "[유니크] 보호자의 서리"),
    ("칠흑의 천공", "칠흑의 천공", "[유니크] 칠흑의 천공 · 거대 부적"),  # 글자 그대로면 그대로
]
m = match.Matcher()
bad = 0
for ko, read, want in CASES:
    rows = tip(ko, read)
    first = m.describe(rows, [GOLD, GOLD] + [MAGIC] * (len(rows) - 2)).splitlines()[0]
    ok = want in first and not (want.startswith("[") and "추정" in first)  # 맞게 확정할 때는 추정 표시도 없어야
    bad += not ok
    print("OK  " if ok else "FAIL", ko, "| 읽음:", read, "→", first)
# 원소 낱말이 다르면 옵션 줄로 짝짓지 않는다
for a, b in [("보호자의 서리", "보호자의 돌"), ("감시자의 천둥", "감시자의 빛")]:
    res = R.read_lines(R.defs(b)[0], [[t] for t in tip(a, a)])
    wrong = [x["line"]["t"] for x in res["lines"] if x["line"]["t"] not in [ln["t"] for ln in R.defs(a)[0]["lines"]]]
    ok = not wrong
    bad += not ok
    print("OK  " if ok else "FAIL", f"{a} 툴팁을 {b} 옵션표로 짝지음 → 원소가 다른 짝:", wrong)
print("실패", bad)
sys.exit(1 if bad else 0)
