"""매직·레어·크래프트 아이템의 거래 글 제목 → 옵션 조합(분류·서명). 팝업·거래 내역(history.py)이 classify() 를 쓴다.

직접 돌리면(옛 리포트):  python tools/magic_rare.py --days 7
결과:  data/prices_magic_rare.json, docs/시세리포트_매직레어.md (2026-12-09부터 팝업은 이 파일을 읽지 않는다)

원칙
- 제목에서 '숫자+옵션이름'(예: 20패캐, 2솟, 3함성)으로 붙어 있는 것만 읽는다.
  '158 37 11' 처럼 이름 없는 숫자는 추측하지 않고 버린다.
- 분류는 카오스큐브 거래소의 인기 매직/레어 분류(스킬참, 패캐링, 써클릿 …)를 따른다.
"""
import argparse
import collections
import json
import re
import sqlite3
import sys
import time

import prices as P

CLASS = {  # 직업 표기 → 통일 이름
    "아마": "아마", "아마존": "아마", "어쌔": "어쌔", "암살": "어쌔", "어쌔신": "어쌔",
    "바바": "바바", "야만": "바바", "드루": "드루", "드루이드": "드루", "네크": "네크", "강령": "네크",
    "팔라": "팔라", "성기사": "팔라", "소서": "소서", "원소": "소서", "악술": "악술", "악마술사": "악술", "워록": "악술",
}
TABS = {  # 스킬 계열 표기 → 통일 이름 (스킬참·스킬 목걸이·써클릿·장갑 공통)
    "번개": "번개", "화염": "화염", "냉기": "냉기", "함성": "함성", "자벨": "자벨", "투창": "자벨",
    "활": "활", "보우": "활", "덫": "덫", "트랩": "덫", "무술": "무술", "마샬": "무술", "그림자": "그림자",
    "전투숙련": "전투숙련", "숙련": "전투숙련", "전투": "전투", "공오": "공격오라", "공격오라": "공격오라",
    "방오": "방어오라", "방어오라": "방어오라", "소환": "소환", "엘리": "원소(드루)", "변신": "변신",
    "독뼈": "독뼈", "독과뼈": "독뼈", "포본": "독뼈", "저주": "저주", "기괴": "기괴", "악마": "악마",
    "혼돈": "혼돈", "패시브": "지속", "지속": "지속",
}
TAB_RE = "|".join(sorted(TABS, key=len, reverse=True))
CLASS_RE = "|".join(sorted(CLASS, key=len, reverse=True))
# 두 직업에 같은 이름으로 있는 계열 → 직업까지 적힌 글만 센다 ('팔라 전투참'과 '바바 전투참'은 값이 다르다 — 2차 적대 리뷰 #11)
SHARED_TABS = {"전투": ("팔라", "바바"), "소환": ("네크", "드루")}


def with_class(tab, title):
    """두 직업이 같이 쓰는 계열이면 '팔라전투'처럼 직업을 붙인다. 직업을 못 찾으면 None (어느 쪽인지 모름)."""
    if tab not in SHARED_TABS:
        return tab
    m = re.search(CLASS_RE, title)
    cls = CLASS[m.group(0)] if m else None
    return f"{cls}{tab}" if cls in SHARED_TABS[tab] else None

# 숫자+옵션 이름
TOKENS = {
    "패캐": r"(\d{1,2})\s*패[캐케]",
    "솟": r"(\d)\s*(?:솟|소켓)",
    "피": r"(\d{1,3})\s*(?:피(?!해)|라잎|라이프|생명력?)",
    "달려": r"(\d{1,2})\s*달려",
    "올레": r"(\d{1,2})\s*(?:올레지?|올래|모저|모든\s*저항)",
    "증뎀": r"(\d{1,3})\s*(?:증뎀|증댐|뎀증|ed|ED)",
    "맥뎀": r"(\d{1,2})\s*맥\s*뎀",
    "공속": r"(\d{1,2})\s*%?\s*공[속석]",
    "매찬": r"(\d{1,2})\s*매찬",
    "어레": r"(\d{1,3})\s*어레",
    "맥": r"(\d{1,2})\s*맥(?!뎀)",
    "라레": r"(\d{1,2})\s*라레", "파레": r"(\d{1,2})\s*파레",
    "콜레": r"(\d{1,2})\s*콜레", "포레": r"(\d{1,2})\s*포레",
}
# 쌍흡·듀얼(링) = 라흡과 마흡이 둘 다 붙은 것 ('레어 쌍흡 레지 링' → 듀얼링, 2026-12-16)
FLAGS = {"라흡": r"라흡|생흡|쌍흡|듀얼", "마흡": r"마흡|쌍흡|듀얼", "에테": r"에테", "미확": r"미확"}


