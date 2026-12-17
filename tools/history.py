"""최근 거래 내역과 '4가지 분류'를 만든다 → data/history.json (팝업이 읽는다). 끝나면 수집 DB 의 오래된 글을 지운다.

사용:  python tools/history.py              (최근 30일 내역, 분류는 최근 14일)
       python tools/history.py --days 30 --judge 14
       python tools/history.py --db 사본.sqlite --out 사본.json --no-prune   (테스트용)

대표 가격을 하나로 정하지 않는다 (사용자 결정 2026-12-09: 래더 시즌 초반과 중후반 값 차이가 커서
'보통 얼마'가 매번 달라진다). 대신
- 분류 4가지: 싸고 잘 팔림 / 싸고 잘 안 팔림 / 비싸고 잘 팔림 / 비싸고 잘 안 팔림 (+ 거래 기록 없음)
  · 싸다 = 가장 최근 낙찰 20건(그보다 적으면 있는 만큼)의 가운데 값이 999 CP 이하.
    판매 글은 올라왔는데 하나도 안 팔렸으면 안 팔린 글의 시작가 가운데 값으로 본다
    (14일 전체로 보면 시즌 초반의 비싼 거래가 섞인다 — 굴 룬이 요즘 800대인데 14일 가운데 값은 1천을 넘었다)
  · 잘 팔림 = 최근 14일 낙찰 20건 이상(주 10건쯤), 또는 5건 이상이면서 올라온 판매 글의 40% 이상이 팔림
    (베르처럼 아주 잘 팔리는 것도 같은 물건을 여러 번 다시 올려 낙찰률은 30%대로 나온다 → 건수만으로도 '잘 팔림')
    → 글은 올라오는데 거의 안 팔리는 것(낙찰 0~2건)은 '잘 안 팔림'이다 (2026-12-09 사용자 결정:
      거래가 없는 것을 '판단 보류'로 두지 않는다)
  · 최근 14일 올라온 판매 글이 하나도 없으면 '거래 기록 없음'
  · '판단 보류'는 팝업 쪽에서 내가 못 읽었거나(홈 수) 자료를 모으지 않는 종류일 때만 쓴다
- 실제 낙찰 내역(날짜·낙찰가·글 제목)을 그대로 보여 준다.

수집 DB 보관 (2026-12-16 사용자 결정: 한 달만 남기되, 드물게 나오는데 나오면 팔리고 값도 꽤 되는 것은 남긴다)
- 30일(KEEP_DAYS)이 지난 글은 지운다.
- 단, 최근 30일 판매 글이 RARE_LISTED 개 이하인 아이템·옵션 조합(= 드물게 나오는 것)의 999 CP 넘는 낙찰은
  조합마다 최근 RARE_KEEP 건까지 RARE_MAX_DAYS 일 동안 남기고, 팝업에 '예전 낙찰'로 보여 준다 (variant 의 "old").
  그 조합이 나중에 흔해지면(최근 글이 많아지면) 옛 낙찰은 지운다 — 최근 거래로 충분하다.
- 지우는 기준 시각은 PC 시계와 '받은 자료의 마지막 시각' 중 이른 쪽에서 센다 (PC 시계가 틀려도 자료를 몽땅 지우지 않게).
- VACUUM 은 하지 않는다: 지운 자리는 새로 받는 글이 다시 쓰므로 파일이 한 달치 크기에서 더 커지지 않는다.

빼는 글: '삽니다'(역경매) 낙찰, 여러 아이템 묶음('+', '포함'), 룬워드 재료·바탕 글.
유니크·세트·룬워드는 제목의 숫자를 게임 원본 범위표(rolls.py)로 옵션 수치에 맞춰 둔다 → 팝업이 비슷한 옵션 거래를 먼저 보여 준다.
"""
import argparse
import collections
import datetime
import json
import re
import sqlite3
import statistics
import sys
import time
from pathlib import Path

