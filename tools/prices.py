"""수집한 경매 데이터에서 아이템별 시세를 계산한다.

사용:  python tools/prices.py            → data/prices.json, docs/시세리포트.md 생성
       python tools/prices.py --days 3   → 최근 3일 낙찰 건만 사용

원칙: 헷갈리는 제목은 버린다. 틀린 시세를 보여주느니 안 보여주는 게 낫다.
"""
import argparse
import collections
import json
import re
import sqlite3
import statistics
import sys
import time
from pathlib import Path

import apppaths  # noqa: E402

ROOT = apppaths.HOME  # 결과(시세표·사람이 읽는 표)를 쓰는 곳
DATA = apppaths.DATA
DICT = apppaths.DICT  # 게임 아이템 이름 사전·카큐 사전 (읽기 전용). 게임 폴더·모드 폴더는 읽지 않는다

RUNES_EN = ["El", "Eld", "Tir", "Nef", "Eth", "Ith", "Tal", "Ral", "Ort", "Thul", "Amn", "Sol",
            "Shael", "Dol", "Hel", "Io", "Lum", "Ko", "Fal", "Lem", "Pul", "Um", "Mal", "Ist",
            "Gul", "Vex", "Ohm", "Lo", "Sur", "Ber", "Jah", "Cham", "Zod"]
PRICED = {"MISCELLANEOUS": "misc", "UNIQUE": "unique", "SET": "set", "NORMAL": "base", "RUNE_WORD": "runeword"}
CLASS_WORDS = [("소서", "원소", "소소"), ("팔라", "기사"), ("네크", "강령"), ("바바", "야만"), ("아마",),
               ("드루",), ("어쌔", "암살", "어썌", "어쎄"), ("악술", "악마", "워록", "악사")]
# 흔한 낱말과 겹쳐 오인되는 별칭 (혼돈 = 스킬 계열, 파괴 = 파괴참·파괴 열쇠)
ALIAS_BLOCK = {"혼돈", "파괴", "장기", "징표"}
EN_FIX = {("Latent Bone Break", "잠복하는 칠흑의 천공"): "Latent Black Cleft",  # (사이트 영문명, 한국어 이름) → 바른 영문명
          ("Renewed Bone Break", "새로워진 칠흑의 천공"): "Renewed Black Cleft"}
# 종류 이름일 뿐인 사전 항목: 다른 아이템과 같이 나오면 무시 (예: '하이로드 목걸이'의 목걸이)
PART_WORDS = {"투구": ["투구", "뚜껑", "뚜", "머리", "뚜컹"], "갑옷": ["갑옷", "갑", "갑바", "갑빠"],
              "글러브": ["장갑", "글러브"], "부츠": ["부츠", "신발"], "워록 마법서": ["책", "고문서", "고서", "마법서", "방패"]}  # 워록 보조손은 '방패'라고도 부름
GENERIC = {"Ring", "Amulet", "Boots", "Belt", "Helm", "Gloves", "Jewel", "Grand Charm", "Small Charm",
           "Large Charm", "Gold", "Armor", "Shield", "Sling"}
