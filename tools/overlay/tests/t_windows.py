"""안내 창 · 설치 창 · 알림 영역 메뉴 테스트. 창은 화면 밖에 그려서 그림 파일로 저장한다(눈으로 확인용).

실제 설정·등록을 건드리지 않게 D2R_PRICE_SANDBOX + 임시 설정 파일로 돌린다.

사용:  python tools/overlay/tests/t_windows.py [그림을 저장할 폴더]
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import sys
import tempfile
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TMP = Path(tempfile.mkdtemp(prefix="d2r_windows_"))
os.environ["D2R_PRICE_SANDBOX"] = str(TMP)
os.environ["D2R_PRICE_TEST"] = "1"
sys.path[:0] = [str(ROOT / "tools" / "overlay"), str(ROOT / "tools"), str(ROOT / "tools" / "installer")]
import apppaths  # noqa: E402

apppaths.SETTINGS = TMP / "settings.json"  # 메뉴에서 켜고 끄는 것이 실제 설정 파일에 적히지 않게
import app  # noqa: E402
import winstall  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP
ok = True
u, g = ctypes.windll.user32, ctypes.windll.gdi32
for f, res in ((u.GetWindowDC, ctypes.c_void_p), (g.CreateCompatibleDC, ctypes.c_void_p),
               (g.CreateCompatibleBitmap, ctypes.c_void_p), (g.SelectObject, ctypes.c_void_p)):
    f.restype = res
u.GetWindowDC.argtypes = [ctypes.c_void_p]
u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
u.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
g.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what)


def snap(win, path):
    """화면에 보이지 않는 창도 그 내용을 그림으로 받는다. → (가로, 세로)"""
    from PIL import Image
    hwnd = int(win.wm_frame(), 16)
    rect = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)
    head = (ctypes.c_uint32 * 10)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)  # BITMAPINFOHEADER
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, head, 0)
    Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).save(path)
    return w, h


def run_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, winstall.RUN_KEY) as key:
            return winreg.QueryValueEx(key, apppaths.APP_ID)[0]
    except FileNotFoundError:
        return None


try:
    import tkinter as tk

    # 1. 안내 창
    lines = app.guide_lines(True)
    text = "\n".join(t for _, t in lines)
    check("안내 글에 단축키·뒤에서 하는 일·끄는 법이 들어 있다",
          all(w in text for w in ("Alt+Q", "Alt+A", "Alt+S", "Alt+D", "30분마다", "카오스큐브", "끄기", "우클릭", "같이 켜")))
    check("소스로 돌릴 때는 '지우기' 안내를 넣지 않는다 (설치판에만 해당)", "프로그램 지우기" not in text)
    root = tk.Tk()
    root.withdraw()
    popup = app.Popup(root)  # 실제 프로그램처럼 시세 팝업 창이 먼저 있다 (이게 있으면 뒤에 만든 창의 자리 지정이 무시되던 일이 있었다)
    guide = app.Guide(root)
    guide.show(first=True)
    root.update()
    size = snap(guide.win, OUT / "guide.png")
    check(f"안내 창이 그려진다 {size}, 테스트 중에는 화면 밖에 둔다", size[0] > 400 and size[1] > 300 and guide.win.winfo_x() < -1000)
    check("처음엔 쓰는 법·끄는 법까지만 보이고 나머지는 '자세히 보기'로 접혀 있다 (2차 리뷰 안내 #19)",
          guide.detail is not None and not guide.detail.winfo_ismapped())
    h0 = guide.win.winfo_reqheight()
    guide.more_btn.invoke()
    root.update()
    snap(guide.win, OUT / "guide_more.png")
    check(f"'자세히 보기'를 누르면 펼쳐진다 (창 높이 {h0} → {guide.win.winfo_reqheight()})",
          guide.detail.winfo_ismapped() and guide.win.winfo_reqheight() > h0)
    guide.more_btn.invoke()
    root.update()
    check("다시 누르면 접힌다", not guide.detail.winfo_ismapped())
    guide.show()  # 다시 열면 앞의 것을 닫고 새로 연다
    root.update()
    check("다시 열어도 창은 하나", len([w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == winstall.SHOWN]) == 1)
    keep, apppaths.SANDBOX = apppaths.SANDBOX, None  # 실제처럼 화면에 놓이는 자리 확인 (창이 잠깐 보였다 닫힌다)
    try:
        guide.show()
        root.update()
        mid = guide.win.winfo_x() + guide.win.winfo_width() / 2
        check(f"실제로는 화면 가운데에 뜬다 (창 가운데 {mid:.0f} / 화면 가운데 {root.winfo_screenwidth() / 2:.0f}, 위에서 {guide.win.winfo_y()})",
              abs(mid - root.winfo_screenwidth() / 2) < 40 and 0 <= guide.win.winfo_y() < root.winfo_screenheight() / 2)
        guide.win.destroy()
    finally:
        apppaths.SANDBOX = keep

    # 2. 알림 영역 메뉴
    def item(cmd):
        """메뉴에서 번호가 cmd 인 줄 (줄 순서가 바뀌어도 테스트가 깨지지 않게)."""
        return next(m for m in app.tray_menu() if m and m[0] == cmd)

    menu = app.tray_menu()
    labels = [m[1] for m in menu if m]
    by = {m[0]: m for m in menu if m}
    print("   메뉴:", " | ".join(m[1] + (" ✓" if m[2] else "") if m else "──" for m in menu))
    check("맨 위는 누를 수 없는 상태 줄, 맨 아래는 끄기",
          menu[0][0] == 0 and ("시세" in menu[0][1] or "거래 자료" in menu[0][1]) and menu[-1][0] == 9)
    check("시세 자동 받기가 켜진 것으로 보인다", by[5][2] is True and "30분" in by[5][1])
    check("소스로 돌릴 때는 '프로그램 지우기'가 없다", 8 not in by)
    app.tray_pick(5)
    check("메뉴에서 끄면: 설정에 적히고, 꺼진 것으로 보이고, 자동 갱신 간격이 0",
          '"auto_update": false' in apppaths.SETTINGS.read_text(encoding="utf-8")
          and item(5)[2] is False and apppaths.auto_update_minutes() == 0)
    app.tray_pick(5)
    check("다시 켜면 30분", apppaths.auto_update_minutes() == 30 and item(5)[2] is True)
    check("자동 시작: 처음엔 꺼짐", by[4][2] is False and run_value() is None)
    app.tray_pick(4)
    value = run_value()
    check(f"메뉴에서 켜면 등록된다: {value}", value and "--autostart" in value and "app.py" in value and "pythonw" in value.lower()
          and item(4)[2] is True)
    app.tray_pick(4)
    check("다시 누르면 지워진다", run_value() is None and item(4)[2] is False)
    notes = []
    while not app.events.empty():
        notes.append(app.events.get()[1])
    check(f"켜고 끌 때마다 무엇이 바뀌었는지 알린다 ({len(notes)}번)", len(notes) == 4 and all(notes))
    root.destroy()

    # 3. 설치 창 (설치는 하지 않는다)
    import json

    import setup_main
    info = json.loads(setup_main.INFO.read_text(encoding="utf-8")) if setup_main.INFO.exists() else {"bytes": 250_000_000, "version": "?"}
    win = setup_main.Window(info)
    win.root.update()
    size = snap(win.root, OUT / "setup.png")
    check(f"설치 창이 그려진다 {size} · 기본으로 자동 시작과 바탕화면 바로가기가 켜져 있다",
          size[0] > 400 and size[1] > 250 and win.auto.get() is True and win.desk.get() is True and not win.upgrade)
    mid = win.center[0] + win.root.winfo_reqwidth() / 2
    check(f"설치 창은 화면 가운데에 놓는다 (테스트 중에는 화면 밖: {win.root.winfo_x()})",
          abs(mid - win.root.winfo_screenwidth() / 2) < 40 and win.root.winfo_x() < -1000)
    def texts(w):
        out = []
        for c in w.winfo_children():
            try:
                out.append(str(c.cget("text")))
            except Exception:
                pass
            out.append(texts(c))
        return " ".join(out)

    need = ("래더 소프트코어", "블리자드 공식", "장담할 수 없습니다", "captures", "최근 10장", "이 PC에만")
    shown = texts(win.root)
    check(f"설치 창에 안내 문구가 있다 (빠진 것: {[w for w in need if w not in shown]})", all(w in shown for w in need))
    guide_text = " ".join(t for _, t in app.guide_lines(True))
    want = need[:3] + ("captures", "최근 10장", "이 PC에만")
    check(f"안내 창에도 같은 문구가 있다 (빠진 것: {[w for w in want if w not in guide_text]})",
          all(w in guide_text for w in want))
    check("설치 중 창 닫기를 막는 처리가 걸려 있다 (X 단추)", bool(win.root.protocol("WM_DELETE_WINDOW")))
    check("설치 창이 이미 떠 있으면 두 번째는 막는다", setup_main.already_running() is False and setup_main.already_running() is True)
    win.root.destroy()
    real_elevated = setup_main.elevated
    try:
        setup_main.elevated = lambda: False
        win = setup_main.Window(info)
        check("일반 권한이면 관리자 경고가 없다", "관리자 권한으로 열렸습니다" not in texts(win.root))
        win.root.destroy()
        setup_main.elevated = lambda: True
        win = setup_main.Window(info)
        win.root.update()
        snap(win.root, OUT / "setup_admin.png")
        shown = texts(win.root)
        check("관리자 권한으로 열면 경고만 하고 설치 단추는 그대로", "관리자 권한으로 열렸습니다" in shown
              and str(win.go.cget("state")) != "disabled")
        win.root.destroy()
    finally:
        setup_main.elevated = real_elevated
    print("그림:", OUT / "guide.png", "|", OUT / "setup.png")
finally:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, winstall.RUN_KEY, 0, winreg.KEY_WRITE) as key:
            winreg.DeleteValue(key, apppaths.APP_ID)
    except OSError:
        pass
    if OUT != TMP:
        shutil.rmtree(TMP, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