import magic_rare as MR
import prices as P
import rolls as R

# history.json 형식 번호. 팝업(match.FORMAT)과 다르면 그 파일을 쓰지 않고, 앱이 받아 둔 거래로 곧바로 다시 계산한다(sell.old_format).
# 2 (2026-12-17): 스킬참·써클릿·장갑의 전투·소환 계열을 직업별로 나눔(팔라전투·바바전투…), 룬워드 베이스 키를 이름 전체로
FORMAT = 2
CHEAP = 999
RECENT = 20  # 싼지 비싼지는 가장 최근 이만큼의 낙찰로 본다
GOOD_MIN, GOOD_RATE = 5, 0.40
BUSY = 20  # 판단 기간에 이만큼 팔리면 낙찰률과 상관없이 잘 팔림
HOLD_MIN = 3  # 이보다 적게 팔렸으면 '건수가 적다'고 함께 적는다 (비슷한 옵션 거래만으로 판단할 때의 최소 건수)
SHOW_UNSOLD = 8  # 수치를 못 읽은 유찰 글도 이만큼은 남긴다 (팔린 게 없을 때 '올라온 값' 근거로 보여 주려고)
KEEP = {"unique": 200, "set": 200, "runeword": 200}  # 비슷한 옵션을 찾으려면 넉넉히 (나머지는 KEEP_OTHER)
KEEP_OTHER = 40
ROLLED = ("unique", "set", "runeword")
KEEP_DAYS = 30       # 수집 DB 에 남기는 기간
RARE_LISTED = 5      # 최근 30일 판매 글이 이만큼 이하인 아이템·조합 = 드물게 나오는 것
RARE_KEEP = 10       # 그런 것의 비싼(CHEAP 초과) 낙찰은 조합마다 이만큼까지 30일이 지나도 남긴다
RARE_MAX_DAYS = 180  # 그래도 이보다 오래된 것은 지운다 (래더 시즌이 바뀌면 값이 크게 달라진다)
STAMP = "%Y-%m-%dT%H:%M:%S"


def classify(sold_prices, listed, asks=()):
    """sold_prices: 최근 판단 기간의 낙찰 단가들(최근 것부터), listed: 같은 기간 올라온 판매 글 수(팔린 것 포함),
    asks: 같은 기간 안 팔린 글의 시작가들(최근 것부터).
    → (분류, 설명용 숫자 dict). 분류: cheap_good / cheap_bad / rich_good / rich_bad / none(올라온 글 없음)"""
    n = len(sold_prices)
    listed = max(listed, n)
    if not listed or not (n or asks):
        return "none", {"n": 0, "listed": 0, "rate": None}
    rate = n / listed
    info = {"n": n, "listed": listed, "rate": round(rate, 2)}
    if n:
        recent = list(sold_prices[:RECENT])
        mid = statistics.median(recent)
        # 가운데 값과 10배 넘게 다른 낙찰(장난 입찰·묶음을 1개로 읽은 글)은 싼지 비싼지 가를 때 뺀다 (1차 F-13).
        # 두 건뿐이면 어느 쪽이 동떨어진 것인지 모른다 → 엇갈린다고만 적는다
        if len(recent) >= 3:
            keep = [p for p in recent if mid / 10 <= p <= mid * 10]
            if len(keep) < len(recent):
                info["outliers"] = len(recent) - len(keep)
                mid = statistics.median(keep)
        elif len(recent) == 2 and max(recent) > 10 * max(1, min(recent)):
            info["spread"] = True
        cheap = mid <= CHEAP
    else:  # 올라왔는데 하나도 안 팔림 → 싼지 비싼지는 올라온 값으로
        info["ask"] = round(statistics.median(list(asks)[:RECENT]))
        cheap = info["ask"] <= CHEAP
    good = n >= BUSY or (n >= GOOD_MIN and rate >= GOOD_RATE)
    return ("cheap" if cheap else "rich") + ("_good" if good else "_bad"), info