# 'X작' (X를 박아 만든 장비). '시작'·'제작'·'공작'·'창작'·'동작'의 '작'은 아니다 (2026-12-13: 재료 거래 117건이 이런 글이었다)
MADE_WITH = re.compile(r"(?<![시제공창동])작(?=$|[\s\)\],.!/~]|[0-9])")
# 제목에 이 단어가 있으면 밑바탕(흰템) 거래가 아니다
# 쌍패('패' 옵션 둘)·쌍흡(라흡+마흡)·패블·패힛도 흰템엔 안 붙는다 — '쌍패 모너크 4솟'이 흰 모너크 거래로 섞여
# 흰템 값이 부풀던 것 (2026-12-16)
NOT_BASE = re.compile(r"레어|매직|유닉|유니크|크래|세트|셋템|룬워드|작$|작\s|쌍패|쌍흡|패블|패힛")
# 제목에 매직·레어 옵션이 적혀 있으면 흰템이 아니다 ('2악술 20패캐 2솟 써클릿'). 증뎀·방상·내구는 고급 흰템에도 붙으므로 뺀다
# 직업 스킬(3심연 크리스·3스킬 활)·올레(팔라 방패)·어레·명중은 흰템에도 원래 붙으므로 뺀다.
# 패캐는 흰템엔 없다. 메디(명상) = 통찰 룬워드
AFFIX = re.compile(r"\d\s*(?:패[캐케]|달려|공[속석]|매찬|라레|파레|콜레|포레|피(?![해제증])|라잎|라이프|생명|마나|"
                   r"민첩|에너지|맥|흡(?!수)|메디|명상)|[피마]흡")
# 써클릿류는 흰템에 스킬이 안 붙는다 → '3화염 써클릿' 같은 옵션 표기는 전부 매직·레어
CIRCLETS = {"Circlet", "Coronet", "Tiara", "Diadem"}
CIRCLET_AFFIX = re.compile(r"\d\s*(?!솟|소켓|숏|홈|옵|방|내구|개|게|분|cp|CP|점)[가-힣]")


def magic_like(en, title):
    """흰템 이름이지만 제목의 옵션 표기로 보아 매직·레어 거래인가."""
    return bool(NOT_BASE.search(title) or AFFIX.search(title) or (en in CIRCLETS and CIRCLET_AFFIX.search(title)))
# '알'(룬·보석 '베르 2알'), 'EA'·'Ea' 도 수량이다 (2차 적대 리뷰 #14·1차 F-11)
QTY = re.compile(r"(\d+)\s*(?:개|게(?![가-힣])|장|점|ea|셋|세트|묶음|줄|알(?!리바|두르))|[xX*]\s*(\d+)", re.I)
QTY_WORDS = {"두개": 2, "두점": 2, "두장": 2, "세개": 3, "세점": 3, "세장": 3, "네개": 4, "다섯개": 5}
SOCKET = re.compile(r"(\d)\s*(?:솟|소켓|숏|홈|옵)")


def nospace(s):
    return re.sub(r"[\s\-_·.,'’`\"()\[\]/]+", "", s).lower()


def load_json(path):
    return json.loads(Path(path).read_bytes().decode("utf-8-sig"))


def clean_text(s):
    """색 코드·특수 기호를 뺀 순수 글자만 남긴다."""
    s = re.sub(r"ÿc.", "", s)
    s = re.sub(r"[\ue000-\uf8ff①-⑳²³★*【】]", "", s)
    s = re.sub(r"[\[{][^\]}]*[\]}]", "", s)
    return s


def build_string_index():
    """영문명·한글명 → (문자열 파일, Key). 게임 원본 이름 사전(data/game-names.json) 기준.
    개인 모드가 바꿔 놓은 이름은 alt 로 같이 들어 있어, 원본 게임에서도 그 모드에서도 같은 색인을 쓴다.
    (예전엔 내 PC의 모드 백업 폴더를 직접 읽어서 다른 PC에서는 시작도 못 했다.)"""
    idx = {}
    names = load_json(DICT / "game-names.json")["names"]
    items = [e for e in names if e["f"] != "item-runes.json"]  # 아이템 이름 (+ 접두어 파일에 든 일반 등급 보석 4종)
    for e in items:
        idx.setdefault(e["k"].lower(), (e["f"], e["k"]))
    passes = (("en", r"[A-Za-z][A-Za-z'’\- ]*"), ("ko", r"[가-힣][가-힣 ]*"), ("alt", r"[가-힣][가-힣 ]*"))
    for field, pattern in passes:  # 원본 이름이 모드 이름보다 먼저 자리를 잡는다
        for e in items:
            for text in (e.get("alt", []) if field == "alt" else [e[field]]):
                for line in clean_text(text).split("\n"):
                    m = re.match(pattern, line.strip())
                    if m and len(m.group(0).strip()) >= 2:
                        idx.setdefault(m.group(0).strip().lower(), (e["f"], e["k"]))
    for i, rune in enumerate(RUNES_EN, 1):
        idx[f"{rune} rune".lower()] = ("item-runes.json", f"r{i:02d}")
    for e in names:
        if e["f"] == "item-runes.json" and e["k"].startswith("Runeword"):
            for text in [e["en"], e["ko"]] + e.get("alt", []):
                name = clean_text(text).split("\n")[-1].strip().lower()
                if len(name) >= 2:
                    idx.setdefault(name, (e["f"], e["k"]))
    return idx


