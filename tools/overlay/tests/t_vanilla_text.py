"""모드 없는 게임(원본) 표기 테스트 — 글자 수준. 화면 판독(OCR)은 거치지 않는다.

게임 원본 이름 사전(data/game-names.json)의 이름을 글자 그대로 넣었을 때 그 아이템으로 판정되는지 본다.
모드가 붙이는 표식(룬 번호, 조합식 줄, 등급 표시)이 없어도 통해야 한다.

사용:  python tools/overlay/tests/t_vanilla_text.py      (틀린 것이 있으면 종료 코드 1)
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
P = match.P
m = match.Matcher()
names = {(e["f"], e["k"]): e for e in P.load_json(P.DICT / "game-names.json")["names"]}
WHITE, GREY, GOLD, ORANGE, BLUE = (255, 255, 255), (120, 120, 120), (199, 179, 119), (225, 165, 1), (110, 110, 255)
SOCKETABLE = "홈이 있는 아이템에 삽입 가능"
# 이름만으로는 가를 수 없는 것 (카큐 사전에 같은 한글 이름이 둘, 또는 띄어쓰기만 다른 다른 아이템)
SAME_NAME = {"Infernal Torch", "Bul-Kathos' Sacred Charge", "Demon Head"}
fails = []


def ask(rows, colors):
    """툴팁 줄을 그대로 넣었을 때 결과의 첫 줄. 줄마다 같은 글을 두 번 더 읽은 것으로 친다."""
    first = m.describe(rows, colors, [], [[r, r] for r in rows]).split("\n")[0]
    # 이름만 넣은 툴팁(옵션 줄 없음)은 옵션 대조에서 거절된다 — 거절 글에 적힌 '알아본 이름'으로 비교한다
    hit = re.match(r"이름은 '(.+?)'(?:으로|로) 읽혔지만", first)
    return hit.group(1) if hit else first


# 1. 사전 전체: 원본 이름(과 모드 별칭)을 넣으면 그 아이템이 나오는가
checked = 0
for en, it in m.catalog.items():
    e = names.get(tuple(it["string"])) if it.get("string") else None
    if it["kind"] == "other" or not e or en in SAME_NAME:
        continue
    for form in [e["ko"]] + e.get("alt", []):
        if len(match.NOT_HANGUL.sub("", form)) < 2:
            continue  # 한 글자 이름은 아래 3·4번에서 따로 본다
        checked += 1
        if it["kind"] == "base":
            got = m.find_base([(0, form)], plain={0})
            got = got and got[0]
        else:
            got = m.find_named([form])
            got = got and got[1]
        if got != en:
            fails.append(("이름", en, form, got))
print(f"1. 사전 이름 {checked}개 대조")

# 2. 룬 33종: 번호·조합식 줄 없이 이름만 — 제대로 읽힘 / '룬' 누락 / 룬→문 오독
for n, (en, _) in sorted(m.runes.items()):
    game = names[("item-runes.json", f"r{n:02d}")]["ko"]
    for name in {game, game.replace(" 룬", ""), game.replace("룬", "문")}:
        got = ask([name, SOCKETABLE, "무기: 명중률 보너스 20%", "요구 레벨: 53"], [ORANGE, WHITE, WHITE, WHITE])
        if got != m.catalog[en]["ko"]:
            fails.append(("룬", en, name, got))
print("2. 룬 33종 × 3가지 읽힘")

# 3. 이름이 한 글자인 룬워드
for name, en in sorted(m.short_runewords.items()):
    got = ask([name, "더스크 슈라우드", "방어력: 500", "홈 있음 (3)"], [GOLD, GREY, WHITE, BLUE])
    # 옵션 줄 없이 넣었으니 옵션 대조에서 거절되고 '알아본 이름'만 돌아온다 — 그 이름이 맞으면 된다
    if not (got.startswith(f"[룬워드] {m.catalog[en]['ko']} ") or got == m.catalog[en]["ko"]):
        fails.append(("한 글자 룬워드", en, name, got))
print(f"3. 한 글자 룬워드 {len(m.short_runewords)}종: {' '.join(sorted(m.short_runewords))}")

# 4. 이름이 한 글자인 베이스, 품질 낱말이 붙은 흰템
for name, en in sorted(m.short_bases.items()):
    for form in (name, f"고급 {name}", f"손상된 {name}"):
        got = ask([form, "내구도: 12 / 12"], [WHITE, WHITE])
        if f"[흰템] {m.catalog[en]['ko']} " not in got:
            fails.append(("한 글자 베이스", en, form, got))
print(f"4. 한 글자 베이스 {len(m.short_bases)}종: {' '.join(sorted(m.short_bases))}")

# 5. 보석 등급: 한 글자 차이라 서로 바뀌면 안 된다
GEM_EN = re.compile(r"Amethyst|Diamond|Emerald|Ruby|Sapphire|Topaz|Skull")  # 보석 (예전 match.GEM_EN)
for en, it in m.catalog.items():
    e = names.get(tuple(it["string"])) if it.get("string") else None
    if e and GEM_EN.search(en) and it["kind"] == "misc":
        got = ask([e["ko"], SOCKETABLE, "무기: 독 피해"], [WHITE, WHITE, WHITE])
        if got != it["ko"]:
            fails.append(("보석", en, e["ko"], got))
print("5. 보석 등급")

for f in fails[:40]:
    print("  X", f)
print("통과" if not fails else f"틀림 {len(fails)}건")
sys.exit(1 if fails else 0)
