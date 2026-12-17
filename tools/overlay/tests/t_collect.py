"""수집기 테스트: 받다가 끊겨도(끄기·PC 종료·몫 소진) 빈 구간이 남지 않는가. 인터넷 없이, 가짜 목록 서버로.

사용:  python tools/overlay/tests/t_collect.py      (틀리면 종료 코드 1)
"""
import contextlib
import datetime
import os
import random
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import collect  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
KST = datetime.timezone(datetime.timedelta(hours=9))
ok = True


class Crash(Exception):
    """받는 도중 프로세스가 죽은 것을 흉내 낸다 (뒷정리 없이 끊긴다)."""


class Server:
    """최신 글이 맨 위인 목록. 글 번호는 새 글일수록 크다."""

    def __init__(self):
        self.rows, self.next_id, self.calls, self.crash_at = [], 1000, 0, None

    def add(self, n, age_days=0.0, live=0.0):
        """새 글 n개. age_days: 며칠 전 글인가. live: 그중 아직 진행 중(AUCTION)으로 올릴 비율."""
        for _ in range(n):
            self.next_id += random.choice((1, 1, 1, 2, 7))  # 번호는 듬성듬성하다
            t = datetime.datetime.now(KST) - datetime.timedelta(days=age_days)
            going = random.random() < live
            end = t + datetime.timedelta(minutes=15 if going else -1)
            self.rows.insert(0, {"id": self.next_id, "title": f"글 {self.next_id}", "auctionForArticle": {
                "auctionForArticleType": "NORMAL_AUCTION", "auctionStatusType": "AUCTION" if going else "COMPLETED_AUCTION",
                "startPrice": 1, "nowPrice": 2, "instantBidPrice": 3, "totalBidsCount": 1,
                "startDate": t.isoformat(timespec="milliseconds"), "endDate": end.isoformat(timespec="milliseconds")}})

    def finish(self):
        for r in self.rows:
            r["auctionForArticle"]["auctionStatusType"] = "COMPLETED_AUCTION"

    def page(self, board, page, retries=3):
        self.calls += 1
        if self.crash_at is not None and self.calls > self.crash_at:
            raise Crash()
        return {"data": self.rows[page * collect.PAGE:(page + 1) * collect.PAGE], "totalCount": len(self.rows)}


def run(server, pages=100000, crash_after=None, extra=()):
    """수집기를 한 번 돌린다. crash_after: 요청을 이만큼 보낸 뒤 죽는다. → 보낸 요청 수"""
    before = server.calls
    server.crash_at = None if crash_after is None else before + crash_after
    sys.argv = ["collect", "--pages", str(pages), "--delay", "0", *extra]
    with open(os.devnull, "w", encoding="utf-8") as null, contextlib.redirect_stdout(null):
        try:
            collect.main()
        except Crash:
            pass
    server.crash_at = None
    return server.calls - before


def state():
    db = sqlite3.connect(collect.DB_PATH)
    have = dict(db.execute("SELECT id, status FROM auction"))
    gaps = db.execute("SELECT low_id, run FROM gap ORDER BY low_id DESC").fetchall()
    db.close()
    return have, gaps


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what)


TEMP = []  # 테스트이 만든 임시 폴더 (끝나면 지운다)


def fresh():
    d = Path(tempfile.mkdtemp(prefix="d2r_collect_"))
    TEMP.append(d)
    collect.DB_PATH = d / "chaoscube.sqlite"
    s = Server()
    collect.fetch_page = s.page
    return s


random.seed(7)

# 1. 처음부터 끝까지
s = fresh()
s.add(1000)
run(s)
have, gaps = state()
check("빈 DB에서 전부 받는다", set(have) == {r["id"] for r in s.rows} and not gaps)

# 2. 몫이 모자라 여러 번에 나눠 받기: 받다 만 자리에서 이어 받는다
s.add(900)
used, rounds = run(s, pages=25), 1
have, gaps = state()
check(f"몫(25쪽)을 다 쓰면 못 받은 자리를 표식으로 남긴다 {gaps}", len(have) < 1900 and len(gaps) == 1)
while state()[1] and rounds < 20:
    used += run(s, pages=25)
    rounds += 1
have, gaps = state()
check(f"이어 받아 전부 채운다 ({rounds}번에 나눠, 요청 {used}번 / 새 글 30쪽)",
      set(have) == {r["id"] for r in s.rows} and not gaps and used < 30 + rounds * 12)
again = run(s)
check(f"다 받은 뒤 다시 돌리면 금방 멈춘다 (요청 {again}번)", again <= 4)

# 3. 죽었다 살아나기를 두 번: 빈 구간이 두 곳이어도 다 메운다
s.add(600)
run(s, crash_after=5)
have, gaps = state()
check(f"죽으면 받던 자리가 남는다 {gaps}", len(gaps) == 1 and gaps[0][1] is not None)
s.add(600)
run(s, crash_after=4)
have, gaps = state()
check(f"또 죽으면 빈 구간이 두 곳 {gaps}", len(gaps) == 2)
used = run(s)
have, gaps = state()
check(f"다음 실행이 두 곳을 다 메운다 (요청 {used}번 / 못 받은 글 약 31쪽)",
      set(have) == {r["id"] for r in s.rows} and not gaps and used < 31 + 30)

