"""카오스큐브 경매 게시판 목록을 받아 SQLite에 쌓는다.

사용:  python tools/collect.py --pages 400
- 로그인 불필요한 공개 목록 API만 사용한다.
- 작성자·입찰자 닉네임 등 개인 정보는 저장하지 않는다.
- 서버 부담을 줄이려고 요청 사이에 --delay 초를 쉰다.

도중에 끊겨도 된다 (프로그램 끄기, PC 끄기, --pages 몫을 다 씀)
- 목록은 최신 글부터 아래(오래된 쪽)로 내려가며 받고, 이미 받은 구간을 만나면 멈춘다.
- 내려가다 끊기면 '여기 아래는 아직 못 받았다'는 표식(gap 표)이 남는다. 한 쪽을 받을 때마다 글과 표식을 같이 저장하므로
  어디서 끊겨도 표식이 맞다. 다음 실행은 최신 글을 먼저 받고, 남은 표식 자리로 바로 가서(쪽 번호를 이분 탐색) 이어 받는다.
- 예전에는 표식이 없어서, 받다가 끊기면 다음 실행이 '방금 받다 만 구간'을 이미 다 받은 것으로 알고 멈춰 그 아래가 영영 비었다.
"""
import argparse
import datetime
import http.client
import json
import os
import random
import sqlite3
import sys
import time
import urllib.error
import urllib.request

import apppaths

API = "https://api.chaoscube.co.kr"
BOARD = "d2-rsrct-laddTrd-SCaucTrd-16"  # 레저렉션 DLC 래더 소프트코어 경매/역경매
DB_PATH = apppaths.DATA / "chaoscube.sqlite"
HEADERS = {
    # 브라우저 흉내 대신 이 프로그램이라고 밝힌다 (T22·I6 — 2026-12-18 이 이름표로 목록 받기 200 확인)
    "User-Agent": f"D2RPriceHelper/{apppaths.VERSION} (+https://github.com/carydev/d2r-price-helper)",
    "Accept": "application/json",
    "Referer": "https://www.chaoscube.co.kr/",
}
FINAL = ("COMPLETED_AUCTION", "OUT_BID", "CANCELLATION_AUCTION", "ADMIN_FORCED_CANCEL")  # 더 바뀌지 않는 상태
SETTLE_HOURS = 2  # 경매는 보통 15분, 길어야 1시간. 끝난 지 이만큼 지났으면 상태와 상관없이 더 안 바뀐다고 본다
PAGE = 30
GOOD_SHARE = 0.8  # 한 쪽의 글 중 필수 값이 다 있는 것이 이만큼은 돼야 정상으로 본다 (아니면 응답 모양이 바뀐 것)

SCHEMA = """
CREATE TABLE IF NOT EXISTS auction (
    id INTEGER PRIMARY KEY,          -- 글 번호
    board TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT,                       -- NORMAL_AUCTION(판매) / REVERSE_AUCTION(구매)
    status TEXT,                     -- AUCTION / COMPLETED_AUCTION / OUT_BID
    start_price INTEGER,
    now_price INTEGER,               -- 낙찰 완료 시 낙찰가
    instant_price INTEGER,
    bids INTEGER,
    start_date TEXT,
    end_date TEXT,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auction_status ON auction(status);
CREATE TABLE IF NOT EXISTS gap (
    low_id INTEGER PRIMARY KEY,      -- 이 글 번호 바로 아래부터 (다음 받은 구간까지) 아직 못 받았다
    run TEXT                         -- 지금 내려가고 있는 실행의 이름. 끝났거나 끊긴 실행이 남긴 것은 NULL
);
"""


class MalformedPage(RuntimeError):
    """카오스큐브 응답의 모양이 예상과 달라 받기를 멈춘다 (이상한 값으로 이미 받은 거래를 덮어쓰지 않으려고)."""


