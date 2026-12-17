"""설치 파일의 본체. tools/dev/build_exe.py 가 프로그램 묶음(payload.tar.xz)과 함께 exe 한 개로 만든다.

  D2RPriceHelper-Setup.exe                 창을 띄워 설치 (이미 설치돼 있으면 새 버전으로 바꾼다. 설정·자료는 그대로)
  D2RPriceHelper-Setup.exe --silent [--no-launch] [--no-autostart] [--no-desktop]
                                           묻지 않고 설치 (테스트·자동화용). 실패하면 종료 코드 1, 사유는 임시 폴더의 로그
  D2RPriceHelper-Setup.exe --uninstall [--quiet]
                                           설치된 것 지우기. 설치된 프로그램 파일이 깨져 윈도우 설정에서 못 지울 때 쓴다

하는 일 (관리자 권한 없이, 지금 사용자에게만)
  1. 켜져 있는 이전 버전을 끈다
  2. 프로그램을 %LOCALAPPDATA%/Programs/D2RPriceHelper 에 푼다
  3. 윈도우에 등록한다: 설정 → 앱 목록(제거용), 시작 메뉴, 바탕화면 바로가기, 윈도우 켤 때 같이 켜기
  4. 프로그램을 켠다 → 처음이면 사용 안내 창이 뜬다
"""
import ctypes
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):  # 소스로 돌릴 때만: 모듈·묶음을 찾을 곳
    sys.path.insert(0, str(HERE.parent))
import apppaths  # noqa: E402
import winstall  # noqa: E402

RES = Path(getattr(sys, "_MEIPASS", HERE.parents[1] / "build" / "payload"))
PAYLOAD, INFO = RES / "payload.tar.xz", RES / "payload.json"
LOG = Path(tempfile.gettempdir()) / f"{apppaths.APP_ID}-setup.log"
SETUP_MUTEX = f"Local\\{apppaths.APP_ID}-setup"  # 설치 파일이 두 개 동시에 돌지 않게 하는 표식
APP_LOG = winstall.data_dir() / "logs" / "overlay.log"  # 설치된 프로그램이 남기는 기록
_mutex = None  # 설치가 끝날 때까지 쥐고 있어야 한다


def already_running():
    """다른 설치 창이 이미 열려 있는가. (아니면 표식을 잡는다)"""
    global _mutex
    _mutex = winstall.k32.CreateMutexW(None, False, SETUP_MUTEX)
    return ctypes.get_last_error() == 183  # 같은 이름이 이미 있다


