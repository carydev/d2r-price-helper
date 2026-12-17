"""단축키 켜짐·꺼짐 전환 테스트 (게임 없이).

'게임 창이 앞에 있을 때만 단축키를 등록한다'를 확인한다. 게임을 띄울 수 없으니, 지금 앞에 나와 있는 창의 제목을
게임 창 제목인 것처럼 넣어 주고(초점은 건드리지 않는다) 등록 여부를 다른 프로세스에서 확인한다.

사용:  set D2R_PRICE_TEST=1 && python tools/overlay/tests/t_hotkeys.py
"""
import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

os.environ["D2R_PRICE_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
u = ctypes.windll.user32
CHECK = ("import ctypes; u = ctypes.windll.user32; "
         "print(','.join('free' if u.RegisterHotKey(None, 1, m, vk) and u.UnregisterHotKey(None, 1) else 'held' "
         "for m, vk in %r))")


def state():
    """다른 프로세스에서 같은 단축키를 등록해 본다: 되면 비어 있음(free), 안 되면 누가 쥐고 있음(held)."""
    keys = [(v[1], v[2]) for v in app.HOTKEYS.values()]
    return subprocess.run([sys.executable, "-c", CHECK % (keys,)], capture_output=True, text=True).stdout.strip()


fg = u.GetForegroundWindow()
buf = ctypes.create_unicode_buffer(300)
u.GetWindowTextW(fg, buf, 300)
print("단축키:", [v[3] for v in app.HOTKEYS.values()], "| 지금 앞에 있는 창 제목 길이:", len(buf.value))
ok = True

app.GAME_TITLE = "없는 창 제목 ###"
print("1) 게임 없음 → game_focused =", app.game_focused(u), "(False 여야 함)")
ok &= app.game_focused(u) is False
if buf.value and u.FindWindowW(None, buf.value) == fg:
    app.GAME_TITLE = buf.value
    print("2) 앞에 있는 창이 게임 → game_focused =", app.game_focused(u), "(True 여야 함)")
    ok &= app.game_focused(u) is True
    app.GAME_TITLE = "없는 창 제목 ###"
    before = state()
    threading.Thread(target=app.hotkey_thread, daemon=True).start()
    time.sleep(1.0)
    off = state()
    app.GAME_TITLE = buf.value          # 게임 창이 앞에 온 것처럼
    time.sleep(0.8)
    on = state()
    app.GAME_TITLE = "없는 창 제목 ###"  # 게임 창이 뒤로 간 것처럼
    time.sleep(0.8)
    off2 = state()
    print(f"3) 시작 전 {before} → 게임 없음 {off} → 게임이 앞 {on} → 게임이 뒤 {off2}")
    n = len(app.HOTKEYS)
    ok &= off == ",".join(["free"] * n) and on == ",".join(["held"] * n) and off2 == ",".join(["free"] * n)
    if app.TRAY:  # 알림 영역 아이콘: 사라져도 다시 넣는가 (윈도우가 막 켜졌을 때, 탐색기가 다시 떴을 때)
        import tray
        t = app.TRAY
        t.remove()
        t.ok = False
        time.sleep(6.5)
        print("4) 아이콘을 못 넣은 상태로 두면 5초쯤 뒤 다시 넣는다 →", t.ok)
        ok &= t.ok
        t.remove()
        t.ok = False
        tray.user32.PostMessageW(t.hwnd, tray.user32.RegisterWindowMessageW("TaskbarCreated"), 0, 0)
        time.sleep(1.0)
        print("5) '작업 표시줄이 새로 떴다'는 알림을 받으면 바로 다시 넣는다 →", t.ok)
        ok &= t.ok
        t.remove()
else:
    print("2) 앞에 있는 창을 제목으로 찾을 수 없어 전환 테스트은 건너뜀")
    ok = False
print("결과:", "통과" if ok else "실패/건너뜀")