def tokens(title):
    t = {}
    for name, pat in TOKENS.items():
        m = re.search(pat, title)
        if m:
            t[name] = int(m.group(1))
    for name, pat in FLAGS.items():
        if re.search(pat, title):
            t[name] = 1
    return t


def skill_tab(title):
    """'3함성', '번개기술참', '2악술' 같은 스킬 표기 → (계열, 수치)."""
    m = re.search(rf"(\d)\s*({TAB_RE})", title) or re.search(rf"({TAB_RE})\s*(\d)(?!\d)", title)
    if m:
        a, b = m.groups()
        n, tab = (a, b) if a.isdigit() else (b, a)
        return TABS[tab], int(n)
    m = re.search(rf"({TAB_RE})\s*(?:기술|스킬|스)?\s*참", title)
    if m:
        return TABS[m.group(1)], None
    return None, None


def class_skill(title):
    """'2악술', '성기사2', '2소서' → (직업, 스킬 수)."""
    m = re.search(rf"(\d)\s*({CLASS_RE})", title) or re.search(rf"({CLASS_RE})\s*(\d)(?!\d)", title)
    if not m:
        return None, None
    a, b = m.groups()
    n, cls = (a, b) if a.isdigit() else (b, a)
    return CLASS[cls], int(n)


# (분류, 아이템 판별 정규식) — 위에서부터 먼저 맞는 것
JEWEL_NOT = re.compile(r"깍|깎|다이|무지개|자락|잡\s*[주쥬]|헬표|헬\s*[주쥬]|수호자|보호자|감시자|우버|"
                       r"[주쥬]얼\s*작|작\s*[주쥬]얼|[주쥬]얼\s*\d+\s*개|\d+\s*개")
BUCKETS = [
    ("주얼", r"[주쥬]얼"),
    ("스몰참", r"스몰\s*참|작은\s*부적|(?:라레|파레|콜레|포레|올레|매찬|맥)\s*참"),
    ("스킬참", rf"(?:{TAB_RE})\s*(?:기술|스킬|스)?\s*참|스킬참|기술참"),
    ("써클릿", r"써클|서클|다뎀|다이어뎀|티아라|코로넷"),
    ("목걸이", r"목걸이|아뮬|(?<![가-힣])목(?![가-힣])"),
    ("반지", r"(?<!주얼)링(?!크)|반지"),
    ("장갑", r"장갑|글러브|(?:투창|자벨|활|보우|패시브|무술)장"),
    ("부츠", r"부츠|신발"),
]
# 이 단어가 있으면 유니크·세트 이야기라 제외
NAMED = re.compile(r"유닉|유니크|세트|셋템|호라존|기드|조던|소조|애니|횃불|새총|불카|베나|대군주|하이로드|"
                   r"마라|탈|안수|알두르|레이븐|칠흑|왜성|드와프|천사|엔젤|피스|자연의|선혈|워트|여행자|"
                   r"샤코|그리폰|초승달|노업|업\s|잠복|파참|파괴")


def signature(bucket, title, t):
    """제목 → 이 분류에서 값을 가르는 옵션 조합 문자열. 판단 불가면 None."""
    if bucket == "주얼":
        if JEWEL_NOT.search(title):
            return None
        parts = [f"{t[k]}{k}" for k in ("공속", "올레", "증뎀", "맥뎀", "라레", "파레", "콜레", "포레", "피") if k in t]
        return " ".join(parts[:2]) if parts else None
    if bucket == "스킬참":
        tab, _ = skill_tab(title)
        tab = with_class(tab, title) if tab else None
        if not tab:
            return None
        return f"{tab}" + (" +피" if t.get("피", 0) >= 20 else "")
    if bucket == "스몰참":
        parts = [f"{t[k]}{k}" for k in ("올레", "피", "라레", "파레", "콜레", "포레", "맥", "어레", "매찬") if k in t]
        return " ".join(parts[:2]) if parts else None
    if bucket in ("써클릿", "목걸이"):
        cls, n = class_skill(title)
        tab, tn = skill_tab(title)
        tab = with_class(tab, title) if tab else None
        parts = []
        if cls and n:
            parts.append(f"{n}{cls}")
        elif tab and tn:
            parts.append(f"{tn}{tab}")
        for k in ("패캐", "솟", "달려", "올레"):
            if k in t:
                parts.append(f"{t[k]}{k}")
        return " ".join(parts) if parts else None
    if bucket == "반지":
        parts = []
        if re.search(r"패[캐케]", title):
            parts.append("패캐")
        if "라흡" in t and "마흡" in t:
            parts.append("듀얼")
        elif "라흡" in t:
            parts.append("라흡")
        elif "마흡" in t:
            parts.append("마흡")
        return "+".join(parts) + "링" if parts else None
    if bucket == "장갑":
        tab, n = skill_tab(title)
        tab = with_class(tab, title) if tab else None
        if not tab:
            return None
        return f"{n or ''}{tab}" + (f" {t['공속']}공속" if "공속" in t else "")
    if bucket == "부츠":
        res = [k for k in ("라레", "파레", "콜레", "포레") if k in t]
        if "레지" in title and not res:
            res = ["레지"]
        parts = []
        if "달려" in t:
            parts.append(f"{t['달려']}달려")
        if res:
            parts.append(f"{len(res)}줄레지" if len(res) > 1 else res[0])
        if "매찬" in t:
            parts.append("매찬")
        return " ".join(parts) if parts else None
    return None