def build_catalog():
    items = load_json(DICT / "dict-fast-item-list.json")["rval"]["data"]
    extra = load_json(apppaths.RES / "tools" / "aliases.json")
    sidx = build_string_index()
    catalog, alias_sets = {}, {}
    for it in items:
        en, ko, rarity = it["en"], it["ko"], it["itemRarityType"]
        if rarity in ("MAGIC", "RARE", "CRAFTED"):
            continue  # 종류 묶음이라 개별 아이템이 아님
        if rarity == "RUNE_WORD":  # '영혼 - 방패', '영혼 - 검' 은 같은 룬워드
            en, ko = en.split(" - ")[0], ko.split(" - ")[0]
        # 사이트 사전은 마법 파괴참(칠흑의 천공)을 물리 파괴참(뼈의 분쇄)과 같은 영문명으로 올려 두었다 → 이름이 합쳐져
        # '잠복하는 칠흑의 천공' 거래가 '잠복하는 뼈의 분쇄'로 셌다 (2026-12-17). 한국어 이름으로 바로잡는다
        en = EN_FIX.get((en, ko), en)
        aliases = {ko} | {a for a in (it.get("aliasesKo") or []) if a}
        if en.endswith(" Rune") and en[:-5] in RUNES_EN:
            short = ko.replace(" 룬", "")
            if len(short) >= 2 and short != "참":
                aliases.add(short)  # '베르', '수르' 처럼 룬을 빼고 부르는 경우
        if en.startswith("Horazon's") and it.get("labelKo"):
            # 호라존 세트는 '호라존 신발', '호라존 갑옷' 처럼 부위로 부른다
            for w in PART_WORDS.get(it["labelKo"], [it["labelKo"]]):
                aliases.add("호라존" + w)
                aliases.add("호라즌" + w)
        if en not in catalog:  # 사전에 같은 아이템이 여러 번 있다 → 별칭을 합친다
            kind = PRICED.get(rarity, "other")
            if kind == "misc" and (" Set" in en or "Sets" in en or en == "Gold" or en.startswith("Any ")):
                kind = "other"
            catalog[en] = {"en": en, "ko": ko, "kind": kind,
                           "string": sidx.get(en.lower()) or sidx.get(ko.lower())}
            alias_sets[en] = set()
        alias_sets[en] |= aliases
    alias_map = {}
    for en, aliases in alias_sets.items():
        aliases = (aliases | set(extra.get(en, []))) - ALIAS_BLOCK
        aliases = {nospace(a) for a in aliases}
        aliases = {a for a in aliases if len(a) >= 2 and "dlc" not in a and a not in ALIAS_BLOCK}
        for a in aliases:
            # 같은 별칭을 여러 아이템이 쓰면 구분 불가 → 사용 안 함
            alias_map[a] = None if a in alias_map and alias_map[a] != en else en
    # 사이트 사전에서 영문명이 겹쳐 빠진 아이템을 직접 보충한다 (마법 파괴참이 물리 파괴참과 같은 영문명으로 등록돼 있음)
    for en, ko in (("Latent Black Cleft", "잠복하는 칠흑의 천공"), ("Renewed Black Cleft", "새로워진 칠흑의 천공")):
        if en not in catalog:
            catalog[en] = {"en": en, "ko": ko, "kind": "unique", "string": sidx.get(ko.lower())}
    # aliases.json에 직접 적은 은어는 사전끼리의 충돌보다 우선한다 (예: '샤코' = 할리퀸 관모, 흰템 샤코 아님)
    for en, words in extra.items():
        if en in catalog:
            for w in words:
                alias_map[nospace(w)] = en
    alias_list = sorted(((a, en) for a, en in alias_map.items() if en), key=lambda x: -len(x[0]))
    return catalog, alias_list