def elevated():
    """설치 파일이 '관리자 권한으로 실행'으로 열렸나. 그러면 설치 끝에 켜는 프로그램도 관리자 권한이 되어, 나중에 일반 권한으로
    여는 새 버전 설치가 그 프로그램을 끄지 못한다. 다른 관리자 계정으로 올렸으면 그 계정에 설치된다.
    거절하지 않고 알리기만 한다 (2026-12-16 사용자 결정)."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


ADMIN_WARN = ("관리자 권한으로 열렸습니다. 이대로 설치하면 프로그램도 관리자 권한으로 켜져서, 나중에 새 버전을 설치할 때 "
              "켜져 있는 프로그램을 끄지 못할 수 있습니다. 되도록 이 창을 닫고 설치 파일을 그냥 두 번 눌러 다시 열어 주세요.")


def note(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg + "\n")
    except OSError:
        pass


def payload_info():
    """묶을 때 적어 둔 버전·파일 개수·크기 (payload.json). 못 읽으면 {}"""
    try:
        return json.loads(INFO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def compare_installed(new):
    """설치된 버전과 이 설치 파일의 버전 비교 → ('none'|'newer'|'same'|'older'|'unknown', 설치된 버전 글)"""
    if not winstall.installed_exe().exists() or winstall.pending_removal():  # 지우고 로그인 전: 처음 설치로
        return "none", None
    have = winstall.installed_version()
    a, b = apppaths.version_tuple(have), apppaths.version_tuple(new)
    if not a or not b:
        return "unknown", have
    return ("newer" if b > a else "same" if b == a else "older"), have


def silent(args):
    if already_running():
        note("다른 설치가 이미 돌고 있어 멈춤")
        return 1
    if elevated():
        note("관리자 권한으로 실행됨 (알리기만 하고 설치는 계속)")
    try:
        # 덮어 설치(새 버전)면 사용자가 꺼 둔 자동 시작·바탕화면 바로가기를 되살리지 않는다 (창 설치와 같게)
        # 지운 뒤 다음 로그인 전이라 폴더만 남아 지워지기를 기다리는 것은 설치돼 있는 것으로 보지 않는다
        upgrade = winstall.installed_exe().exists() and not winstall.pending_removal()
        auto = "--no-autostart" not in args and (winstall.autostart() if upgrade else True)
        desk = "--no-desktop" not in args and (winstall.shortcuts()[1].exists() if upgrade else True)
        info = payload_info()
        kind, have = compare_installed(info.get("version"))
        note(f"설치: 버전 {info.get('version', '?')} · 설치돼 있던 것 {have or '없음'} ({kind})")
        target = winstall.install(PAYLOAD, auto, desk, expect=info)
        if "--no-launch" not in args:
            proc = winstall.launch(target / f"{apppaths.APP}.exe")
            time.sleep(4)  # 창 설치처럼 몇 초 뒤에도 살아 있는지 본다 (백신이 막으면 바로 꺼진다)
            if proc.poll() is not None and not winstall.running():
                note("설치 뒤 프로그램이 바로 꺼졌거나 켜지지 않음")
                return 2
        return 0
    except Exception:
        note("설치 실패\n" + traceback.format_exc())
        return 1


class Window:
    WRAP = 440  # 글 줄 너비(포인트)

    def __init__(self, info):
        import tkinter as tk

        import uistyle as ui  # 색·글자 크기·단추 모양 (시세 도우미의 안내 창과 같은 것을 쓴다)
        self.tk, self.ui = tk, ui
        self.info = info
        self.total = max(int(info.get("bytes") or 1), 1)
        self.done = 0
        self.result = self.error = None
        self.installing = False  # 설치하는 동안에는 창을 닫을 수 없다
        self.proc = None
        self.upgrade = winstall.installed_exe().exists() and not winstall.pending_removal()  # silent() 와 같게
        kind, have = compare_installed(info.get("version"))
        r = self.root = tk.Tk()
        r.withdraw()  # 숨긴 채 내용을 채우고 자리를 정한 뒤 보여 준다
        r.title(f"{winstall.SHOWN} 설치")

        def px(pt):
            return ui.px(r, pt)

        r.configure(bg=ui.BG, padx=px(22), pady=px(18))
        r.resizable(False, False)
        try:
            r.iconbitmap(str(Path(getattr(sys, "_MEIPASS", HERE.parents[1])) / "assets" / "icon.ico"))
        except tk.TclError:
            pass
        wrap = px(self.WRAP)
        ui.label(r, f"{apppaths.TITLE} 설치", ui.BIG, ui.INK, True, wrap).pack(anchor="w")
        ui.label(r, "디아블로 2 레저렉션에서 아이템에 마우스를 올리고 Alt+Q 를 누르면,\n"
                    "카오스큐브 시세와 팔리는 물건인지를 화면에 보여 줍니다.", ui.SMALL, ui.INK, wrap=wrap).pack(
            anchor="w", pady=(px(6), px(10)))
        for text, sub in (("시세는 카오스큐브 '래더 소프트코어 경매' 낙찰가 기준입니다",
                           "스탠다드·하드코어와는 값이 다를 수 있습니다. 켜져 있는 동안 30분마다 새로 받아옵니다 "
                           "(작업 표시줄 오른쪽 아래 아이콘에서 언제든 끌 수 있습니다)"),
                          ("화면은 단축키를 누를 때만 읽습니다",
                           "게임 파일·메모리·키보드/마우스 입력은 건드리지 않습니다"),
                          ("못 읽은 화면은 최근 10장까지 이 PC에만 저장합니다 (어디로도 보내지 않습니다)",
                           "끄려면 아이콘 메뉴 → 설정 파일 열기 → \"captures\" 를 \"off\" 로 바꾸세요"),
                          ("블리자드 공식 프로그램이 아닙니다",
                           "계정 제재 여부를 장담할 수 없습니다 · 사용 책임은 사용자에게 있습니다"),
                          (f"지울 때: 아이콘 메뉴 → 프로그램 지우기, 또는 윈도우 설정 → 앱 → {apppaths.TITLE} → 제거",
                           "그래도 안 지워지면 이 설치 파일로 다시 설치한 뒤 지우세요 (깨진 프로그램 파일이 새로 바뀝니다)")):
            ui.mark_row(r, text, "dot", ui.INK3, wrap, sub=sub).pack(anchor="w", pady=px(2))
        ui.label(r, "설치 파일을 열 때 Windows 'PC 보호' 창이 뜨면 → '추가 정보' → '실행'을 누르세요",
                 ui.META, ui.INK2, wrap=wrap).pack(anchor="w", pady=(px(6), 0))
        if elevated():
            note("관리자 권한으로 실행됨 (창에 알림)")
            ui.mark_row(r, ADMIN_WARN, "cross", ui.WARN, wrap, fg=ui.WARN).pack(anchor="w", pady=(px(10), 0))
        new = info.get("version", "?")
        if kind == "older":  # 낮은 버전으로 덮으면 새 형식의 거래 자료를 못 읽을 수 있다 → 그래도 막지는 않고 분명히 알린다
            ui.mark_row(r, f"더 새로운 버전 {have}이(가) 설치돼 있습니다. 이 설치 파일은 낮은 버전 {new}입니다. "
                           "바꾸면 이전 버전으로 돌아가며, 설정은 그대로 둡니다.", "cross", ui.WARN, wrap,
                        fg=ui.WARN).pack(anchor="w", pady=(px(10), 0))
        elif self.upgrade:
            what = (f"같은 버전 {new}이(가) 이미 설치돼 있습니다. 다시 설치하며" if kind == "same" else
                    f"버전 {have} 이(가) 설치돼 있습니다. 새 버전 {new}(으)로 바꾸며" if kind == "newer" and have else
                    "이미 설치돼 있습니다. 이 설치 파일의 버전으로 바꾸며")
            ui.mark_row(r, f"{what}, 설정과 받아 둔 거래 자료는 그대로 둡니다.",
                        "check", ui.GOOD, wrap).pack(anchor="w", pady=(px(10), 0))
        self.auto = tk.BooleanVar(value=winstall.autostart() if self.upgrade else True)
        self.desk = tk.BooleanVar(value=winstall.shortcuts()[1].exists() if self.upgrade else True)
        for i, (var, text) in enumerate(((self.auto, "윈도우를 켤 때 같이 켜기 (권장 · 뒤에서 조용히 켜져 시세를 미리 받아 둡니다)"),
                                         (self.desk, "바탕화면에 바로가기 만들기"))):
            tk.Checkbutton(r, text=text, variable=var, bg=ui.BG, fg=ui.INK, selectcolor=ui.RAISED,
                           activebackground=ui.BG, activeforeground=ui.INK, font=ui.font(ui.SMALL), anchor="w", bd=0,
                           highlightthickness=0, cursor="hand2").pack(anchor="w", pady=(px(12 if i == 0 else 2), 0))
        ui.label(r, f"설치 위치: {winstall.install_dir()}", ui.META, ui.INK3, wrap=wrap).pack(anchor="w", pady=(px(12), 0))
        ui.label(r, f"약 {self.total / 1e6:.0f}MB · 버전 {info.get('version', '?')}", ui.META, ui.INK3,
                 wrap=wrap).pack(anchor="w")
        self.bar = ui.Bar(r, ui.GOLD, ui.BG, height=max(px(2), 2))  # 설치를 시작하면 보이는 진행 막대
        self.bar.track.pack(fill="x", pady=(px(12), px(4)))
        row = tk.Frame(r, bg=ui.BG)
        row.pack(fill="x")
        self.status = ui.label(row, " ", ui.META, ui.INK2)
        self.status.pack(side="left")
        self.cancel = ui.button(row, "취소", self.close)
        self.cancel.pack(side="right")
        label = {"newer": "새 버전으로 바꾸기", "same": "다시 설치", "older": "낮은 버전으로 바꾸기",
                 "unknown": "이 버전으로 바꾸기"}.get(kind, "설치")
        self.go = ui.button(row, label, self.start, primary=True)
        self.go.pack(side="right", padx=(0, px(6)))
        r.bind("<Return>", lambda _e: self.go.invoke())
        r.bind("<Escape>", lambda _e: self.close())
        r.protocol("WM_DELETE_WINDOW", self.close)  # 창의 X 단추
        r.update_idletasks()
        self.center = ((r.winfo_screenwidth() - r.winfo_reqwidth()) // 2,
                       max((r.winfo_screenheight() - r.winfo_reqheight()) // 3, 0))  # 화면 가운데, 조금 위쪽
        x, y = (-5000, -5000) if apppaths.SANDBOX else self.center  # 테스트 중에는 화면 밖에 둔다
        r.geometry(f"+{x}+{y}")
        r.deiconify()

    def close(self):
        """창 닫기·취소. 설치하는 동안에는 닫지 않는다 (풀다 말면 깨진 설치가 남을 수 있다)."""
        if self.installing:
            ctypes.windll.user32.MessageBoxW(None, "설치하는 중에는 닫을 수 없습니다.\n잠시만 기다려 주세요 (1~2분).",
                                             f"{winstall.SHOWN} 설치", 0x40)
            return
        self.root.destroy()

    def start(self):
        self.installing = True
        self.ui.enable(self.go, False)
        self.ui.enable(self.cancel, False)
        self.bar.track.config(bg=self.ui.LINE)
        self.status.config(text="설치하는 중…", fg=self.ui.INK2)
        opts = (self.auto.get(), self.desk.get())  # 창의 값은 창을 만든 쪽에서 읽어 넘긴다
        threading.Thread(target=self.work, args=opts, daemon=True).start()
        self.root.after(100, self.tick)

    def work(self, auto, desk):
        try:
            self.result = winstall.install(PAYLOAD, auto, desk, progress=lambda done: setattr(self, "done", done),
                                           expect=self.info)
        except Exception as ex:
            note("설치 실패\n" + traceback.format_exc())
            self.error = ex
        finally:
            self.installing = False

    def tick(self):
        if self.error is not None:
            self.status.config(text="설치하지 못했습니다", fg=self.ui.BAD)
            self.bar.set(0)
            why = str(self.error) if isinstance(self.error, winstall.InstallError) else (
                "백신이 막았거나, 디스크 공간이 모자라거나, 켜져 있던 프로그램이 끝나지 않았을 수 있습니다\n"
                "(작업 관리자에서 D2R 시세 도우미를 끝낸 뒤 다시 해 보세요).\n"
                "이전 버전이 있으면 그대로 두었습니다.")
            ctypes.windll.user32.MessageBoxW(None, f"설치하지 못했습니다.\n\n{why}\n\n"
                                             f"잠시 뒤 다시 시도해 주세요. 문의할 때는 아래 설치 기록 파일을 함께 보내 주세요:\n{LOG}\n\n"
                                             f"문의하는 곳: {apppaths.ISSUES.replace('https://', '')}",
                                             f"{winstall.SHOWN} 설치", 0x10)
            self.error = None
            self.ui.enable(self.go, True)
            self.ui.enable(self.cancel, True)
        elif self.result is not None:
            self.bar.set(1.0, self.ui.GOOD)
            self.status.config(text="설치가 끝났습니다. 프로그램을 켭니다…", fg=self.ui.GOOD)
            self.root.update()
            try:
                self.proc = winstall.launch(self.result / f"{apppaths.APP}.exe")
            except OSError as ex:
                note(f"실행 실패: {ex}")
            self.root.after(4000, self.verify_launch)  # 몇 초 뒤에도 살아 있는지 본다
        else:
            self.bar.set(min(self.done / self.total, 0.99))
            self.status.config(text=f"설치하는 중…  {min(self.done * 100 // self.total, 99)}%")
            self.root.after(100, self.tick)

    def verify_launch(self):
        """켠 프로그램이 몇 초 뒤에도 살아 있는가. 바로 꺼졌으면 (백신이 막았을 수 있다) 알린다."""
        alive = self.proc is not None and (self.proc.poll() is None or winstall.running())
        if not alive:
            note("설치 뒤 프로그램이 바로 꺼졌거나 켜지지 않음")
            ctypes.windll.user32.MessageBoxW(
                None, "설치는 끝났지만 프로그램이 켜지지 않았거나 바로 꺼졌습니다.\n"
                      "백신이 막았을 수 있습니다. 시작 메뉴에서 직접 실행해 보고, 그래도 안 되면\n"
                      "Windows 보안 → 바이러스 및 위협 방지 → 보호 기록에서 차단·격리됐는지 확인해 주세요\n"
                      "(다른 백신을 쓰면 그 백신의 검역소·차단 목록).\n\n"
                      f"프로그램 기록: {APP_LOG}\n설치 기록: {LOG}", f"{winstall.SHOWN} 설치", 0x30)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    args = sys.argv[1:]
    if "--uninstall" in args:  # 설치된 프로그램 exe 가 깨져 윈도우 설정에서 못 지울 때 (1차 리뷰 I3)
        sys.exit(winstall.uninstall(quiet="--quiet" in args))
    if "--silent" in args:
        sys.exit(silent(args))
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 글자가 흐릿하지 않게
    except (AttributeError, OSError):
        pass
    if already_running():
        ctypes.windll.user32.MessageBoxW(None, "설치 창이 이미 열려 있습니다.\n열려 있는 창을 확인해 주세요.",
                                         f"{winstall.SHOWN} 설치", 0x40)
        return
    Window(payload_info()).run()


if __name__ == "__main__":
    main()
