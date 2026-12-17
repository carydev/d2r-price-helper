"""게임 아이템 이름 사전(data/game-names.json)을 만든다. 개발용 — 프로그램은 이 결과 파일만 읽는다.

입력
- build/vanilla-strings/  : extract_vanilla_strings.py 가 게임 설치 폴더에서 꺼낸 '모드 없는 원본' 문자열
- (있으면) 개인 모드의 문자열: 그 모드가 이름 자체를 바꿔 놓은 것(퀄티드 아머·포탈책 등)을 별칭으로 넣는다
  → 프로그램이 원본 게임에서도, 그 모드를 쓴 게임에서도 같은 사전으로 동작한다.

게임이 패치돼 아이템이 늘면: extract_vanilla_strings.py → make_names.py 순서로 다시 돌린다.
"""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import prices as P  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
VANILLA = ROOT / "build" / "vanilla-strings"

try:  # 모드 원본 문자열 폴더: 이 PC 전용 경로라 tools/dev/paths.local.json 의 "mod_strings" 에 둔다 (공개 저장소에 안 넣음)
    MOD_ORIGINAL = Path(json.loads((ROOT / "tools" / "dev" / "paths.local.json").read_text(encoding="utf-8"))["mod_strings"])
except (OSError, ValueError, KeyError):
    MOD_ORIGINAL = ROOT / "build" / "no-mod-strings"  # 없으면 별칭 없이 만든다
SIGN = {"item-names.json": "cap", "item-runes.json": "r01", "item-nameaffixes.json": "Hiquality"}  # 이 Key 가 있으면 그 파일
AFFIX_KEYS = {"gsw", "gsb", "gsg", "gsr"}  # 일반 등급 다이아몬드·사파이어·에메랄드·루비는 이름이 접두어 파일에 있다
GEM = re.compile(r"g[cfszlp][vywgrbs]$|sk[cfuzl]$")  # 보석: 모드는 등급 낱말(최하급~최상급)을 지우고 ①~⑤ 로 표시한다


def mod_name(raw):
    """모드 문자열(색 코드·메모 줄이 붙어 있다)에서 화면에 보이는 이름만. 여러 줄이면 맨 아래 줄이 이름이다."""
    lines = [l for l in P.clean_text(raw).split("\n") if re.search("[가-힣]", l)]
    if not lines:
        return None
    m = re.search(r"[가-힣][가-힣 ]*", lines[-1])
    return m.group(0).strip() if m else None


best = {}
for f in VANILLA.glob("*.json"):
    data = json.loads(f.read_bytes().decode("utf-8-sig"))
    keys = {e.get("Key") for e in data}
    for name, sign in SIGN.items():
        # 같은 파일의 옛 판·옛 그래픽용 판도 섞여 있다 → 항목이 가장 많은(최신) 것
        if sign in keys and (name not in best or len(data) > len(best[name])):
            best[name] = data
missing = [n for n in SIGN if n not in best]
if missing:
    sys.exit(f"원본 문자열이 없음: {missing} — 먼저 tools/dev/extract_vanilla_strings.py 를 돌릴 것")

names, renamed = [], 0
for fname, data in best.items():
    mod = {}
    if (MOD_ORIGINAL / fname).exists():
        mod = {e["Key"]: e.get("koKR", "") for e in P.load_json(MOD_ORIGINAL / fname)}
    for e in data:
        if fname == "item-nameaffixes.json" and e["Key"] not in AFFIX_KEYS:
            continue
        en = re.sub(r"ÿc.", "", e.get("enUS") or "").strip()
        ko = re.sub(r"ÿc.", "", e.get("koKR") or "").strip()
        if not ko:
            continue
        row = {"f": fname, "k": e["Key"], "en": en, "ko": ko}
        alt = mod_name(mod.get(e["Key"], ""))
        # 보석은 별칭을 넣지 않는다: 모드에서는 다섯 등급이 모두 '자수정'으로 보여, 넣으면 등급이 뒤섞인다
        if alt and P.nospace(alt) != P.nospace(ko.split("\n")[-1]) and not GEM.match(e["Key"]):
            row["alt"] = [alt]
        names.append(row)
real = {P.nospace(r["ko"]): r["k"] for r in names}
for r in names:  # 모드 이름이 다른 아이템의 원본 이름과 같으면 그 별칭은 버린다 (엉뚱한 아이템으로 이어진다)
    for a in list(r.get("alt", [])):
        if real.get(P.nospace(a), r["k"]) != r["k"]:
            print(f"  별칭 버림: {r['k']} '{a}' (원본에서는 {real[P.nospace(a)]} 의 이름)")
            r["alt"].remove(a)
    if "alt" in r and not r["alt"]:
        del r["alt"]
renamed = sum(1 for r in names if "alt" in r)
out = {"made": time.strftime("%Y-%m-%d"), "source": "게임 원본 문자열(koKR/enUS) + 개인 모드 이름(alt)",
       "names": names}
(ROOT / "data" / "game-names.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"data/game-names.json: {len(names)}개 (모드가 이름을 바꾼 것 {renamed}개를 별칭으로 넣음)")