CAT_WORDS = {
    "cheap_good": "싸고 잘 팔림",
    "cheap_bad": "싸고 잘 안 팔림",
    "rich_good": "비싸고 잘 팔림",
    "rich_bad": "비싸고 잘 안 팔림",
    "none": "거래 기록 없음",
    "hold": "판단 보류",  # 팝업에서만: 못 읽었거나(홈 수) 자료를 모으지 않는 종류
}


def qty_of(kind, title, parsed_qty):
    """장비(유니크·세트·룬워드·흰템)와 매직·레어(kind='magic')는 '2줄레지'·'공속20 장갑'·'3장'의 숫자를 수량으로
    오인하기 쉽다 → 'N개'(매직·레어는 'x3' 도)라고 적었을 때만 (1차 F-11)."""
    if kind == "misc":
        return parsed_qty
    pat = r"(\d+)\s*개|(?<![A-Za-z])[xX×]\s*(\d{1,2})(?!\d)" if kind == "magic" else r"(\d+)\s*개()"
    m = re.search(pat, title)
    n = int(m.group(1) or m.group(2)) if m else 1
    return n if 1 <= n <= 20 else 1


def days_before(iso, days):
    """'2026-12-16T16:52:08.256+09:00' 에서 days 일 전 → '2026-11-16T16:52:08' (그 시간대 그대로). 못 읽으면 None."""
    try:
        return (datetime.datetime.fromisoformat(iso) - datetime.timedelta(days=days)).strftime(STAMP)
    except (TypeError, ValueError):
        return None


def rare_old(old, recent_count):
    """30일 지난 비싼 낙찰들(old: 키 → [(행, 글 번호)], 최근 것부터)과 키별 최근 30일 판매 글 수 →
    남길 것 {키: [행]} 과 그 글 번호 묶음. 최근 글이 RARE_LISTED 개 넘게 올라오는 조합은 남기지 않는다."""
    keep, ids = {}, set()
    for key, lst in old.items():
        if recent_count(key) > RARE_LISTED:
            continue
        lst = lst[:RARE_KEEP]
        keep[key] = [e for e, _ in lst]
        ids.update(i for _, i in lst)
    return keep, ids


