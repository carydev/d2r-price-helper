"""판독이 화면 처리와 따로 도는지 테스트 (게임·인터넷 없이, 임시 폴더에서).

배포 검토 2장 '판독이 화면 처리 스레드에서 돌아 2~3초 멈추고, 그동안 누른 단축키가 쌓인다'의 회귀 테스트.
- 판독(가짜로 1.5초 걸리게) 중에도 화면 쪽 일정(root.after)이 계속 돈다 = 창이 안 멈춘다
- 판독 중에 시세 확인을 여러 번 눌러도 판독은 한 번만 한다 (쌓였다가 나중에 다른 아이템을 읽지 않는다)
- 찍기 직전에 팝업을 숨기고, 찍은 뒤 '읽는 중' 안내, 끝나면 결과가 뜬다 (이 순서)
- 판독이 끝난 뒤 누르면 다시 읽는다

사용:  python tools/overlay/tests/t_scanthread.py      (틀리면 종료 코드 1)
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="d2r_scanthread_"))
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


try:
    order, scans, ticks = [], [], []
    app.hotkey_thread = lambda: None
    app.matcher = lambda: None
    app.Popup.show = lambda self, text, color=None, sec=15: order.append(("show", text.split("\n")[0]))
    app.Popup.hide = lambda self: order.append(("hide", ""))
    apppaths.set_state("welcomed", "test")
    apppaths.UPDATE_URL = ""

    def fake_scan(before=None, after=None):
        scans.append(threading.current_thread() is threading.main_thread())
        if before:
            before()
        order.append(("capture", ""))
        if after:
            after()
        time.sleep(1.5)  # 판독에 걸리는 시간
        return f"[유니크] 테스트 {len(scans)}", None

    app.scan = fake_scan
    real_main_after = None

    def drive():
        time.sleep(1.5)
        for _ in range(4):  # 판독 중에 네 번 연달아 누른다
            app.events.put(("hotkey", None))
            time.sleep(0.1)
        time.sleep(2.5)  # 첫 판독이 끝난 뒤
        app.events.put(("hotkey", None))
        time.sleep(2.2)
        app.events.put(("quit", None))

    threading.Thread(target=drive, daemon=True).start()

    # 화면 쪽이 멈추지 않는지: 0.1초마다 일정이 도는 시각을 남긴다
    import tkinter as tk
    real_tk = tk.Tk

    class TickTk(real_tk):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)

            def tick():
                ticks.append(time.time())
                try:
                    self.after(100, tick)
                except tk.TclError:
                    pass
            self.after(100, tick)

    tk.Tk = TickTk
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        app.main()
    tk.Tk = real_tk

    check(f"판독은 화면 처리와 다른 스레드에서 돈다 {scans}", scans and not any(scans))
    check(f"판독 중에 네 번 눌러도 한 번만 읽고, 끝난 뒤 누르면 다시 읽는다 (판독 {len(scans)}번)", len(scans) == 2)
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    check(f"판독 중에도 화면 일정이 멈추지 않는다 (가장 긴 틈 {max(gaps):.2f}초)", gaps and max(gaps) < 0.6)
    seq = [k for k, _ in order if k in ("hide", "capture", "show")]
    first = seq[seq.index("hide"):][:4] if "hide" in seq else seq  # 맨 앞의 시작 알림은 빼고
    check(f"숨기기 → 찍기 → '읽는 중' → 결과 순서 {first}", first == ["hide", "capture", "show", "show"])
    shown = [t for k, t in order if k == "show"]
    check("결과 글이 뜬다", "[유니크] 테스트 1" in shown and "[유니크] 테스트 2" in shown)
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
