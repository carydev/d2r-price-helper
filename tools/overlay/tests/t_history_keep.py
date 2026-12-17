"""수집 DB 보관 테스트: 30일이 지난 글은 지우고, 드물게 나오는데 비싸게 팔린 것만 남겨 '예전 낙찰'로 보여 주는가.
인터넷·게임 없이, 임시 폴더의 가짜 DB로 (몇 초).

사용:  python tools/overlay/tests/t_history_keep.py      (틀리면 종료 코드 1)
규칙: tools/history.py 머리말 '수집 DB 보관' (2026-12-16 사용자 결정)
"""
import datetime
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "overlay"))
import collect  # noqa: E402
import history as H  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
KST = datetime.timezone(datetime.timedelta(hours=9))
ok = True


def check(name, cond, extra=""):
    global ok
    ok &= bool(cond)
    print(("OK " if cond else "X  ") + name + (f"  {extra}" if extra and not cond else ""))


def stamp(days_ago, now):
    return (datetime.datetime.fromtimestamp(now, KST) - datetime.timedelta(days=days_ago)).isoformat(timespec="milliseconds")


def make_db(path, now):
    db = sqlite3.connect(path)
    db.executescript(collect.SCHEMA)
    rows = []

    def add(id_, title, days_ago, price, sold=True, kind="NORMAL_AUCTION"):
        end = stamp(days_ago, now)
        rows.append((id_, "b", title, kind, "COMPLETED_AUCTION" if sold else "OUT_BID", price, price if sold else None,
                     None, 1 if sold else 0, end, end, end[:19]))

    add(1, "2소서 10패캐 10올레 목걸이", 40, 20000)           # 드문 조합의 비싼 낙찰 → 남김
    add(2, "2소서 10패캐 10올레 목걸이", 45, 500)             # 같은 조합이지만 싸다 → 지움
    add(3, "2소서 10패캐 10올레 목걸이", 50, 30000, sold=False)  # 안 팔린 글 → 지움
    add(4, "2소서 10패캐 10올레 목걸이", 200, 40000)          # 180일 넘음 → 지움
    add(5, "2소서 10패캐 10올레 목걸이", 3, 25000)            # 최근 → 그대로
    for i in range(10):                                        # 흔한 것: 최근 글 10개
        add(100 + i, "베르 룬", 1 + i, 7000)
    add(120, "베르 룬", 40, 9000)                              # 흔한 것의 옛 낙찰 → 지움 (최근 거래로 충분)
    add(130, "베르 룬 삽니다", 40, 9000, kind="REVERSE_AUCTION")  # 구매 글 → 지움
    add(140, "레어 쌍흡 레지 링", 60, 12000)                    # 최근 글이 하나도 없는 드문 것 → 남김
    add(150, "아무말 대잔치 팝니다", 40, 50000)                  # 무엇인지 모르는 글 → 지움 (보여 줄 곳이 없다)
    db.executemany("INSERT INTO auction VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()
    db.close()


def ids(path):
    db = sqlite3.connect(path)
    try:
        return {r[0] for r in db.execute("SELECT id FROM auction")}
    finally:
        db.close()


def run(args):
    old_argv = sys.argv
    sys.argv = ["history"] + args
    try:
        H.main()
    finally:
        sys.argv = old_argv


box = Path(tempfile.mkdtemp(prefix="d2r_keep_"))
NOW = time.time()

# 1. 보통: 30일 지난 것 중 드문 비싼 낙찰만 남는다
db1, out1 = box / "a.sqlite", box / "a.json"
make_db(db1, NOW)
run(["--db", str(db1), "--out", str(out1)])
left = ids(db1)
check("최근 글은 그대로 (최근 낙찰·흔한 것의 최근 글)", {5} | set(range(100, 110)) <= left)
check("드문 조합의 비싼 옛 낙찰은 남긴다 (목걸이 2만, 쌍흡 링 1.2만)", {1, 140} <= left)
check("싼 것·안 팔린 것·180일 넘은 것은 지운다", not ({2, 3, 4} & left), sorted({2, 3, 4} & left))
check("흔한 것의 옛 낙찰·구매 글·무엇인지 모르는 글은 지운다", not ({120, 130, 150} & left), sorted({120, 130, 150} & left))
hist = json.loads(out1.read_text(encoding="utf-8"))
neck = hist["magic"]["목걸이"]["2소서 10패캐 10올레"]
check("거래 자료에 '예전 낙찰'로 붙는다", [r[1] for r in neck.get("old", [])] == [20000], neck.get("old"))
check("분류·최근 낙찰은 최근 30일만으로 (옛 낙찰은 섞지 않는다)", [r[1] for r in neck["rows"]] == [25000])
ring = hist["magic"]["반지"]["듀얼링"]
check("최근 글이 없는 드문 것도 칸이 생긴다 ('거래 기록 없음' + 예전 낙찰)",
      ring["cat"] == "none" and [r[1] for r in ring["old"]] == [12000], ring)
check("보관 규칙을 거래 자료에 적어 둔다", hist.get("keep", {}).get("days") == 30)

# 2. 두 번 돌려도 같다 (남긴 것을 다음 번에 지우지 않는다)
run(["--db", str(db1), "--out", str(out1)])
check("다시 돌려도 남긴 것은 그대로", ids(db1) == left)

# 3. --no-prune 이면 아무것도 지우지 않는다
db2 = box / "b.sqlite"
make_db(db2, NOW)
before = ids(db2)
run(["--db", str(db2), "--out", str(box / "b.json"), "--no-prune"])
check("--no-prune 은 지우지 않는다", ids(db2) == before)

# 4. PC 시계가 1년 앞서 있어도 받은 자료의 마지막 시각에서 센다 → 최근 자료를 몽땅 지우지 않는다
db3 = box / "c.sqlite"
make_db(db3, NOW)
real_time = time.time
try:
    time.time = lambda: NOW + 365 * 86400
    run(["--db", str(db3), "--out", str(box / "c.json")])
finally:
    time.time = real_time
check("PC 시계가 틀려도 자료 기준 30일 안의 글은 남는다", {5} | set(range(100, 110)) <= ids(db3), sorted(ids(db3)))

# 5. 팝업·판매글 참고 칸에 보이는가
import match  # noqa: E402
import sell  # noqa: E402

m = match.Matcher.__new__(match.Matcher)
m.hist = hist
lines = m.old_block(neck)
check("팝업: '예전 낙찰' 줄에 날짜(연도까지)·값·제목", len(lines) == 2 and "예전 낙찰" in lines[0]
      and lines[1].strip().startswith(stamp(40, NOW)[:10]) and "2만" in lines[1] and "목걸이" in lines[1], lines)
check("팝업: 예전 낙찰이 없으면 아무 줄도 안 넣는다", m.old_block({"rows": []}) == [] and m.old_block(None) == [])
it = sell.item_from({"kind": "매직", "ko": "목걸이", "cat": "none", "rows": [], "old": neck["old"], "words": "2소서 10패캐"},
                    {"texts": ["목걸이"], "alts": [[]], "extra": []})
ref = "\n".join(sell.reference([{"it": it, "n": 1}], hist))
check("판매글 참고 칸: 최근 기록이 없으면 예전 낙찰을 근거로 보여 준다", "최근 30일 낙찰 기록 없음" in ref and "예전 " + stamp(40, NOW)[:10] in ref, ref)

print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