def good_row(a):
    """저장해도 되는 글인가: 번호·제목, 그리고 경매 정보(종류·상태)가 있다. 낙찰 완료면 낙찰가도 있어야 한다."""
    if not isinstance(a, dict) or not isinstance(a.get("id"), int) or isinstance(a.get("id"), bool):
        return False
    au = a.get("auctionForArticle")
    if not isinstance(a.get("title"), str) or not isinstance(au, dict):
        return False
    if not au.get("auctionForArticleType") or not au.get("auctionStatusType"):
        return False
    return not (au["auctionStatusType"] == "COMPLETED_AUCTION" and au.get("nowPrice") is None)


def check_page(rows, page):
    """한 쪽을 검사한다. 정상인 글만 돌려주고, 정상 비율이 낮으면 MalformedPage 를 낸다."""
    good = [a for a in rows if good_row(a)]
    if rows and len(good) < len(rows) * GOOD_SHARE:
        raise MalformedPage(f"{page}쪽의 글 {len(rows)}개 중 {len(good)}개만 필수 값(번호·제목·종류·상태)이 있습니다")
    return good


def fetch_page(board, page, retries=3):
    url = f"{API}/board/{board}/article?page={page}&size={PAGE}&column=create_date&direction=desc"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as res:
                return json.loads(res.read().decode("utf-8"))["rval"]
        # 3.9 에서는 응답을 읽다 난 시간 초과(socket.timeout)가 TimeoutError 가 아니다 → OSError 로 넓게 잡는다
        # (URLError·연결 끊김도 OSError, JSON·글자 깨짐은 ValueError)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 429):
                raise  # 막혔으면 재시도하지 않고 멈춘다
            if attempt == retries - 1:
                raise
            time.sleep(5 * (attempt + 1))


def when(text):
    """'2026-11-29T21:48:08.000+09:00' → 유닉스 시각(초). 못 읽으면 None. (PC 시간대가 한국이 아니어도 맞게 비교하려고)"""
    try:
        return datetime.datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


def backlog(path=None):
    """아직 못 받은 구간 표식들 (글 번호 묶음). 없으면 빈 묶음.
    지금 다른 실행이 내려가며 받고 있는 자리(run 이 있는 것)는 세지 않는다 — 그건 밀린 게 아니라 받는 중이다."""
    path = path or DB_PATH
    if not path.exists():
        return ()
    db = sqlite3.connect(apppaths.ro_uri(path), uri=True, timeout=10)
    try:
        return tuple(r[0] for r in db.execute("SELECT low_id FROM gap WHERE run IS NULL ORDER BY low_id DESC"))
    except sqlite3.Error:  # gap 표가 아직 없는 예전 DB
        return ()
    finally:
        db.close()


FAST_PAGES, SLOW_FACTOR = 40, 3


