"""유니크·세트·룬워드의 옵션을 게임 원본 범위표(data/item-stats.json)와 대조한다.

두 가지에 쓴다.
1. 툴팁에서 읽은 줄 → 이 아이템의 어느 옵션 줄인지, 수치가 범위의 어디쯤인지 (팝업)
2. 거래 글 제목의 숫자('19/20/7 애니') → 같은 옵션 줄의 수치 (비슷한 옵션 거래 찾기)

원칙: 확실하지 않으면 판정하지 않는다. 이름은 맞았는데 고정 옵션 줄이 거의 안 보이거나 수치가 범위 밖이면
'이 아이템이 아닐 수 있음'으로 돌려준다(이름 오독·같은 이름 다른 아이템을 걸러낸다).
"""
import difflib
import json
import re

import apppaths

STATS_FILE = apppaths.DICT / "item-stats.json"
NOT_HANGUL = re.compile(r"[^가-힣]")
PLACE = re.compile(r"%\+d|\+%d|%d|%i|%s|%%")
_cache = {}

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"


def jamo(s):
    out = []
    for ch in s:
        c = ord(ch) - 0xAC00
        if 0 <= c < 11172:
            out += [CHO[c // 588], JUNG[c % 588 // 28], JONG[c % 28]]
        else:
            out.append(ch)
    return "".join(out).replace(" ", "")


def sim(a, b):
    """글자 단위와 자모 단위 유사도의 평균 (OCR은 획 일부를 틀린다: 모든→꼬든, 경험치→견험자)."""
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    return (difflib.SequenceMatcher(None, a, b).ratio()
            + difflib.SequenceMatcher(None, jamo(a), jamo(b)).ratio()) / 2


def stats():
    """{한글 이름: [아이템 정의, ...]} — 같은 이름이 둘 이상일 수 있다 (유니크 지옥불 횃불 / 세트 지옥불 횃불)."""
    m = STATS_FILE.stat().st_mtime if STATS_FILE.exists() else None
    if _cache.get("m") != m:
        _cache["m"] = m
        raw = json.loads(STATS_FILE.read_text(encoding="utf-8")) if m else {}
        _cache["items"] = raw.get("items", {})
        _cache["bases"] = {k.replace(" ", ""): v for k, v in raw.get("bases", {}).items()}
        _cache["by_en"] = {it["en"].lower(): it for vs in _cache["items"].values() for it in vs if it.get("en")}
    return _cache["items"]


def bases():
    """{띄어쓰기 없앤 베이스 한글 이름: {str, dex, lvl, dur, h1, h2 | ac}} — 게임 원본의 필요 능력치·내구도·한손/양손.
    이름이 일부만 읽혔을 때(폴액스 → 액스) 툴팁의 숫자로 어느 베이스인지 맞춰 본다."""
    stats()
    return _cache.get("bases", {})


def defs(ko=None, en=None, kind=None):
    """이름으로 아이템 정의 목록. kind 를 주면 그 종류만."""
    items = stats()
    out = list(items.get(ko, [])) if ko else []
    if not out and en:
        it = _cache["by_en"].get(en.lower())
        out = [it] if it else []
    if kind:
        out = [d for d in out if d["kind"] == kind]
    return out


def label(t):
    """표시 형식에서 수치 자리를 뺀 한글만 ('번개 기술 피해 %+d%%' → '번개기술피해')."""
    return NOT_HANGUL.sub("", PLACE.sub("", t))


def name_of(line):
    """수치 자리를 뺀 표시 이름 ('번개 기술 피해 %+d%%' → '번개 기술 피해')."""
    return re.sub(r"\s+", " ", PLACE.sub("", line["t"])).replace("( ", "(").strip(" -+")


def slots(line):
    return len(line.get("v") or [])


def is_var(line):
    return not line.get("note") and var_slot(line) is not None


def var_slot(line):
    """변동하는 수치 자리 번호 (충전 스킬의 남은 충전 수는 변동옵이 아니다)."""
    if line["k"].startswith("charged:"):
        return None
    for i, (lo, hi) in enumerate(line.get("v") or []):
        if lo != hi:
            return i
    return None


# ---------- 툴팁 줄 → 수치 ----------
SIGN_JUNK = re.compile(r"[*田十÷#]+(?=\d)")


# 게임 글꼴 판독에서 자주 나는 오타 (저장된 캡처에서 확인한 것들)
OCR_FIX = [("피매", "피해"), ("뫅률", "확률"), ("학률", "확률"), ("뽝률", "확률"), ("민접", "민첩"), ("발어력", "방어력"),
           ("팔력", "활력"), ("기숱", "기술"), ("레빨", "레벨"), ("시집", "시전"), ("주가", "추가"), ("상서약화", "상처악화")]


def clean_row(raw):
    """OCR 한 줄 → (한글만, 숫자 목록, 띄어쓰기 없앤 글). '+1'이 '되'로, '+'가 '*'·'田'으로 읽히는 것을 고친다."""
    s = re.sub(r"^\s*되\s+(?=[가-힣])", "+1 ", raw)  # '+1 분노 (드루이드 전용)' 의 '+1' 이 '되' 로
    s = re.sub(r"(?<=[\d+])[Il|]|[Il|](?=\d)", "1", s)
    s = re.sub(r"(?<=[\d+])[OoØ]|[OoØ](?=\d)", "0", s)
    s = re.sub(r"되(?=[\d(\[%]|$)", "+1", s)
    s = SIGN_JUNK.sub("+", s)
    nums = [int(n) for n in re.findall(r"\d+", s)]  # 띄어쓰기를 지우기 전에 센다 ('방어력 +25 55' 가 2555 가 되지 않게)
    flat = s.replace(" ", "")
    for a, b in OCR_FIX:
        flat = flat.replace(a, b)
    return NOT_HANGUL.sub("", flat), nums, flat


def is_memo(raw):
    """모드가 이름 아래 붙여 둔 범위 메모('모든 능력치 10~20')는 내 아이템의 수치가 아니다."""
    return "~" in raw


# 베이스 정보 줄('방어력: 35', '내구도: 13 / 20', '요구 레벨: 20', '양손 피해: 35 - 109', '필요 힘 23')은 옵션이 아니다.
# 특히 '방어력: 35'(기본 방어력)가 옵션 '방어력 +25' 자리를 차지하면 범위 밖으로 잘못 나온다
BASE_ROW = re.compile(r"^\s*[가-힣 ]{1,8}\s*[:;]\s*[\d/ -]|^\s*필요\s*(힘|함|민첩|민접)")
LEAD_JUNK = re.compile(r"^[^가-힣A-Za-z0-9]+")


def is_base_row(t):
    """기본 정보 줄인가. 판독이 앞에 붙인 기호(', +, _, {, [)는 떼고 본다."""
    return bool(BASE_ROW.match(t) or BASE_ROW.match(LEAD_JUNK.sub("", t)))


TAIL_PAREN = re.compile(r"[\(\[][^\(\[]*$")  # 줄 끝의 '(드루이드 전용)' — 판독이 '(드루이드 전일' 처럼 깨진다


def label_variants(t):
    """이름 비교용 한글: 그대로 + 끝 괄호를 뗀 것 ('변신 기술 +4 (드루이드 전일' → '변신기술')."""
    out = [NOT_HANGUL.sub("", t)]
    head = TAIL_PAREN.sub("", t)
    if head != t and len(NOT_HANGUL.sub("", head)) >= 2:
        out.append(NOT_HANGUL.sub("", head))
    return out


def line_vals(line, nums, flat):
    """줄에서 읽은 숫자 중 이 옵션의 수치로 쓸 것."""
    v = line.get("v") or []
    vals = nums[:len(v)]
    if line["k"].startswith("charged:") and len(nums) >= 3:
        vals = nums[:3]
    elif len(v) == 1 and nums:
        # 수치가 하나인 줄에 숫자가 여럿 읽혔다('士 l065/명중률 보너스 70%' — 옆 줄 조각이 붙음): 범위 안의 것을 쓴다.
        # 띄어 읽힌 한 숫자('+1 35%')일 수도 있어 붙인 것도 본다
        lo, hi = v[0]
        merged = [int(n) for n in re.findall(r"\d+", flat)]
        fit = [x for x in nums + merged if lo <= x <= hi or (lo < 0 and lo <= -x <= hi)]
        vals = fit[:1] or nums[:1]
    return vals


def check_vals(line, vals):
    """수치가 이 줄의 범위 안인가. → (맞나, 부호를 고친 수치)
    줄은 있는데 수치를 못 읽었으면 맞다고 친다(고정 옵션은 '있다', 변동옵은 판정하지 않음).
    범위가 [0, 0] 인 칸은 사전에 값이 빠진 것이라 보지 않는다 ('공격 시 5% 확률로 19 레벨 연쇄 번개 시전'의 레벨 —
    라이트세이버·폭풍 기수·뼈학살자 칼날. 레벨을 바르게 읽으면 범위 밖으로 막혔다)."""
    v = line.get("v") or []
    vals = list(vals)
    if line.get("note") or not v or not vals:
        return True, vals
    ok = True
    for j, (lo, hi) in enumerate(v):
        if j >= len(vals):
            return False, vals
        x = vals[j]
        if lo < 0 and x > 0:
            x = -x  # '-90%' 의 '-' 를 놓쳤다
            vals[j] = x
        if (lo, hi) != (0, 0) and not lo <= x <= hi:
            ok = False
    return ok, vals


def fits(line, nums, flat):
    """이 판독의 수치가 줄의 범위에 맞는가 (수치가 있을 때만 참)."""
    vals = line_vals(line, nums, flat)
    return bool(vals) and check_vals(line, vals)[0]


ELEMENT = re.compile(r"냉기|화염|번개|마법(?!아이템)|독(?!과)|물리")


def element_clash(template, row):
    """옵션 문구와 읽은 줄의 원소 낱말(냉기·화염·번개·마법·독·물리)이 엇갈리는가. 글자가 비슷해도 다른 옵션이다
    ('번개 기술 피해' ≠ '마법 기술 피해', '냉기 피해 X-Y 추가' ≠ '피해 X-Y 추가', '모든 저항' ≠ '냉기 저항').
    읽은 줄에 원소 낱말이 없으면(오독으로 빠졌을 수 있다) 엇갈림으로 보지 않는다."""
    a = set(ELEMENT.findall(template.replace(" ", "")))
    b = set(ELEMENT.findall(row.replace(" ", "")))
    return bool(b) and not (a & b)


def read_lines(d, rows):
    """d: 아이템 정의, rows: 줄마다 판독 후보 목록 [[글, ...], ...] (위 → 아래).
    → {"lines": [{line, row, vals, ok, pct}], "fixed": (찾은 수, 전체), "var": (찾은 수, 전체), "bad": [범위 밖 줄]}"""
    cands = []  # (점수, 줄 번호, 행 번호, 수치)
    prepared = []
    for r, texts in enumerate(rows):
        opts = []
        # 한 줄을 여러 번 읽은 후보 중 하나라도 메모('~')나 기본 정보 줄('방어력: 154')이면 줄 전체를 뺀다.
        # 다른 판독이 '25-35'·"''방어력: 154_"처럼 읽으면 거르기를 빠져나가 내 수치가 됐다 (2026-12-13 적대 리뷰:
        # 영혼 '시전 속도 +25%·0%', 키라의 수호자 기본 방어력 154 → '하급'). 게임 옵션 문구는 범위에 '-'만 쓴다.
        if any(t and (is_memo(t) or is_base_row(t)) for t in texts):
            prepared.append(opts)
            continue
        for t in texts:
            if not t:
                continue
            hangul, nums, s = clean_row(t)
            opts.append((label_variants(PLACE.sub("", s)), nums, s))
        prepared.append(opts)
    for i, line in enumerate(d["lines"]):
        lab = label(line["t"])
        # 줄마다 이름 후보: 그대로 + 끝 괄호를 뗀 것. alt(지옥불 횃불의 직업별 문구)는 순서를 지켜야 어느 직업인지 안다
        alts = [label_variants(PLACE.sub("", a)) for a in line.get("alt", [])] or [label_variants(PLACE.sub("", line["t"]))]
        short = len(lab) < 2 and not line.get("alt")  # 이름이 한 글자('힘 +20'): 글자가 똑같고 수치가 있을 때만
        if not lab and not line.get("alt"):
            continue
        need = slots(line)
        for r, opts in enumerate(prepared):
            best = None
            for hangul, nums, flat in opts:
                ss = [max(sim(h, a) for h in hangul for a in alt) for alt in alts]
                s = max(ss)
                if short and (s < 1.0 or not nums):
                    continue
                if s < 1.0 and element_clash(line["t"], flat):
                    continue  # '냉기 피해 10-30 추가'는 '피해 10-30 추가' 줄이 아니다 (보호자의 서리 ↔ 돌 — 2차 적대 리뷰 #6)
                if need and not nums and s < 0.9:
                    continue  # 수치를 못 읽은 줄은 이름이 거의 같을 때만 (수치 확인 없이 '줄이 있다'만 센다)
                # 같은 줄을 여러 번 읽은 후보끼리 이름 점수가 같으면 수치가 이 줄의 범위에 맞는 판독을 쓴다
                # ('피매 +1747。 증가'(Windows) 와 '피해174%증가'(PP-OCR) — 앞의 것을 골라 범위 밖으로 막혔었다)
                fit = fits(line, nums, flat)
                if best is None or (s, fit, len(nums)) > (best[0], best[4], len(best[1])):
                    best = (s, nums, ss.index(s), flat, fit)
            if best and best[0] >= 0.72:
                cands.append((best[0], i, r, best[1], best[2], best[3]))
    cands.sort(key=lambda c: -c[0])
    used_line, used_row, found = set(), set(), {}
    for s, i, r, nums, alt, flat in cands:
        if i in used_line or r in used_row:
            continue
        used_line.add(i)
        used_row.add(r)
        found[i] = (s, r, nums, alt, flat)
    out, bad = [], []
    fixed_found = fixed_total = var_found = var_total = seen = 0
    for i, line in enumerate(d["lines"]):
        v = line.get("v") or []
        var = is_var(line)
        checkable = not line.get("note") and line["k"] != "sock"
        if var:
            var_total += 1
        elif checkable:
            fixed_total += 1
        if i not in found:
            continue
        s, r, nums, alt, flat = found[i]
        ok, vals = check_vals(line, line_vals(line, nums, flat))
        pct = None
        vs = var_slot(line)
        if var and ok and vs is not None and len(vals) > vs:
            lo, hi = v[vs]
            x = vals[vs]
            pct = (x - lo) / (hi - lo) if lo >= 0 else (lo - x) / (lo - hi)  # 음수 범위(-70~-90)는 더 낮을수록 좋다
            pct = max(0.0, min(1.0, pct))
            var_found += 1
        elif not var and checkable and ok:
            fixed_found += 1
        if ok and (var or checkable):
            seen += 1  # 이 아이템이 맞는지 볼 때는 수치를 못 읽은 변동옵 줄도 '줄이 있다'로 센다
        if not ok:
            bad.append(i)
        out.append({"i": i, "line": line, "row": r, "vals": vals, "ok": ok, "pct": pct, "score": round(s, 3),
                    "alt": alt if line.get("alt") else None})
    return {"lines": out, "fixed": (fixed_found, fixed_total), "var": (var_found, var_total), "bad": bad,
            "seen": seen}


def verdict(res):
    """대조 결과가 이 아이템이 맞다고 볼 만한가. → (믿을 만한가, 이유)"""
    ff, ft = res["fixed"]
    vf, vt = res["var"]
    strong_bad = [x for x in res["lines"] if not x["ok"] and x["score"] >= 0.9 and x["line"].get("v")]
    want, got = ft + vt, res.get("seen", ff + vf)
    if want >= 2 and got == 0:
        return False, "이 아이템의 옵션 줄이 하나도 안 보임"
    if want >= 3 and got < want * 0.5:
        return False, "이 아이템의 옵션 줄이 절반도 안 보임"
    # 옵션이 두 줄뿐인 아이템은 '피해 % 증가' 같은 흔한 줄 하나로도 다른 아이템과 겹친다 → 둘 다 보여야 한다
    # (서로 다른 아이템 300쌍 교차 대조에서 맞다고 한 4쌍이 모두 두 줄짜리였다)
    if want == 2 and got < 2:
        return False, "이 아이템의 옵션 줄이 다 보이지 않음"
    if len(strong_bad) >= 2 or (want <= 3 and strong_bad):
        return False, "옵션 수치가 이 아이템의 범위와 안 맞음"
    return True, ""


def pick(defs_, rows):
    """같은 이름 아이템이 여럿이면 옵션 줄이 가장 잘 맞는 것. → (정의, 대조 결과) 또는 (None, None)"""
    best = None
    for d in defs_:
        res = read_lines(d, rows)
        score = res["fixed"][0] + res["var"][0] - len(res["bad"]) * 0.5
        if best is None or score > best[0]:
            best = (score, d, res)
    return (best[1], best[2]) if best else (None, None)


def show_value(line, vals):
    """수치를 게임 형식에 넣어 한 줄로 ('모든 저항 %+d' + [12] → '모든 저항 +12')."""
    t = line["t"]
    it = iter(vals)

    def rep(m):
        tok = m.group(0)
        if tok == "%%":
            return "%"
        if tok == "%s":
            return ""
        try:
            x = next(it)
        except StopIteration:
            return "?"
        return f"{x:+d}" if tok == "%+d" else f"+{x}" if tok == "+%d" else str(x)
    return re.sub(r"\s+", " ", PLACE.sub(rep, t)).strip()


def grade_word(p):
    if p >= 0.999:
        return "최대치"
    if p >= 0.75:
        return "상급"
    if p >= 0.4:
        return "중간"
    return "하급"


# ---------- 거래 글 제목 → 수치 ----------
NOT_STAT = re.compile(r"(\d+)\s*(?:개|게(?![가-힣])|장|점|ea|솟|소켓|숏|홈|cp|CP|씨피|분|시간|초|일|만|천|원|막|명|렙|레벨제한|렙제|번째|%할인)")


# 거래 글 은어 → 옵션 줄 (숫자 바로 앞뒤에 붙어 있을 때 그 옵션으로 본다)
SLANG = [
    (r"스탯|스텟|올스|능력치", ("all-stats",)),
    (r"올레지?|올저|레지|저항", ("res-all",)),
    (r"경험치|경치|경험|경(?![매기])", ("item_addexperience",)),
    (r"라뎀|번뎀|번피|라피", ("passive_ltng_mastery",)),
    (r"라레|번저|라깎", ("passive_ltng_pierce",)),
    (r"파뎀|화뎀|화피|불뎀", ("passive_fire_mastery",)),
    (r"파레|화저|불깎", ("passive_fire_pierce",)),
    (r"콜뎀|냉뎀|냉피", ("passive_cold_mastery",)),
    (r"콜레|냉저|냉깎", ("passive_cold_pierce", "coldresist")),
    (r"패캐|패케|시전", ("item_fastercastrate",)),
    (r"공속", ("item_fasterattackrate",)),
    (r"증뎀|뎀증|증댐|이디|ed", ("ed",)),
    (r"방상|방증|방어", ("item_armor_percent", "armorclass")),
    (r"마나", ("maxmana",)),
    (r"마흡수|마법흡수|흡수", ("item_absorbmagic",)),
    (r"매찬|엠에프|mf", ("item_magicbonus",)),
    (r"금화|골드|삥|gf", ("item_goldbonus",)),
    (r"할인|상점", ("item_reducedprices",)),
    (r"비씨|bc|전명", ("oskill:전투 명령",)),
    (r"비오|bo|전지", ("oskill:전투 지시",)),
    (r"함성|크라이", ("oskill:전투의 함성",)),
    (r"메디|명상", ("aura:명상",)),
    (r"명중|ar", ("item_tohit_percent",)),
]


def title_values(d, title):
    """제목의 숫자를 이 아이템의 변동옵에 맞춘다 ('19/20/7 애니' → {모든 능력치:19, 모든 저항:20, 경험치:7}).
    1) 숫자 바로 앞뒤의 은어('경험치 10', '15라뎀')가 가리키는 옵션
    2) 나머지는 순서대로: 범위 안에 들어가는 다음 변동옵 (범위 밖이면 그 옵션을 건너뛴다)
    3) 그래도 남은 숫자는 아직 빈 변동옵 중 범위가 맞는 것. 못 맞추면 빈 dict."""
    var = [(i, ln) for i, ln in enumerate(d["lines"]) if is_var(ln) and var_slot(ln) is not None]
    if not var:
        return {}
    t = NOT_STAT.sub(" ", title.lower())
    t = re.sub(r"[x*×]\s*\d+", " ", t)
    toks = [(m.start(), m.end(), int(m.group(1))) for m in re.finditer(r"(?<![\d.])-?(\d{1,4})(?![\d.])", t)]
    out, left = {}, []

    def fits(ln, n):
        lo, hi = ln["v"][var_slot(ln)]
        x = -abs(n) if lo < 0 else abs(n)
        return x if lo <= x <= hi else None

    for a, b, n in toks:
        near = t[max(0, a - 4):a] + " " + t[b:b + 4]
        hit = None
        for pat, keys in SLANG:
            if re.search(pat, near):
                for i, ln in var:
                    if i not in out and any(ln["k"] == k for k in keys) and fits(ln, n) is not None:
                        hit = i
                        break
            if hit is not None:
                break
        if hit is not None:
            out[hit] = fits(d["lines"][hit], n)
        else:
            left.append(n)
    k, rest = 0, []
    for n in left:
        placed = False
        while k < len(var):
            i, ln = var[k]
            k += 1
            if i in out:
                continue
            x = fits(ln, n)
            if x is not None:
                out[i] = x
                placed = True
                break
        if not placed:
            rest.append(n)
    for n in rest:
        for i, ln in var:
            if i not in out and fits(ln, n) is not None:
                out[i] = fits(ln, n)
                break
    return out


def vals_by_key(d, vals):
    """{줄 번호: 값} → {옵션 이름표 k: 값} (거래 내역 파일에 남길 때)."""
    return {d["lines"][i]["k"]: v for i, v in vals.items()}


def vals_by_index(d, vals):
    """{옵션 이름표 k: 값} → {줄 번호: 값} (거래 내역 파일에서 읽을 때). 이 아이템에 없는 이름표는 버린다."""
    idx = {}
    for i, ln in enumerate(d["lines"]):
        idx.setdefault(ln["k"], i)
    return {idx[k]: v for k, v in (vals or {}).items() if k in idx}


def distance(d, mine, theirs):
    """내 변동옵 수치와 거래 글 수치의 차이 (범위 폭 기준 0~1 평균).
    겹치는 옵션이 내 변동옵의 절반 이상(2개 이상이면 최소 2개)이 아니면 None — '경험치 10'만 적힌 글을
    세 옵션이 다 있는 내 애니와 비슷하다고 하지 않는다."""
    diffs = []
    for i, x in mine.items():
        if i in theirs:
            ln = d["lines"][i]
            lo, hi = ln["v"][var_slot(ln)]
            diffs.append(abs(x - theirs[i]) / max(abs(hi - lo), 1))
    need = 1 if len(mine) <= 1 else max(2, (len(mine) + 1) // 2)
    return sum(diffs) / len(diffs) if len(diffs) >= need else None