# 4. 너무 오래된 글 아래로는 메우지 않는다
s = fresh()
s.add(300, age_days=20)
s.add(300, age_days=3)
run(s, pages=5)          # 최신 5쪽만 받고 끊김
used = run(s)
have, gaps = state()
old = {r["id"] for r in s.rows[300:]}
check(f"8일보다 오래된 구간은 건너뛴다 (옛 글 300개 중 {len(old & set(have))}개만 받음, 요청 {used}번)",
      {r["id"] for r in s.rows[:300]} <= set(have) and len(old & set(have)) <= collect.PAGE and not gaps)

# 5. 진행 중이던 경매는 끝난 뒤 상태를 다시 받는다
s = fresh()
s.add(200)
s.add(100, live=0.5)
run(s)
s.finish()
s.add(40)
run(s)
have, gaps = state()
check("진행 중이던 글의 최종 상태를 받는다", all(v == "COMPLETED_AUCTION" for v in have.values()) and len(have) == 340)

# 6. 마구 섞기: 새 글이 계속 올라오는 중에 아무 데서나 끊긴다
s = fresh()
s.add(500)
run(s)
t0 = time.time()
worst = behind = 0
for i in range(300):
    s.add(random.randint(0, 600), live=0.2)
    if random.random() < 0.5:
        run(s, pages=random.randint(1, 40))
    else:
        run(s, crash_after=random.randint(0, 25))
    if random.random() < 0.3:
        s.finish()
    have, gaps = state()
    worst, behind = max(worst, len(gaps)), max(behind, len(s.rows) - len(have))
s.finish()
used = run(s)
used += run(s)
have, gaps = state()
missing = {r["id"] for r in s.rows} - set(have)
check(f"300번 끊긴 뒤에도 전부 채운다 (글 {len(s.rows)}개, 빠진 글 {len(missing)}개 · 도중에 빈 구간 최대 {worst}곳, "
      f"밀린 글 최대 {behind}개 · 마무리 요청 {used}번, {time.time() - t0:.0f}초)", not missing and not gaps and worst >= 2)
# (진행 중이던 경매의 최종 상태는 2시간 안에 다시 받을 때만 잡힌다 — 그 사이 꺼져 있었으면 놓친다. 글이 빠지지는 않는다)

# 7. 예전 DB(표식 표가 없음)에 그대로 이어 쓴다
s = fresh()
s.add(120)
db = sqlite3.connect(collect.DB_PATH)
db.executescript(collect.SCHEMA.split("CREATE TABLE IF NOT EXISTS gap")[0])
for r in s.rows:
    au = r["auctionForArticle"]
    db.execute("INSERT INTO auction VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (r["id"], "b", r["title"], "NORMAL_AUCTION", au["auctionStatusType"], 1, 2, 3, 1, au["startDate"],
                au["endDate"], "x"))
db.commit()
db.close()
check("표식 표가 없는 DB에서 밀린 구간 = 없음", collect.backlog() == ())
s.add(45)
used = run(s)
have, gaps = state()
check(f"예전 DB에 새 글만 받는다 (요청 {used}번)", len(have) == 165 and not gaps and used <= 6)

# 8. 응답 모양이 바뀌면 멈춘다 · 이미 받은 값을 빈 값으로 덮지 않는다
def db_rows():
    db = sqlite3.connect(collect.DB_PATH)
    got = {r[0]: r[1:] for r in db.execute("SELECT id, status, now_price, end_date, title FROM auction")}
    db.close()
    return got


def run_exit(server, extra=()):
    """run() 인데 받기 중단(SystemExit)을 잡아 그 메시지를 돌려준다."""
    try:
        run(server, extra=extra)
    except SystemExit as ex:
        return str(ex)
    return None


s = fresh()
s.add(120, live=0.5)
run(s)
before = db_rows()
saved = [dict(r["auctionForArticle"]) for r in s.rows]
for r in s.rows[:60]:   # 서버가 모양을 바꿨다: 경매 정보가 통째로 사라짐
    r["auctionForArticle"] = None
msg = run_exit(s, ("--full",))
check(f"모양이 바뀌면 받기를 멈추고 이유를 알린다 ({(msg or '')[:30]}…)", msg and "모양" in msg)
check("멈춰도 이미 받은 값은 그대로다", db_rows() == before)

for r, au in zip(s.rows, saved):
    r["auctionForArticle"] = au
for r in s.rows:        # 값이 빈 채로 온다 (상태·낙찰가·끝난 때가 null)
    au = r["auctionForArticle"]
    if au["auctionStatusType"] == "AUCTION":
        au["nowPrice"] = au["endDate"] = None
msg = run_exit(s, ("--full",))
after = db_rows()
check("빈 값으로 와도 있던 낙찰가·끝난 때를 지우지 않는다",
      msg is None and all(after[i][1] == before[i][1] and after[i][2] == before[i][2] for i in before))

s.rows[0]["auctionForArticle"]["auctionStatusType"] = None   # 글 한 개만 이상: 그 글만 건너뛴다
check("한두 개만 이상하면 그 글만 건너뛰고 계속한다", run_exit(s, ("--full",)) is None and
      db_rows()[s.rows[0]["id"]][0] == before[s.rows[0]["id"]][0])

import shutil  # noqa: E402

for d in TEMP:
    shutil.rmtree(d, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
