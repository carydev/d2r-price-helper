"""설정 검사·처음 자료 풀기·새 버전 확인·재시도 간격·팝업 자리·이벤트 루프 보호 테스트 (게임·인터넷 없이, 임시 폴더에서).

- 설정: 항목마다 형식을 검사해 틀리면 그 항목만 기본값 + 알림, 단축키 모양이 틀려도 죽지 않는다
- 처음 자료: 잘리거나 깨진 것은 다시 풀고, 멀쩡한 것은 그대로 둔다
- 새 버전 확인: 주소가 비면 접속 없음, 하루 한 번, 한 번만 알림, 최소 지원 버전 표시
- 시세 받기 실패: 10 → 20 → 40 … 최대 180분
- 팝업 자리: 작업 영역 안으로
- 이벤트 처리 중 오류가 나도 다음 이벤트를 계속 처리한다

사용:  python tools/overlay/tests/t_settings.py      (틀리면 종료 코드 1)
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="d2r_settings_"))
os.environ["D2R_PRICE_SANDBOX"] = str(TMP / "sandbox")
os.environ["D2R_PRICE_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apppaths  # noqa: E402
import app  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
ok = True
apppaths.SETTINGS = TMP / "settings.json"
apppaths.DATA = TMP / "data"
apppaths.LOGS = TMP / "logs"


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what)


def load(text):
    """settings.json 에 text 를 쓰고 새로 읽는다. → (설정, 알림 개수)"""
    apppaths.SETTINGS.write_text(text, encoding="utf-8")
    apppaths._settings, apppaths._broken = None, False
    apppaths.warnings.clear()
    return apppaths.settings(), len(apppaths.warnings)


try:
    D = apppaths.DEFAULTS
    # 1. 설정 검사
    cfg, n = load('{"hotkeys": "Alt+Q"}')
    keys = apppaths.hotkeys()
    check(f"hotkeys 가 글자 하나여도 안 죽고 기본 단축키 (알림 {n}개)",
          n == 1 and cfg["hotkeys"] == D["hotkeys"] and keys["price"][2] == "Alt+Q" and keys["sell_write"][2] == "Alt+D")
    cfg, n = load('{"hotkeys": {"price": 5, "sell_add": "Ctrl+F2", "sell_undo": ["x"], "sell_write": "Alt+Zzz"}}')
    keys = apppaths.hotkeys()
    check("단축키 값이 숫자·목록·모르는 글쇠여도 그 항목만 기본값, 맞는 것은 그대로",
          keys["price"][2] == "Alt+Q" and keys["sell_add"][2] == "Ctrl+F2" and keys["sell_undo"][2] == "Alt+S"
          and keys["sell_write"][2] == "Alt+D")
    cfg, n = load('{"hotkeys": {"price": "Alt+Zzz", "sell_add": "Alt+Q", "sell_undo": "Alt+A"}}')
    keys = apppaths.hotkeys()
    combos = [v[:2] for v in keys.values()]
    check(f"대신 쓰는 기본값이 이미 쓰인 조합이면 남는 조합으로 (서로 겹치지 않음, H-25): "
          f"{[v[2] for v in keys.values()]}",
          keys["sell_add"][2] == "Alt+Q" and keys["sell_undo"][2] == "Alt+A" and keys["sell_write"][2] == "Alt+D"
          and keys["price"][2] not in ("Alt+Q", "Alt+A", "Alt+D") and len(set(combos)) == 4)
    cfg, n = load(json.dumps({"captures": "bogus", "keep_captures": "abc", "keep_failed_screens": True,
                              "auto_update": "yes", "auto_update_minutes": "x", "hotkeys_only_in_game": 1}))
    check(f"형식이 틀린 항목은 모두 기본값 + 항목마다 알림 ({n}개)",
          n == 6 and all(cfg[k] == D[k] for k in ("captures", "keep_captures", "keep_failed_screens", "auto_update",
                                                  "auto_update_minutes", "hotkeys_only_in_game")))
    cfg, n = load(json.dumps({"keep_captures": 0, "keep_failed_screens": -3, "auto_update_minutes": -5}))
    check("범위를 벗어난 숫자도 기본값", n == 3 and cfg["keep_captures"] == 30 and cfg["auto_update_minutes"] == 30)
    cfg, n = load(json.dumps({"captures": "full", "keep_captures": 5, "keep_failed_screens": 2, "auto_update": False,
                              "auto_update_minutes": 45.5, "hotkeys": {"price": "F9"}, "_도움말": ["x"], "새항목": 1}))
    check("맞는 값은 그대로 쓴다 (모르는 항목도 지우지 않는다)",
          n == 0 and cfg["captures"] == "full" and cfg["keep_captures"] == 5 and cfg["auto_update"] is False
          and cfg["auto_update_minutes"] == 45.5 and apppaths.hotkeys()["price"][2] == "F9" and cfg["새항목"] == 1)
    cfg, n = load("[1, 2")
    check("깨진 JSON: 기본값 + 알림, 앱이 쓰는 값은 모두 있다", n == 1 and cfg["captures"] == "tooltip")
    apppaths.save_setting("auto_update", False)
    check("깨진 설정 파일은 덮어쓰기 전에 사본(.bad)을 남긴다",
          (TMP / "settings.json.bad").read_text(encoding="utf-8") == "[1, 2")
    cfg, n = load("[1, 2]")
    check("맨 바깥이 목록이어도 기본값 + 알림", n == 1 and cfg["keep_captures"] == 30)
    (TMP / "settings.json.bad").unlink()

    # 2. 처음 자료 풀기
    src, dst = TMP / "res" / "data", TMP / "data"
    src.mkdir(parents=True)
    db = sqlite3.connect(src / "chaoscube.sqlite")
    db.execute("CREATE TABLE auction (id INTEGER PRIMARY KEY, title TEXT)")
    db.executemany("INSERT INTO auction VALUES (?, ?)", [(i, "x" * 200) for i in range(3000)])
    db.commit()
    db.close()
    (src / "history.json").write_text(json.dumps({"generated": "2026-11-29 01:03", "rows": [1, 2, 3]}), encoding="utf-8")
    apppaths.FROZEN, apppaths.DICT, apppaths.HOME = True, src, TMP / "home"
    apppaths.HOME.mkdir()
    apppaths.seed()
    check("없으면 푼다 (history.json 시각은 만든 때로)",
          (dst / "history.json").exists() and sqlite3.connect(dst / "chaoscube.sqlite").execute(
              "SELECT count(*) FROM auction").fetchone()[0] == 3000
          and time.strftime("%Y-%m-%d", time.localtime((dst / "history.json").stat().st_mtime)) == "2026-11-29")
    check("풀다 남은 임시 파일이 없다", not list(dst.glob("*.seeding")))
    whole = (dst / "chaoscube.sqlite").read_bytes()
    (dst / "chaoscube.sqlite").write_bytes(whole[:len(whole) // 3])  # 풀다 끊긴 것
    (dst / "history.json").write_text('{"generated": "2026-11', encoding="utf-8")
    apppaths.seed()
    check("잘린 sqlite·깨진 json 은 다시 푼다",
          (dst / "chaoscube.sqlite").read_bytes() == whole and json.loads((dst / "history.json").read_text(encoding="utf-8")))
    mine = json.dumps({"generated": "2026-12-01 00:00", "mine": True})
    (dst / "history.json").write_text(mine, encoding="utf-8")
    db = sqlite3.connect(dst / "chaoscube.sqlite")
    db.execute("INSERT INTO auction VALUES (99999, 'mine')")
    db.commit()
    locked = sqlite3.connect(dst / "chaoscube.sqlite", timeout=0.1)
    locked.execute("BEGIN EXCLUSIVE")  # 수집기가 쓰는 중이라 잠긴 상태
    apppaths.seed()
    locked.rollback()
    locked.close()
    db.close()
    check("멀쩡한 것은 그대로 둔다 (잠겨 있어도 깨진 것으로 보지 않는다)",
          (dst / "history.json").read_text(encoding="utf-8") == mine
          and sqlite3.connect(dst / "chaoscube.sqlite").execute("SELECT count(*) FROM auction").fetchone()[0] == 3001)
    (dst / "chaoscube.sqlite").write_bytes(whole[:len(whole) // 3])  # 잘린 파일 + 쓰다 끊긴 저널 = 되돌릴 수 있는 상태
    (dst / "chaoscube.sqlite.bad").unlink()
    journal = dst / "chaoscube.sqlite-journal"
    journal.write_bytes(b"x")
    apppaths.seed()
    check("저널이 옆에 있으면 깨진 것으로 보지 않고 그대로 둔다 (sqlite 가 스스로 되돌린다)",
          (dst / "chaoscube.sqlite").stat().st_size == len(whole) // 3 and not (dst / "chaoscube.sqlite.bad").exists())
    journal.unlink()
    apppaths.seed()
    check("저널이 없는 잘린 파일은 다시 풀고, 깨진 것은 .bad 로 옆에 남긴다",
          (dst / "chaoscube.sqlite").read_bytes() == whole and (dst / "chaoscube.sqlite.bad").exists())

    def denied(*a, **k):
        raise PermissionError(13, "백신이 잠깐 쥐고 있음")

    apppaths.open = denied  # 모듈 안의 open 만 바꾼다
    try:
        kept = apppaths._sqlite_ok(dst / "chaoscube.sqlite")
    finally:
        del apppaths.open
    check("읽지 못한 것(백신이 쥠·디스크 일시 오류)은 깨진 것으로 보지 않는다 (2차 리뷰 설치 #14)", kept)
    (dst / "chaoscube.sqlite").write_bytes(whole[:len(whole) // 3])
    apppaths.seed(repair=False)
    check("30분마다 도는 도구 실행은 깨진 DB도 바꾸지 않는다 (바꾸기는 프로그램을 켤 때만)",
          (dst / "chaoscube.sqlite").stat().st_size == len(whole) // 3)
    apppaths.seed()
    (src / "history.json").write_text(json.dumps({"format": 2, "generated": "2026-11-29 01:03", "rows": [9]}),
                                      encoding="utf-8")
    old = json.dumps({"format": 1, "generated": "2026-12-01 00:00", "mine": True})
    (dst / "history.json").write_text(old, encoding="utf-8")
    for bad in dst.glob("history.json.bad"):
        bad.unlink()
    apppaths.seed(repair=False)
    check("도구 실행은 거래 자료 형식이 달라도 그대로 둔다", (dst / "history.json").read_text(encoding="utf-8") == old)
    apppaths.seed()
    got = json.loads((dst / "history.json").read_text(encoding="utf-8"))
    check("형식이 바뀐 거래 자료는 켤 때 설치 파일에 든 것으로 바꾼다 (2차 리뷰 I9)",
          got.get("rows") == [9] and not (dst / "history.json.bad").exists()
          and time.strftime("%Y-%m-%d", time.localtime((dst / "history.json").stat().st_mtime)) == "2026-11-29")
    same = json.dumps({"format": 2, "generated": "2026-12-02 00:00", "mine": True})
    (dst / "history.json").write_text(same, encoding="utf-8")
    apppaths.seed()
    check("형식이 같으면 그대로 둔다", (dst / "history.json").read_text(encoding="utf-8") == same)
    apppaths.FROZEN = False

    # 3. 새 버전 확인
    def boom(url):
        raise AssertionError("주소가 비었는데 접속하려 했다")

    apppaths.UPDATE_URL = ""
    check("주소가 비면 접속하지 않고 아무 일도 없다", apppaths.update_check(fetch=boom) is None and not apppaths.update_required)
    apppaths.UPDATE_URL = "https://example.invalid/latest.json"
    calls = []
    answer = {"latest": "0.9.5", "min_supported": "0.9.0", "message": "시세 해석을 고쳤습니다", "url": "https://example.invalid/d"}

    def fake(url):
        calls.append(url)
        if isinstance(answer, Exception):
            raise answer
        return dict(answer)

    t0 = 1_800_000_000
    msg = apppaths.update_check(fetch=fake, now=t0)
    check(f"새 버전이 있으면 알림 글을 준다: {msg}", msg and "0.9.5" in msg and "시세 해석" in msg and not apppaths.update_required)
    check("같은 새 버전은 다시 알리지 않는다 · 하루 안에는 다시 접속하지 않는다",
          apppaths.update_check(fetch=fake, now=t0 + 3600) is None and len(calls) == 1)
    answer = {"latest": "0.9.5", "min_supported": "0.9.3"}
    check("하루 뒤 다시 확인하고, 최소 지원 버전보다 낮으면 update_required",
          apppaths.update_check(fetch=fake, now=t0 + 90000) is None and len(calls) == 2 and apppaths.update_required is True)
    answer = OSError("인터넷 없음")
    check("접속에 실패해도 안 죽는다 (옛 안내를 유지, 그날은 다시 접속하지 않음)",
          apppaths.update_check(fetch=fake, now=t0 + 200000) is None and apppaths.update_required is True
          and apppaths.update_check(fetch=fake, now=t0 + 200100) is None and len(calls) == 3)
    answer = {"latest": "0.9.0", "min_supported": "0.8"}
    apppaths.update_check(fetch=fake, now=t0 + 400000)
    check("최신이 지금 판이면 알리지 않고, 요구도 풀린다", not apppaths.update_required and apppaths.update_latest == "0.9.0")
    check("버전 번호 비교", apppaths.version_tuple("v1.10.0") > apppaths.version_tuple("1.9.9")
          and apppaths.version_tuple("???") is None)
    check("안내에 게시판 이름이 없으면 기본 게시판", apppaths.board_override() is None)
    answer = {"latest": "0.9.0", "board": "d2-rsrct-laddTrd-SCaucTrd-17"}
    apppaths.update_check(fetch=fake, now=t0 + 600000)
    check("안내에 게시판 이름이 있으면 그것을 쓴다 (O-01)", apppaths.board_override() == "d2-rsrct-laddTrd-SCaucTrd-17")
    answer = {"latest": "0.9.0", "board": "../../evil?x=1"}
    apppaths.update_check(fetch=fake, now=t0 + 800000)
    check("모양이 이상한 게시판 이름은 쓰지 않는다", apppaths.board_override() is None)
    apppaths.UPDATE_URL = ""

    # 4. 시세 받기 실패 → 쉬는 간격
    waits = [app.refresh_result(False, "HTTP 429: 너무 많은 요청\n자세한 내용") for _ in range(7)]
    check(f"실패하면 10→20→40→80→160→180→180분 {[w // 60 for w in waits]}",
          [w // 60 for w in waits] == [10, 20, 40, 80, 160, 180, 180] and app.REFRESH["why"] == "HTTP 429: 너무 많은 요청")
    check("메뉴 첫 줄에 실패와 이유가 보인다", "실패" in app.tray_menu()[0][1] and "429" in app.tray_menu()[0][1])
    check("성공하면 처음으로 (60초 뒤 확인)", app.refresh_result(True) == 60 and app.REFRESH["fails"] == 0
          and app.refresh_result(False, "카오스큐브가 요청을 잠시 막음") == 600)
    app.refresh_result(True)
    waits = [app.refresh_result(False, "인터넷 연결 문제") for _ in range(4)]
    check(f"막힌 게 아닌 첫 실패는 2분 뒤 한 번 빨리, 그다음은 10→20→40분 {[w // 60 for w in waits]} (2차 리뷰 실행 #18)",
          [w // 60 for w in waits] == [2, 10, 20, 40])
    app.refresh_result(True)

    # 5. 팝업 자리
    area = (0, 0, 1920, 1040)
    check("작업 영역 안이면 그대로", app.clamp_to(20, 260, 500, 400, area) == (20, 260))
    check("아래로 넘치면 위로 올린다", app.clamp_to(20, 900, 500, 400, area) == (20, 640))
    check("오른쪽·왼쪽 끝도 맞춘다", app.clamp_to(1800, 10, 500, 100, area) == (1420, 10)
          and app.clamp_to(-300, 10, 500, 100, area) == (0, 10))
    check("창이 더 크면 왼쪽 위에 맞춘다", app.clamp_to(50, 50, 3000, 2000, area) == (0, 0))
    wa = app.work_area(100, 100)
    check(f"이 PC 의 작업 영역을 읽는다 {wa}", wa and wa[2] > wa[0] and wa[3] > wa[1])

    # 6. 이벤트 처리 중 오류가 나도 다음 이벤트를 계속 처리한다
    shown = []
    app.hotkey_thread = lambda: None
    app.matcher = lambda: None
    app.Popup.show = lambda self, text, color=None, sec=15: shown.append(text)

    def boom_guide(self, first=False):
        raise RuntimeError("안내 창 그리다 터짐")

    app.Guide.show = boom_guide
    apppaths.set_state("welcomed", "test")  # 처음 켠 것이 아니게 (안내 창 대신 일반 시작 알림)
    apppaths.UPDATE_URL = ""

    def drive():
        time.sleep(1.5)
        app.events.put(("guide", None))     # 여기서 예외
        time.sleep(0.6)
        app.events.put(("info", "다음 이벤트"))
        time.sleep(0.6)
        app.events.put(("update", "새 버전 알림"))  # 아이콘이 없으니 시세 창으로
        time.sleep(0.6)
        app.events.put(("quit", None))

    threading.Thread(target=drive, daemon=True).start()
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):  # 소스로 돌릴 때 로그는 화면(표준 출력)으로 간다
        app.main()
    log = out.getvalue()
    check("예외 뒤에도 다음 이벤트가 처리된다 (화면에는 짧은 한국어 안내만)",
          app.READ_FAIL in shown and "다음 이벤트" in shown and "새 버전 알림" in shown
          and not any("RuntimeError" in t or "Traceback" in t for t in shown))
    check("자세한 오류는 로그에 남는다", "안내 창 그리다 터짐" in log and "Traceback" in log)
    check("끄기 이벤트로는 정상 종료한다 (main 이 돌아왔다)", True)
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
