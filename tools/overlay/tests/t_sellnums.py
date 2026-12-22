"""판매글의 옵션 숫자 테스트: 시세 창이 게임 범위와 대조해 정한 값을 판매글도 그대로 쓴다.
(2026-12-22: 시세 창은 '모든 저항 +12'인데 판매글은 첫 판독 글을 그대로 써서 '2올레'가 됐다)
게임·인터넷 없이, 실제 캡처에서 나온 판독 글로 본다.

사용:  python tools/overlay/tests/t_sellnums.py
"""
import os
import sys
from pathlib import Path

os.environ["D2R_PRICE_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match  # noqa: E402
import sell  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
GOLD, WHITE, BLUE = (199, 179, 119), (255, 255, 255), (110, 110, 255)
m = match.Matcher()
ok = True


def check(what, good, got=""):
    global ok
    ok &= bool(good)
    print(("  OK " if good else "  실패 ") + what + ("" if good else f"  ← {got}"))


def post(rows, colors):
    """rows: 줄마다 [첫 판독, 다른 판독…] → (팝업 글, 판매 항목)."""
    texts, alts = [r[0] for r in rows], [list(r[1:]) for r in rows]
    text = m.describe(texts, colors, [], alts)
    return text, sell.item_from(m.last, {"texts": texts, "alts": alts, "extra": []})


print("1) 첫 판독이 앞자리를 놓쳐도 다른 판독의 맞는 값을 쓴다")
text, it = post([["어나이얼러스"], ["작은 부적"], ["요구 레벨: 70"], ["모든 기술 +1"], ["모든 능력치 +16"],
                 ["모든 저항 2", "모든 저항 +12"], ["경험치 획득량 +9%"]], [GOLD, GOLD, WHITE] + [BLUE] * 4)
check("시세 창은 +12", "모든 저항 +12" in text, text)
check("판매글도 12올레 · 16올스탯 · 경험치 9", it and {"12올레", "올스탯16", "경험치9"} <= set(it["opts"]), it and it["opts"])
check("2올레는 없다", it and "2올레" not in it["opts"], it and it["opts"])

print("2) 어느 판독도 범위 안이 아니면 틀린 숫자를 적지 않고 뺀다")
text, it = post([["어나이얼러스"], ["작은 부적"], ["요구 레벨: 70"], ["모든 기술 +1"], ["모든 능력치 +16"],
                 ["모든 저항 2"], ["경험치 획득량 +9%"]], [GOLD, GOLD, WHITE] + [BLUE] * 4)
check("올레를 적지 않는다", it and not any(o.endswith("올레") for o in it["opts"]), it and it["opts"])

print("3) 대조한 값이 읽은 글보다 앞선다 · 많으면 고정 옵션부터 뺀다")
w = sell.slang(["모든 저항 2", "모든 저항 +12", "힘 +5", "민첩 +6"], checked={1: ("12올레", True), 2: ("힘5", False)}, limit=2)
check("같은 종류는 대조한 것, 순서는 툴팁 순서", w == ["12올레", "힘5"], w)
w = sell.slang(["힘 +5", "모든 저항 +12"], checked={0: ("힘5", False), 1: ("12올레", True)}, limit=1)
check("자리가 모자라면 변동옵을 남긴다", w == ["12올레"], w)

print("4) 대조 결과가 없는 매직·흰템은 예전 그대로 읽은 글로 만든다")
check("모든 저항 +12 → 12올레", sell.slang(["모든 저항 +12"]) == ["12올레"])
check("모드 범위 메모를 벗어난 값은 뺀다", sell.slang(["시전속도 25~35%", "시전 속도 +1%"]) == [])

print("\n" + ("모두 통과" if ok else "실패 있음"))
sys.exit(0 if ok else 1)
