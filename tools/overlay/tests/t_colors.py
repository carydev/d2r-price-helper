"""이름 줄 글자색 → 품질(match.quality_of) 테스트: 밝기가 달라도 같은 품질로 읽는가 (1차 리뷰 F8)

모니터·감마·HDR·툴팁 투명도에 따라 같은 글자색이 조금씩 어둡거나 밝게 찍힌다.
게임 기본 글자색과, 이 PC 캡처에서 나온 실제 이름 줄 색을 ±7~12% 밝기로 흔들어도 품질이 그대로여야 한다.
(다른 PC 실기기에서는 아직 확인하지 않았다 — 실기기 미확인)

사용:  python tools/overlay/tests/t_colors.py      (틀리면 종료 코드 1)
"""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2])]
import match  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
COLORS = {  # 품질: 게임 기본 색 + 이 PC 저장 캡처의 실제 이름 줄 색 (2026-12-18 dump_1217 에서)
    "white": [(255, 255, 255), (196, 196, 196), (105, 105, 105), (124, 124, 124), (125, 125, 124)],
    "magic": [(105, 105, 255), (113, 113, 205), (114, 114, 207), (115, 115, 208)],
    "rare": [(255, 255, 100), (202, 202, 104)],
    "set": [(0, 255, 0), (1, 207, 1), (2, 208, 0)],
    "unique": [(199, 179, 119), (178, 165, 122), (181, 167, 124), (183, 169, 125)],
    "craft": [(255, 168, 0), (210, 159, 1)],
}
FACTORS = (0.88, 0.9, 0.93, 1.0, 1.07, 1.1, 1.12)
bad = []
for want, cols in COLORS.items():
    for c in cols:
        for f in FACTORS:
            cc = tuple(min(255, round(v * f)) for v in c)
            got = match.quality_of(cc)
            if got != want:
                bad.append(f"{want} {c} x{f} → {cc} = {got}")
n = sum(len(v) for v in COLORS.values()) * len(FACTORS)
print(f"색 {n}개 중 틀림 {len(bad)}")
for b in bad:
    print("  X ", b)
none_ok = match.quality_of((30, 30, 30)) is None and match.quality_of(None) is None
print(("  OK " if none_ok else "  X  ") + "너무 어두운 색·색 없음은 품질 없음")
ok = not bad and none_ok
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