def classify(title):
    if NAMED.search(title) or "+" in title or "포함" in title:
        return None
    for bucket, pat in BUCKETS:
        if re.search(pat, title):
            t = tokens(title)
            sig = signature(bucket, title, t)
            return (bucket, sig) if sig else None
    return None


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--min-n", type=int, default=2, help="리포트 표에 넣을 최소 낙찰 건수")
    args = ap.parse_args()

    catalog, alias_list = P.build_catalog()
    db = sqlite3.connect(P.apppaths.ro_uri(P.DATA / 'chaoscube.sqlite'), uri=True)
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - args.days * 86400))
    rows = db.execute(
        "SELECT title, now_price FROM auction WHERE status='COMPLETED_AUCTION' AND now_price>0 AND end_date>=?",
        (since,)).fetchall()

    groups = collections.defaultdict(list)
    examples = collections.defaultdict(list)
    for title, price in rows:
        if P.parse(title, catalog, alias_list):
            continue  # 유니크·룬 등 이미 다른 표에서 다룬 것
        hit = classify(title)
        if not hit:
            continue
        m = P.QTY.search(title)
        qty = int(m.group(1) or m.group(2)) if m else 1
        if not 1 <= qty <= 20:
            continue
        groups[hit].append(price / qty)
        if len(examples[hit]) < 3:
            examples[hit].append(title.strip())

    out = collections.defaultdict(dict)
    for (bucket, sig), ps in groups.items():
        out[bucket][sig] = dict(P.summarize(ps), examples=examples[(bucket, sig)])
    result = {"generated": time.strftime("%Y-%m-%d %H:%M"), "source": "chaoscube", "unit": "CP",
              "days": args.days, "sales_used": sum(len(v) for v in groups.values()), "buckets": out}
    P.apppaths.write_text(P.DATA / "prices_magic_rare.json", json.dumps(result, ensure_ascii=False, indent=1))

    lines = [f"# 매직·레어 옵션별 시세 ({result['generated']})", "",
             f"- 출처: 카오스큐브 래더 소코 경매 낙찰 완료 건, 최근 {args.days:g}일, 단위 CP",
             f"- 옵션 조합을 읽어낸 낙찰 {result['sales_used']}건 기준. 낙찰 {args.min_n}건 이상인 조합만 표시",
             "- 제목에 '숫자+옵션이름'으로 적힌 것만 읽음. 옵션 수치 세부(예: 레지 몇)는 묶어서 봄", ""]
    for bucket, _ in BUCKETS:
        sigs = {s: v for s, v in out.get(bucket, {}).items() if v["n"] >= args.min_n}
        if not sigs:
            continue
        lines += [f"## {bucket}", "", "| 옵션 조합 | 건수 | 하위25% | 중앙값 | 상위25% | 제목 예 |", "|---|---|---|---|---|---|"]
        for s, v in sorted(sigs.items(), key=lambda kv: -kv[1]["n"]):
            lines.append(f"| {s} | {v['n']} | {v['low']:,} | {v['mid']:,} | {v['high']:,} | {v['examples'][0][:30]} |")
        lines.append("")
    (P.ROOT / "docs" / "시세리포트_매직레어.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"옵션 조합 해석 {result['sales_used']}건, 분류 {len(out)}개 → data/prices_magic_rare.json")


if __name__ == "__main__":
    main()