def find_items(text, alias_list):
    """제목에 들어있는 아이템들. 긴 별칭부터 찾고, 겹치는 짧은 별칭은 무시한다."""
    found, taken = [], [False] * len(text)
    for alias, en in alias_list:
        start = text.find(alias)
        while start != -1:
            span = range(start, start + len(alias))
            if not any(taken[i] for i in span):
                for i in span:
                    taken[i] = True
                if en not in found:
                    found.append(en)
            start = text.find(alias, start + 1)
    return found


# 묶음·구매 글: '조던 외 10종 일괄', '창고정리', '…등등', '애니참 여러개', '말룬 한개 삽니다'
# ('외'는 '신발제외' 같은 정상 글이 있어 '외 잡템'·'외 2종'·'외 꽁'처럼 묶음이 분명할 때만. '매입'은 '경매입니다'에 걸려 뺀다)
# '키셋'·'열쇠 세트' = 공포·증오·파괴 열쇠 한 벌 (한 가지 열쇠 값이 아니다 — 2차 적대 리뷰 #14)
BUNDLE = re.compile(r"일괄|등등|창고\s*(정리|대방출)|싹\s*다|여러\s*(개|장)|삽니다|구합니다|구해요|키\s*셋|키\s*세트|열쇠\s*(셋|세트)"
                    r"|(?<!제)외(?=\s*(\d+\s*[종개]|잡템|꽁))")


# 오팔맥 반지: 원소 낱말이 이름과 떨어져 쓰인다 ('화피 오팔맥', '오팔맥 번개 4/7/3/2', '물리오팔맥')
OPAL_ELEMENTS = [("화염", r"화염|화피"), ("냉기", r"냉기|냉피"), ("번개", r"번개|번피"), ("독", r"독"),
                 ("마법", r"마피|마법"), ("물리", r"물리|물피|피해\s*증가|피증")]


def opal(title, catalog):
    """'오팔맥' 제목 → 원소가 하나로 정해지면 그 반지의 영문명 목록([en]), 아니면 []."""
    hit = [k for k, pat in OPAL_ELEMENTS if re.search(pat, title)]
    if len(hit) != 1:
        return []
    return [en for en, it in catalog.items() if it["kind"] == "unique" and it["ko"].startswith(f"오팔맥 {hit[0]} ")]


RUNE_KO = {"엘", "엘드", "티르", "넥", "에드", "이드", "탈", "랄", "오르트", "주울", "앰", "솔", "샤엘", "돌", "헬", "이오", "룸",
           "코", "팔", "렘", "풀", "움", "말", "이스트", "굴", "벡스", "오움", "로", "수르", "베르", "자", "참", "자드"}
_RUNE_NUM = re.compile(r"(\d+)\s*(%s)(?:\s*룬)?(?![가-힣])" % "|".join(sorted(RUNE_KO, key=len, reverse=True)))


def rune_bundle(title, ko):
    """'4굴 1움 1풀룬' 처럼 숫자를 붙인 다른 룬 이름이 함께 있는가 (ko: 찾은 룬 이름 '풀 룬')."""
    me = ko.replace(" 룬", "").replace("룬", "")
    return any(name != me for _, name in _RUNE_NUM.findall(title))