class Collector:
    def __init__(self, db, args):
        self.db, self.args = db, args
        self.me = f"{os.getpid()}-{time.time():.0f}"
        self.left = args.pages  # 이번 실행에서 더 보낼 수 있는 요청 수
        self.new = self.updated = 0
        self.pages_total = 0    # 서버 목록의 전체 쪽 수 (마지막으로 들은 값)
        self.asked = 0

    def fetch(self, page):
        if self.asked:
            # 평소 30분 몫(20쪽 남짓)은 --delay 간격, 그보다 밀린 구간(설치 직후·오래 꺼 둔 뒤)은 천천히 받는다
            # — 사용자가 많아져도 카오스큐브에 몰리지 않게. 조금씩 흩어 여러 PC 가 같은 박자로 두드리지 않게 한다
            slow = SLOW_FACTOR if self.asked >= FAST_PAGES else 1
            time.sleep(self.args.delay * slow + (random.uniform(0, 0.3) if self.args.delay else 0))
        self.asked += 1
        self.left -= 1
        rval = fetch_page(self.args.board, page)
        if not isinstance(rval, dict) or not isinstance(rval.get("data") or [], list):
            raise MalformedPage(f"{page}쪽의 응답 모양이 다릅니다")
        if rval.get("totalCount"):
            self.pages_total = -(-int(rval["totalCount"]) // PAGE)
        return check_page(rval.get("data") or [], page)

    def descend(self, page, top=None):
        """page 쪽부터 아래(오래된 쪽)로 내려가며 받는다. top: 이 내려가기가 시작된 글 번호(없으면 첫 쪽에서 정한다).
        → 'joined' 이미 받은 구간에 닿음 · 'end' 목록 끝 · 'old' 시세에 안 쓰는 옛 글까지 옴 · 'budget' 이번 몫을 다 씀"""
        streak = 0
        while self.left > 0:
            rows = self.fetch(page)
            if not rows:  # 목록 끝: 이 아래로는 받을 글이 없다
                if top is not None:
                    self.db.execute("DELETE FROM gap WHERE low_id <= ?", (top,))
                    self.db.commit()
                return "end"
            ids = [a["id"] for a in rows]
            low, top = min(ids), max(top or 0, max(ids))
            now = time.time()
            stamp = apppaths.kst_stamp(now)  # 글 시각과 같은 한국 시간 (1차 T1)
            all_known, low_known, newest = True, True, 0
            for a in rows:
                au = a.get("auctionForArticle") or {}
                prev = self.db.execute("SELECT status, end_date FROM auction WHERE id=?", (a["id"],)).fetchone()
                if prev is None:
                    self.new += 1
                    all_known = False
                    if a["id"] == low:
                        low_known = False
                elif prev[0] not in FINAL:
                    self.updated += 1
                    ended = when(prev[1])
                    if ended is None or ended > now - SETTLE_HOURS * 3600:
                        all_known = False  # 아직 진행 중일 수 있는 경매가 있는 쪽
                # 이미 받은 글을 다시 받을 때, 값이 비어 온 칸으로 있던 값을 지우지 않는다 (낙찰가·상태·끝난 때)
                self.db.execute(
                    "INSERT INTO auction (id, board, title, kind, status, start_price, now_price, instant_price,"
                    " bids, start_date, end_date, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(id) DO UPDATE SET board=excluded.board,"
                    " title=CASE WHEN excluded.title = '' THEN title ELSE excluded.title END,"
                    " kind=COALESCE(NULLIF(excluded.kind, ''), kind),"
                    " status=COALESCE(NULLIF(excluded.status, ''), status),"
                    " start_price=COALESCE(excluded.start_price, start_price),"
                    " now_price=COALESCE(excluded.now_price, now_price),"
                    " instant_price=COALESCE(excluded.instant_price, instant_price),"
                    " bids=COALESCE(excluded.bids, bids),"
                    " start_date=COALESCE(excluded.start_date, start_date),"
                    " end_date=COALESCE(NULLIF(excluded.end_date, ''), end_date),"
                    " fetched_at=excluded.fetched_at",
                    (
                        a["id"], self.args.board, (a.get("title") or "").strip(),
                        au.get("auctionForArticleType"), au.get("auctionStatusType"),
                        au.get("startPrice"), au.get("nowPrice"), au.get("instantBidPrice"),
                        au.get("totalBidsCount"), au.get("startDate"), au.get("endDate"), stamp,
                    ),
                )
                newest = max(newest, when(au.get("startDate")) or 0)
            too_old = bool(newest) and newest < now - self.args.max_age_days * 86400 and not self.args.full
            # 빈 구간 표식을 글과 같은 저장 단위로 고친다: 이번 내려가기가 지나온 범위의 옛 표식은 지우고,
            # 이 쪽의 맨 아래 글이 처음 받은 글이면 '이 아래는 아직 모른다'를 남긴다 (이미 있던 글이면 받은 구간에 닿은 것)
            self.db.execute("DELETE FROM gap WHERE low_id > ? AND low_id <= ? AND (run IS NULL OR run = ?)",
                            (low, top, self.me))
            if too_old:
                self.db.execute("DELETE FROM gap WHERE low_id <= ?", (top,))  # 옛 구간은 메우지 않는다
            elif not low_known:
                self.db.execute("INSERT OR REPLACE INTO gap VALUES (?, ?)", (low, self.me))
            self.db.commit()
            if self.asked % 20 == 0:
                print(f"page {page}: 신규 {self.new} / 갱신 {self.updated}", flush=True)
            if too_old:
                print(f"page {page}: {self.args.max_age_days:g}일보다 오래된 글이라 중단", flush=True)
                return "old"
            streak = streak + 1 if all_known else 0
            if streak >= 3 and not self.args.full:
                print(f"page {page}: 이미 받은 구간이라 중단", flush=True)
                return "joined"
            page += 1
        return "budget"

    def find_page(self, below):
        """글 번호가 below 보다 작은 글이 처음 나오는 쪽 번호. 읽기만 한다(여기서 저장하면 '받은 구간'으로 오해한다).
        → 쪽 번호 · 그런 글이 없으면 None · 몫을 다 써서 못 찾았으면 -1"""
        lo, hi = 0, self.pages_total
        while lo < hi:
            if self.left <= 0:
                return -1
            mid = (lo + hi) // 2
            rows = self.fetch(mid)
            if rows and min(a["id"] for a in rows) >= below:
                lo = mid + 1
            else:
                hi = mid
        return lo if lo < self.pages_total else None

    def run(self):
        db = self.db
        db.execute("UPDATE gap SET run = NULL WHERE run IS NOT NULL")  # 끊긴 실행이 남긴 자리를 빈 구간으로 넘겨받는다
        db.commit()
        why = self.descend(self.args.start)
        tried = set()
        while why == "joined" and self.left > 0 and not self.args.full:  # 최신 쪽이 이어졌으면 남은 빈 구간을 메운다
            hole = next((r[0] for r in db.execute("SELECT low_id FROM gap WHERE run IS NULL ORDER BY low_id DESC")
                         if r[0] not in tried), None)
            if hole is None:
                break
            tried.add(hole)
            page = self.find_page(hole)
            if page == -1:
                break
            if page is None:
                db.execute("DELETE FROM gap WHERE low_id = ?", (hole,))
                db.commit()
                continue
            print(f"빈 구간(글 번호 {hole} 아래)을 이어 받음: {page}쪽부터", flush=True)
            why = self.descend(max(page - 1, 0), top=hole)  # 탐색하는 사이 목록이 밀렸을 수 있어 한 쪽 위에서 시작
            if why != "budget":
                why = "joined"
        db.execute("UPDATE gap SET run = NULL WHERE run = ?", (self.me,))
        db.commit()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=100, help="이번 실행에서 최대 몇 쪽까지 받을지 (1쪽=30건). 남으면 다음 실행이 이어 받는다")
    ap.add_argument("--start", type=int, default=0, help="시작 페이지")
    ap.add_argument("--delay", type=float, default=1.0, help="요청 간격(초)")
    ap.add_argument("--board", default=apppaths.board_override() or BOARD)  # update.json 의 "board" 가 있으면 그것
    ap.add_argument("--full", action="store_true", help="이미 받은 구간을 만나도 멈추지 않는다")
    ap.add_argument("--max-age-days", type=float, default=8, help="이보다 오래된 글이 나오면 그 아래 빈 구간은 메우지 않는다")
    args = ap.parse_args()

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=60)  # 시세 계산이 동시에 읽어도 기다렸다 쓴다
    db.executescript(SCHEMA)
    c = Collector(db, args)
    try:
        c.run()
    except MalformedPage as ex:
        db.commit()  # 멈추기 전에 받은 정상 쪽은 이미 저장돼 있다
        sys.exit(f"받기를 멈췄습니다: 카오스큐브 응답의 모양이 달라졌습니다 ({ex}). 이 버전 프로그램이 못 읽는 모양일 수 있어 새 버전이 필요합니다.")

    total = db.execute("SELECT COUNT(*) FROM auction").fetchone()[0]
    done = db.execute("SELECT COUNT(*) FROM auction WHERE status='COMPLETED_AUCTION'").fetchone()[0]
    holes = db.execute("SELECT COUNT(*) FROM gap").fetchone()[0]
    print(f"완료: 신규 {c.new}, 갱신 {c.updated}, DB 총 {total}건 (낙찰 완료 {done}건)"
          + (f" · 아직 못 받은 구간 {holes}곳 (다음에 이어 받음)" if holes else ""))


if __name__ == "__main__":
    main()