def prune(path, cutoff, oldest, keep_ids):
    """수집 DB 에서 cutoff 보다 오래된 글을 지운다. keep_ids 는 oldest 까지 남긴다. → 지운 글 수."""
    db = sqlite3.connect(path, timeout=60)
    try:
        db.execute("CREATE TEMP TABLE keep (id INTEGER PRIMARY KEY)")
        db.executemany("INSERT INTO keep VALUES (?)", [(i,) for i in keep_ids])
        when = "COALESCE(NULLIF(end_date, ''), start_date, fetched_at)"
        n = db.execute(f"DELETE FROM auction WHERE {when} < ? AND ({when} < ? OR id NOT IN (SELECT id FROM keep))",
                       (cutoff, oldest)).rowcount
        db.commit()
        return n
    finally:
        db.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=30, help="내역으로 남길 기간(일)")
    ap.add_argument("--judge", type=float, default=14, help="분류에 쓸 최근 기간(일)")
    ap.add_argument("--db", help="수집 DB (기본: data/chaoscube.sqlite)")
    ap.add_argument("--out", help="결과 파일 (기본: data/history.json)")
    ap.add_argument("--no-prune", action="store_true", help="오래된 글을 지우지 않는다")
    args = ap.parse_args()
    t0 = time.time()
    db_path = Path(args.db) if args.db else P.DATA / "chaoscube.sqlite"
    out_path = Path(args.out) if args.out else P.DATA / "history.json"

    catalog, alias_list = P.build_catalog()
    catalog[P.JUNK_EN] = {"en": P.JUNK_EN, "ko": P.JUNK_KO, "kind": "misc", "string": None}
    db = sqlite3.connect(P.apppaths.ro_uri(db_path), uri=True, timeout=60)
    now = time.time()
    since = P.apppaths.kst_stamp(now - args.days * 86400, STAMP)  # 글 시각이 한국 시간 (1차 T1)
    judge_since = P.apppaths.kst_stamp(now - args.judge * 86400, STAMP)
    data_to = db.execute("SELECT MAX(end_date) FROM auction WHERE status='COMPLETED_AUCTION'").fetchone()[0]
    # 30일 넘은 것을 세는 기준: PC 시계와 받은 자료의 마지막 시각 중 이른 쪽 (PC 시계가 앞서 있어도 자료를 몽땅 지우지 않게)
    keep_days = max(KEEP_DAYS, args.days)
    cutoff = min(filter(None, (P.apppaths.kst_stamp(now - keep_days * 86400, STAMP),
                               days_before(data_to, keep_days))))
    oldest = min(filter(None, (P.apppaths.kst_stamp(now - RARE_MAX_DAYS * 86400, STAMP),
                               days_before(data_to, RARE_MAX_DAYS))))
    rows = db.execute("SELECT id, title, status, kind, now_price, start_price, end_date FROM auction "
                      "WHERE kind='NORMAL_AUCTION' AND status IN ('COMPLETED_AUCTION','OUT_BID') AND end_date>=? "
                      "ORDER BY end_date DESC", (min(oldest, since),)).fetchall()
    db.close()

    defs_cache = {}

    def item_def(en):
        if en not in defs_cache:
            it = catalog[en]
            ds = R.defs(it["ko"], en, it["kind"])
            defs_cache[en] = ds[0] if len(ds) == 1 else None  # 같은 이름이 여럿이면(무지개 단면 등) 숫자를 맞추지 않는다
        return defs_cache[en]

    groups = collections.defaultdict(list)  # (영문명, 상태) → [[끝난 때, 단가, 제목, 수량, 팔림, 수치]]
    magic = collections.defaultdict(list)   # (분류, 조합) → 같은 꼴
    old = collections.defaultdict(list)     # ("item"|"magic", …) → [(같은 꼴, 글 번호)] — 30일 지난 비싼 낙찰
    shown = 0
    for id_, title, status, kind, now_p, start, end in rows:
        sold = status == "COMPLETED_AUCTION"
        price = now_p if sold else start
        if not price or price <= 0:
            continue
        if len(re.findall(r"\d+\s*개", title)) >= 2:
            continue  # '어쌔횃불5개 네크횃불6개 …' 같은 묶음 글
        is_old = end < since
        if is_old and not sold:
            continue  # 30일 지난 유찰 글은 쓰지 않는다
        hit = P.parse(title, catalog, alias_list)
        if not hit:
            n = P.junk_jewel(title)
            hit = (P.JUNK_EN, "", n) if n else None
        when = end[:16]
        key = entry = None
        if hit:
            en, variant, pq = hit
            ik = catalog[en]["kind"]
            qty = qty_of(ik, title, pq)
            vals = None
            if ik in ROLLED and not variant.endswith("미확"):
                d = item_def(en)
                if d:
                    # 줄 번호가 아니라 옵션 이름표(k)로 남긴다: 게임 패치로 옵션표(item-stats.json)를 다시 만들어
                    # 줄 순서가 바뀌어도 거래 수치가 엉뚱한 옵션에 붙지 않게 (읽는 쪽: rolls.vals_by_index)
                    vals = R.vals_by_key(d, R.title_values(d, title)) or None
            key, entry = ("item", en, variant), [when, round(price / qty), P.apppaths.mask_ids(title.strip())[:60], qty, int(sold), vals]
        else:
            mr = MR.classify(title)
            if mr:
                qty = qty_of("magic", title, 1)
                key, entry = ("magic",) + mr, [when, round(price / qty), P.apppaths.mask_ids(title.strip())[:60], qty, int(sold), None]
        if key is None:
            continue
        if is_old:
            if entry[1] > CHEAP:
                old[key].append((entry, id_))
            continue
        shown += 1
        (groups if key[0] == "item" else magic)[key[1:]].append(entry)

    def recent_count(key):
        table = groups if key[0] == "item" else magic
        return len(table.get(key[1:]) or ())  # get: defaultdict 에 빈 칸을 만들지 않는다

    olds, keep_ids = rare_old(old, recent_count)

    def pack(entries, keep, old_rows=None):
        recent = [e for e in entries if e[0] >= judge_since[:16]]
        cat, info = classify([e[1] for e in recent if e[4]], len(recent), [e[1] for e in recent if not e[4]])
        sold_rows = [e for e in entries if e[4]][:keep]
        # 판단 기간의 유찰 글: 수치를 읽은 것은 비슷한 옵션의 낙찰률을 보려고 넉넉히,
        # 못 읽은 것도 몇 개는 남긴다 (팔린 게 없을 때 '이런 값으로 올라왔지만 안 팔림'을 보여 주려고)
        unsold, plain = [], 0
        for e in recent:
            if e[4] or len(unsold) >= keep:
                continue
            if e[5] or plain < SHOW_UNSOLD:
                unsold.append(e)
                plain += not e[5]
        out = {"cat": cat, **info, "rows": sold_rows, "unsold": unsold}
        if old_rows:
            out["old"] = old_rows  # 30일 지났지만 드물게 나와서 남긴 비싼 낙찰 (최근 것부터)
        return out

    items = {}
    for en, variant in set(groups) | {k[1:] for k in olds if k[0] == "item"}:
        it = catalog[en]
        e = items.setdefault(en, {"ko": it["ko"], "kind": it["kind"], "variants": {}})
        e["variants"][variant] = pack(groups.get((en, variant), []), KEEP.get(it["kind"], KEEP_OTHER),
                                      olds.get(("item", en, variant)))
    mags = {}
    for bucket, sig in set(magic) | {k[1:] for k in olds if k[0] == "magic"}:
        mags.setdefault(bucket, {})[sig] = pack(magic.get((bucket, sig), []), KEEP_OTHER, olds.get(("magic", bucket, sig)))

    result = {"format": FORMAT, "generated": time.strftime("%Y-%m-%d %H:%M"), "source": "카오스큐브 래더 소프트코어 경매",
              "unit": "CP", "days": args.days, "judge_days": args.judge, "data_to": data_to,
              "rule": {"cheap": CHEAP, "recent": RECENT, "busy": BUSY, "good_min": GOOD_MIN, "good_rate": GOOD_RATE, "hold_min": HOLD_MIN},
              "keep": {"days": keep_days, "rare_listed": RARE_LISTED, "rare_keep": RARE_KEEP, "rare_max_days": RARE_MAX_DAYS},
              "items": items, "magic": mags}
    P.apppaths.write_text(out_path, json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    cats = collections.Counter(v["cat"] for e in items.values() for v in e["variants"].values())
    print(f"글 {shown}건 → 아이템 {len(items)}종({sum(len(e['variants']) for e in items.values())}상태), "
          f"매직·레어 조합 {sum(len(v) for v in mags.values())}개 · 분류 {dict(cats)} · "
          f"30일 지난 드문 낙찰 {len(keep_ids)}건 남김({len(olds)}종) · {time.time() - t0:.0f}초 → {out_path.name}")
    if args.no_prune or not data_to:
        return
    try:
        gone = prune(db_path, cutoff, oldest, keep_ids)
        print(f"수집 DB 정리: {cutoff[:10]} 보다 오래된 글 {gone}건 지움 (드문 비싼 낙찰 {len(keep_ids)}건은 남김)")
    except sqlite3.Error as ex:  # 다른 프로세스가 오래 쥐고 있으면 다음 번에 지운다 (거래 자료는 이미 만들었다)
        print(f"수집 DB 정리는 다음에: {ex}")


if __name__ == "__main__":
    main()