def parse(title, catalog, alias_list):
    """제목 → (영문명, 조건, 수량). 못 믿겠으면 None."""
    found = find_items(nospace(title), alias_list)
    if "오팔맥" in nospace(title) and not [f for f in found if f not in GENERIC]:  # '…오팔맥 반지' 의 반지는 종류 이름
        found = opal(title, catalog)
    if len(found) > 1:  # '하이로드 목걸이' 의 목걸이처럼 종류 이름은 뺀다
        found = [f for f in found if f not in GENERIC]
    carrier = None
    if len(found) == 2:
        kinds = {catalog[f]["kind"]: f for f in found}
        if set(kinds) == {"base", "runeword"}:  # '모너크 영혼' = 모너크에 만든 영혼
            carrier, found = catalog[kinds["base"]], [kinds["runeword"]]
        elif set(kinds) in ({"base", "unique"}, {"base", "set"}):  # '선혈기수(유닉워부츠)'
            found = [kinds.get("unique") or kinds.get("set")]
    if len(found) != 1 or "+" in title or "포함" in title or BUNDLE.search(title):
        return None  # 못 찾았거나 여러 아이템 묶음·구매 글
    item = catalog[found[0]]
    kind = item["kind"]
    if kind == "other":
        return None
    if kind == "misc" and MADE_WITH.search(title):
        return None  # 'X작' = X를 박은 장비 거래('퍼다작 유니크 자카룸', '우움작 스쿨더') — 룬·보석 거래가 아니다
    if kind == "runeword" and re.search(r"룬|베이스|베이(?!비)|재료|만들|작업|뼈대|[가-힣](?<![사전])용(?![가-힣])", title):
        # '통찰룬셋'(재료 룬 묶음), '영혼 베이스 4솟 모너크'(만들 바탕), '통찰용 에테 4솟 쓰레셔'·'작업용'·'뼈대'
        # — 완성 룬워드 거래가 아니다 (1차 F-10)
        return None
    if kind == "misc" and found[0].endswith(" Rune") and rune_bundle(title, item["ko"]):
        return None  # '4굴 1움 1풀룬' — 여러 룬을 한 글에 묶어 판 것 (풀 룬 한 개 값이 아니다)
    m = QTY.search(title)
    qty = int(m.group(1) or m.group(2)) if m else 1
    if not m:
        compact = title.replace(" ", "").replace("두개골", "")  # 거인 두개골 · 안다리엘의 두개골 의 '두개'는 수량이 아니다
        qty = next((n for w, n in QTY_WORDS.items() if w in compact), 1)
    if qty < 1 or qty > 200:
        return None
    # 유니크 '무형의 날붙이'는 이름에 '무형'이 든다 → 이름을 떼고 본다 (팝업 쪽 match.describe 와 같게)
    eth_title = re.sub(r"무형의\s*날붙이", "", title)
    eth = bool(re.search(r"에테|에데|무형", eth_title)) and not re.search(r"[노논비]\s*에테|에테\s*(제외|x|X|ㄴ|아님|아닌|아니)", eth_title)
    unid = "미확" in title
    prime = "으뜸" in title  # DLC 상위 등급. 값이 크게 달라 따로 집계한다
    sock = SOCKET.search(title)
    sockets = "0" if re.search(r"노\s*솟|무\s*솟|노\s*소켓", title) else (sock.group(1) if sock else "?")
    if item["en"] == "Kris" and sockets in ("4", "5", "6"):
        item = catalog["Crystal Sword"]  # 크리스는 3솟까지. '5솟 크리스'는 크리스탈 소드를 줄여 부른 것
    if kind == "misc":
        variant = ""
    elif kind == "base":
        sup = bool(re.search(r"고급|상급|슈페|슈피", title))
        if re.search(r"(?<![가-힣])(꿈|부|용|뼈|비)(?![가-힣])", title):
            return None  # 이름이 한 글자인 룬워드('용 아콘 에테' = 아콘 플레이트에 만든 '용')는 사전 이름 찾기에 안 걸린다
        if magic_like(item["en"], title) or not (eth or sup or sockets != "?"):
            return None  # 밑바탕 거래라는 근거가 없음
        variant = f"{'에테' if eth else ''}{'고급' if sup else ''}{sockets + '솟' if sockets != '?' else ''}"
    elif kind == "runeword":
        # 같은 룬워드라도 바탕(에테 쓰레셔 / 콜불 / 모너크)에 따라 값이 다르다
        # 베이스 이름 전체 (네 글자로 자르면 콜로서스 블레이드·소드·불즈가 한 칸이 됐다 — 1차 T9)
        base = carrier["ko"].replace(" ", "") if carrier else ""
        variant = f"{'에테' if eth else ''}{base}" or "일반"
    else:
        if item["en"] in ("Hellfire Torch",):
            cls = next((ws[0] for ws in CLASS_WORDS if any(w in title for w in ws)), None)
            anything = re.search(r"묻", title)  # '묻지마' = 아무 횃불 (최저가 기준)
            if not cls and not unid and not anything:
                return None
            variant = "미확" if unid else (cls or "묻지마")
        else:
            variant = "미확" if unid else ("에테" if eth else "감정")
        if prime:
            variant = "으뜸" + variant
    return item["en"], variant, qty


# 잡주얼 = 옵션 상관없는 매직 주얼(크래프트 재료). 늘 '잡주얼 50개'처럼 묶음으로 거래된다.
JUNK_JEWEL = re.compile(r"잡\s*[주쥬]얼|잡[주쥬](?![가-힣])|헬표\s*(?:잡\s*)?[주쥬]얼|헬\s*잡?\s*[주쥬]얼")
# 같이 있으면 잡주얼만의 거래가 아니다 (퍼자+랄+잡주얼 = 크래프트 재료 세트 등)
JUNK_OTHER = re.compile(r"자수정|퍼자|루비|토파즈|사파|에메랄|다이아|해골|퍼보|보석|랄|룬|\+|,|/|&|참(?!고)|열쇠|키|정수|세계석|"
                        r"샷|등등|외|셋|세트|or|아무거나")
JUNK_EN, JUNK_KO = "Junk Jewel Lot", "잡주얼"


def junk_jewel(title):
    """'잡주얼 50개' → 50. 잡주얼만 사고판 글이 아니거나 수량을 모르면 None."""
    m = JUNK_JEWEL.search(title)
    if not m:
        return None
    rest = title[:m.start()] + " " + title[m.end():]
    rest = re.sub(r"\d+\s*공역|헬표", " ", rest)
    if JUNK_OTHER.search(rest):
        return None
    q = QTY.search(title)
    n = int(q.group(1) or q.group(2)) if q else None
    if n is None:
        b = re.match(r"\s*(\d{1,3})(?!\s*(?:분|cp|원|막|솟|공역|\d))", title[m.end():])
        n = int(b.group(1)) if b else None
    return n if n and 2 <= n <= 500 else None


def bundle_stats(sales):
    """sales: [(총액, 수량)] → 묶음 거래 요약. 묶음이 드문 물건이면 None."""
    multi = [q for _, q in sales if q > 1]
    if len(sales) < 5 or len(multi) / len(sales) < 0.5:
        return None
    sizes = collections.Counter(multi).most_common(2)
    lot = {}
    for size, _ in sizes:
        totals = [t for t, q in sales if q == size]
        lot[str(size)] = round(statistics.median(totals))
    return {"share": round(len(multi) / len(sales), 2), "sizes": [[q, n] for q, n in sizes], "lot_mid": lot}


def summarize(prices):
    prices = sorted(prices)
    n = len(prices)
    q = statistics.quantiles(prices, n=4) if n >= 4 else [prices[0], statistics.median(prices), prices[-1]]
    return {"n": n, "low": round(q[0]), "mid": round(statistics.median(prices)), "high": round(q[2]),
            "min": round(prices[0]), "max": round(prices[-1])}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7, help="최근 며칠치 낙찰만 쓸지")
    args = ap.parse_args()

    catalog, alias_list = build_catalog()
    db = sqlite3.connect(apppaths.ro_uri(DATA / 'chaoscube.sqlite'), uri=True)
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - args.days * 86400))
    rows = db.execute(
        "SELECT title, now_price, end_date FROM auction "
        "WHERE status='COMPLETED_AUCTION' AND now_price>0 AND end_date>=?", (since,)).fetchall()

    groups = collections.defaultdict(list)
    lots = collections.defaultdict(list)  # (영문명, 조건) → [(총액, 수량)]
    unmatched = collections.Counter()
    catalog[JUNK_EN] = {"en": JUNK_EN, "ko": JUNK_KO, "kind": "misc", "string": None}
    for title, price, _ in rows:
        hit = parse(title, catalog, alias_list)
        if not hit:
            n = junk_jewel(title)
            hit = (JUNK_EN, "", n) if n else None
        if hit:
            en, variant, qty = hit
            groups[(en, variant)].append(price / qty)
            lots[(en, variant)].append((price, qty))
        else:
            unmatched[re.sub(r"\d+", "N", nospace(title))[:30]] += 1

    out = {}
    for (en, variant), prices in groups.items():
        item = catalog[en]
        entry = out.setdefault(en, {"ko": item["ko"], "kind": item["kind"],
                                    "string": item["string"], "variants": {}})
        entry["variants"][variant] = summarize(prices)
        if item["kind"] == "misc":  # 묶음 정보는 잡템(룬·보석·열쇠·정수·잡주얼)만. 장비는 묶음 거래를 거의 안 한다
            b = bundle_stats(lots[(en, variant)])
            if b:
                entry["variants"][variant]["bundle"] = b
    span = db.execute("SELECT MIN(end_date), MAX(end_date) FROM auction WHERE status='COMPLETED_AUCTION'").fetchone()
    result = {"generated": time.strftime("%Y-%m-%d %H:%M"), "source": "chaoscube", "unit": "CP",
              "data_from": span[0], "data_to": span[1], "sales_total": len(rows),
              "sales_matched": sum(len(p) for p in groups.values()), "items": out}
    apppaths.write_text(DATA / "prices.json", json.dumps(result, ensure_ascii=False, indent=1))

    lines = [f"# 시세 리포트 ({result['generated']})", "",
             f"- 출처: 카오스큐브 래더 소코 경매 낙찰 완료 건, 단위 CP",
             f"- 기간: {str(span[0])[:16]} ~ {str(span[1])[:16]}",
             f"- 낙찰 {len(rows)}건 중 {result['sales_matched']}건 해석 성공", "",
             "| 아이템 | 조건 | 건수 | 하위25% | 중앙값 | 상위25% | 툴팁 표시 |", "|---|---|---|---|---|---|---|"]
    ranked = sorted(out.items(), key=lambda kv: -sum(v["n"] for v in kv[1]["variants"].values()))
    for en, e in ranked:
        for variant, s in sorted(e["variants"].items(), key=lambda kv: -kv[1]["n"]):
            lines.append(f"| {e['ko']} | {variant or '-'} | {s['n']} | {s['low']} | {s['mid']} | {s['high']} "
                         f"| {'가능' if e['string'] else '키 없음'} |")
    lines += ["", "## 해석 못 한 제목 상위 (은어 사전 보강 대상)", ""]
    lines += [f"- {t} ({n}건)" for t, n in unmatched.most_common(60)]
    (ROOT / "docs" / "시세리포트.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"낙찰 {len(rows)}건 중 {result['sales_matched']}건 해석, 아이템 {len(out)}종 → data/prices.json")


if __name__ == "__main__":
    main()
