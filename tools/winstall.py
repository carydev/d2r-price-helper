"""윈도우에 설치·등록·제거. 표준 라이브러리만 쓴다. 설치 파일(Setup)과 프로그램 본체가 같이 쓴다.

사용자 단위 설치라 관리자 권한이 필요 없다.
  프로그램     %LOCALAPPDATA%/Programs/D2RPriceHelper     설치 파일이 풀어 놓는다
  자료·설정    %LOCALAPPDATA%/D2RPriceHelper              프로그램이 만든다 (설정, 시세표, 수집 DB, 판독 기록, 판매 목록, 로그)
  제거 목록    HKCU/…/Uninstall/D2RPriceHelper            윈도우 설정 → 앱 에 보이게 하고, 거기서 지울 수 있게
  자동 시작    HKCU/…/Run 의 D2RPriceHelper 값            윈도우를 켤 때 같이 켜기
  바로가기     시작 메뉴, 바탕화면(선택)
제거(uninstall)는 위 전부를 지운다. 바탕화면에 만들어 준 판매글 txt 는 사용자의 문서라 남긴다.
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import time
import winreg
from pathlib import Path

import apppaths

APP, APP_ID, TITLE = apppaths.APP, apppaths.APP_ID, apppaths.TITLE
SHOWN = TITLE + (" (테스트)" if apppaths.SANDBOX else "")  # 제거 목록·바로가기에 보이는 이름
MUTEX = f"Local\\{APP_ID}"          # 켜져 있는 동안 잡고 있는 표식 (중복 실행 방지, 켜져 있는지 확인)
QUIT_EVENT = f"Local\\{APP_ID}-quit"  # 이 신호를 켜면 켜져 있는 프로그램이 스스로 끝낸다 (설치·제거가 쓴다)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"  # 작업 관리자에서 켜고 끈 기록
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}"
NO_WINDOW = 0x08000000
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
for _name, _res, _args in (
        ("OpenMutexW", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.LPCWSTR]),
        ("OpenEventW", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.LPCWSTR]),
        ("CreateEventW", wt.HANDLE, [wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR]),
        ("CreateMutexW", wt.HANDLE, [wt.LPVOID, wt.BOOL, wt.LPCWSTR]),
        ("SetEvent", wt.BOOL, [wt.HANDLE]),
        ("CloseHandle", wt.BOOL, [wt.HANDLE]),
        ("WaitForSingleObject", wt.DWORD, [wt.HANDLE, wt.DWORD]),
        ("CreateToolhelp32Snapshot", wt.HANDLE, [wt.DWORD, wt.DWORD]),
        ("OpenProcess", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]),
        ("TerminateProcess", wt.BOOL, [wt.HANDLE, wt.UINT]),
        ("QueryFullProcessImageNameW", wt.BOOL, [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]),
        ("SetDllDirectoryW", wt.BOOL, [wt.LPCWSTR])):
    getattr(k32, _name).restype, getattr(k32, _name).argtypes = _res, _args


# ---------- 위치 ----------
def _folder(csidl):
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return None


def install_dir():
    return apppaths.LOCAL / "Programs" / APP


def data_dir():
    """설치판이 자료를 두는 곳. (소스로 돌릴 때의 자료 폴더 = 저장소 와는 다르다. 제거는 이곳만 지운다)"""
    return apppaths.LOCAL / APP


def start_menu_dir():
    if apppaths.SANDBOX:
        return Path(apppaths.SANDBOX) / "StartMenu"
    return _folder(0x02) or Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def desktop_dir():
    if apppaths.SANDBOX:
        return Path(apppaths.SANDBOX) / "Desktop"
    return _folder(0x10) or Path.home() / "Desktop"


def shortcuts():
    return start_menu_dir() / f"{SHOWN}.lnk", desktop_dir() / f"{SHOWN}.lnk"


def installed_exe():
    return install_dir() / f"{APP}.exe"


def is_installed_copy():
    """지금 돌고 있는 것이 설치된 프로그램 본체인가 (소스 실행·설치 파일이 아니라)."""
    return apppaths.FROZEN and _same(Path(sys.executable).parent, install_dir())


def _same(a, b):
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _under(path, folder):
    p, f = os.path.normcase(os.path.abspath(str(path))), os.path.normcase(os.path.abspath(str(folder)))
    return p.startswith(f.rstrip("\\/") + os.sep)


# ---------- 바로가기 (.lnk) ----------
class _GUID(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]


def _method(obj, index, restype, *argtypes):
    """COM 객체의 index 번째 함수."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(table[index])


def make_shortcut(path, target, args="", desc="", workdir=None):
    """바로가기 파일을 만든다 (윈도우 셸의 IShellLink 를 직접 부른다)."""
    ole = ctypes.OleDLL("ole32")

    def guid(text):
        g = _GUID()
        ole.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        return g

    hr = ctypes.HRESULT
    try:
        ole.CoInitialize(None)
    except OSError:  # 이 스레드가 이미 다른 방식으로 준비돼 있다 → 그대로 쓴다
        pass
    link, pfile = ctypes.c_void_p(), ctypes.c_void_p()
    ole.CoCreateInstance(ctypes.byref(guid("{00021401-0000-0000-C000-000000000046}")), None, 1,
                         ctypes.byref(guid("{000214F9-0000-0000-C000-000000000046}")), ctypes.byref(link))
    try:
        _method(link, 20, hr, wt.LPCWSTR)(link, str(target))                       # SetPath
        _method(link, 11, hr, wt.LPCWSTR)(link, args)                              # SetArguments
        _method(link, 7, hr, wt.LPCWSTR)(link, desc)                               # SetDescription
        _method(link, 9, hr, wt.LPCWSTR)(link, str(workdir or Path(target).parent))  # SetWorkingDirectory
        _method(link, 17, hr, wt.LPCWSTR, ctypes.c_int)(link, str(target), 0)      # SetIconLocation
        _method(link, 0, hr, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(
            link, ctypes.byref(guid("{0000010B-0000-0000-C000-000000000046}")), ctypes.byref(pfile))  # → IPersistFile
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            _method(pfile, 6, hr, wt.LPCWSTR, wt.BOOL)(pfile, str(path), True)     # Save
        finally:
            _method(pfile, 2, ctypes.c_ulong)(pfile)
    finally:
        _method(link, 2, ctypes.c_ulong)(link)


# ---------- 자동 시작 ----------
def autostart_command():
    """윈도우가 켜질 때 실행할 명령. --autostart 가 붙으면 프로그램이 안내 창 없이 조용히 켜진다."""
    if apppaths.FROZEN:
        exe = installed_exe() if installed_exe().exists() else Path(sys.executable)
        return f'"{exe}" --autostart'
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else py}" -X utf8 "{apppaths.RES / "tools" / "overlay" / "app.py"}" --autostart'


def autostart(turn=None, command=None):
    """윈도우를 켤 때 같이 켜지게 돼 있는가. turn 이 True/False 면 그렇게 바꾼 뒤의 상태를 돌려준다."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if turn is True:
            winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, command or autostart_command())
        elif turn is False:
            _delete_value(key, APP_ID)
        try:
            on = bool(winreg.QueryValueEx(key, APP_ID)[0])
        except FileNotFoundError:
            on = False
    # 작업 관리자의 '시작프로그램'에서 꺼 둔 기록이 있으면 Run 값이 있어도 안 켜진다
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            if turn is not None:
                _delete_value(key, APP_ID)  # 여기서 켜거나 끄면 그 기록은 지운다 (켰는데 안 켜지는 일이 없게)
            else:
                flag = winreg.QueryValueEx(key, APP_ID)[0]
                if flag and flag[0] % 2 == 1:
                    on = False
    except OSError:
        pass
    return on


def _delete_value(key, name):
    try:
        winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


# ---------- 등록 / 등록 지우기 ----------
def folder_size(path):
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())


def register(folder, autostart_on=True, desktop_on=True):
    """설치한 폴더를 윈도우에 알린다: 제거 목록, 시작 메뉴, (선택) 바탕화면 바로가기, 자동 시작."""
    exe = Path(folder) / f"{APP}.exe"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
        for name, value in (("DisplayName", SHOWN), ("DisplayVersion", apppaths.VERSION), ("Publisher", "D2R Price Helper"),
                            ("DisplayIcon", str(exe)), ("InstallLocation", str(folder)),
                            ("UninstallString", f'"{exe}" --uninstall'),
                            ("QuietUninstallString", f'"{exe}" --uninstall --quiet'),
                            ("InstallDate", time.strftime("%Y%m%d"))):
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name, value in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", folder_size(folder) // 1024)):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
    menu, desk = shortcuts()
    desc = "아이템에 마우스를 올리고 단축키를 누르면 카오스큐브 시세를 보여 줍니다"
    # 바로가기는 없어도 프로그램은 돈다: 바탕화면이 OneDrive·백신 랜섬웨어 보호(제어된 폴더 액세스)로 막혀 있어도
    # 설치 전체를 되돌리지 않고 기록만 남긴다
    for path, want in ((menu, True), (desk, desktop_on)):
        try:
            make_shortcut(path, exe, desc=desc) if want else _unlink(path)
        except Exception as ex:
            apppaths.log(f"바로가기를 만들지 못함(설치는 계속): {path} · {ex!r}")
    autostart(bool(autostart_on), f'"{exe}" --autostart')


def unregister(entry=True):
    """윈도우에 등록한 것을 지운다: 자동 시작, 바로가기, (entry=True 면) 제거 목록 항목.
    제거는 entry=False 로 먼저 부르고, 파일이 지워진 뒤에 unregister_entry() 를 부른다 —
    파일이 남았는데 제거 목록에서 먼저 사라지면 사용자가 다시 지울 곳이 없다."""
    autostart(False)
    for lnk in shortcuts():
        _unlink(lnk)
    if entry:
        unregister_entry()


def unregister_entry():
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except FileNotFoundError:
        pass


def _unlink(path):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


# ---------- 켜져 있는 프로그램 끄기 ----------
def running():
    h = k32.OpenMutexW(0x00100000, False, MUTEX)
    if h:
        k32.CloseHandle(h)
    return bool(h)


def ask_quit(timeout=10.0):
    """켜져 있는 프로그램에게 끝내 달라고 신호를 보낸다. → 꺼졌으면(원래 꺼져 있었어도) True"""
    h = k32.OpenEventW(0x0002, False, QUIT_EVENT)
    if h:
        k32.SetEvent(h)
        k32.CloseHandle(h)
    end = time.time() + timeout
    while running() and time.time() < end:
        time.sleep(0.2)
    return not running()


class _PROCESSENTRY(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * 260)]


k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY)]
k32.Process32FirstW.restype = k32.Process32NextW.restype = wt.BOOL


def kill_under(folder, wait_ms=5000):
    """folder 안의 실행 파일로 돌고 있는 프로세스를 (나 자신만 빼고) 끝낸다. → 끝낸 개수
    신호로 못 끈 본체, 그리고 시세를 받던 --tool 프로세스가 남아 있으면 파일을 지울 수 없다."""
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == wt.HANDLE(-1).value:
        return 0
    entry, killed = _PROCESSENTRY(), 0
    entry.dwSize = ctypes.sizeof(entry)
    more = k32.Process32FirstW(snap, ctypes.byref(entry))
    while more:
        pid = entry.th32ProcessID
        if pid != os.getpid():
            h = k32.OpenProcess(0x1000 | 0x0001 | 0x00100000, False, pid)  # 경로 조회 · 끝내기 · 기다리기
            if h:
                buf, size = ctypes.create_unicode_buffer(32768), wt.DWORD(32768)
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) and _under(buf.value, folder):
                    if k32.TerminateProcess(h, 1):
                        k32.WaitForSingleObject(h, wait_ms)
                        killed += 1
                k32.CloseHandle(h)
        more = k32.Process32NextW(snap, ctypes.byref(entry))
    k32.CloseHandle(snap)
    return killed


def stop_program(folder):
    """설치·제거 전에: 켜져 있는 프로그램을 끄고(먼저 부탁, 안 되면 강제), 남은 프로세스를 정리한다."""
    ask_quit()
    kill_under(folder)


# ---------- 폴더 지우기 ----------
def _safe_to_delete(path):
    """지워도 되는 폴더인가: 이름이 프로그램 이름이고, 사용자 프로그램 폴더 아래여야 한다 (엉뚱한 폴더를 지우지 않게)."""
    path = Path(path)
    return path.name in (APP, APP + ".new", APP + ".old") and (
        _same(path.parent, apppaths.LOCAL) or _same(path.parent, apppaths.LOCAL / "Programs"))


def remove_tree(path, seconds=6.0):
    """폴더를 통째로 지운다 (잠긴 파일이 풀리기를 잠깐 기다리며 다시 해 본다). → 다 지웠으면 True"""
    path = Path(path)
    if not _safe_to_delete(path):
        raise RuntimeError(f"지우면 안 되는 폴더: {path}")
    end = time.time() + seconds
    while path.exists():
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists() or time.time() > end:
            break
        time.sleep(0.3)
    return not path.exists()


def remove_later(paths):
    """이 프로세스가 끝난 뒤에 폴더를 지운다 (실행 중인 자기 자신은 지울 수 없어서, 창 없는 cmd 에게 맡긴다).
    경로는 환경 변수로 넘긴다 — 명령 줄에 한글 경로를 직접 쓰지 않는다.
    주의(O-12): 창 없는 cmd 가 ping 으로 기다리며 되풀이하는 모양은 백신이 의심하기 좋다. 새 방식을 만들기보다
    이 한 곳만 쓰고, 남은 폴더는 다음 설치·제거가 다시 지운다."""
    env = dict(os.environ)
    wipe, check = [], []
    for i, p in enumerate(paths):
        if not _safe_to_delete(p):
            raise RuntimeError(f"지우면 안 되는 폴더: {p}")
        env[f"D2R_RM{i}"] = str(p)
        wipe.append(f'(if exist "%D2R_RM{i}%" rmdir /s /q "%D2R_RM{i}%" >nul 2>&1)')
        check.append(f'(if exist "%D2R_RM{i}%" set D2R_LEFT=1)')
    # 1초 간격으로 최대 90번: 지워 보고, 다 없어졌으면 끝낸다
    loop = (f'for /l %i in (1,1,90) do @({" & ".join(wipe)} & set D2R_LEFT=& {" & ".join(check)} & '
            f'(if not defined D2R_LEFT exit) & ping -n 2 127.0.0.1 >nul)')
    subprocess.Popen(f'cmd.exe /v:off /d /s /c "{loop}"', env=env, cwd=os.environ.get("SystemRoot", "C:/Windows"),
                     creationflags=NO_WINDOW, close_fds=True)


# ---------- 제거 ----------
def uninstall(quiet=False):
    """프로그램을 지운다: 켜져 있으면 끄고, 등록(자동 시작·바로가기)과 자료, 프로그램 파일을 모두 지운다.
    제거 목록 항목은 파일이 지워진 뒤(또는 지우기가 예약된 뒤)에 지운다 — 실패하면 다시 시도할 곳이 남는다.
    → 종료 코드 (0 지움·지우기 예약, 1 취소, 2 일부를 못 지움)"""
    u = ctypes.windll.user32
    if not quiet:
        posts = data_dir() / "data" / "판매글"  # 바탕화면에 못 써서 자료 폴더에 둔 판매글 (sell.write_post)
        kept = sorted(posts.glob("*.txt")) if posts.is_dir() else []
        text = (f"{TITLE}를 이 컴퓨터에서 지울까요?\n\n"
                "지워지는 것:\n"
                "  · 프로그램, 설정, 받아 둔 거래 자료, 판독 기록, 판매 목록\n"
                "  · 윈도우 켤 때 같이 켜기 등록, 바로가기\n"
                + (f"  · 바탕화면에 못 써서 자료 폴더에 만든 판매글 {len(kept)}개 — 남기려면 먼저 옮기세요:\n"
                   f"    {posts}\n" if kept else "")
                + "남는 것: 바탕화면에 만들어 둔 판매글 (txt)")
        if u.MessageBoxW(None, text, f"{SHOWN} 지우기", 0x4 | 0x20 | 0x100 | 0x40000) != 6:  # 예/아니요, 기본 '아니요'
            return 1
    target, data = install_dir(), data_dir()
    stop_program(target)
    unregister(entry=False)
    try:  # 설치 파일이 임시 폴더에 남긴 설치 기록도 지운다 (setup_main.LOG 와 같은 이름)
        (Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") / f"{apppaths.APP_ID}-setup.log").unlink()
    except OSError:
        pass
    leftovers = [target.with_name(APP + ".new"), target.with_name(APP + ".old")]  # 설치가 도중에 멈춘 흔적
    me_inside = apppaths.FROZEN and _under(sys.executable, target)
    left = []
    for p in [data, target, *leftovers]:
        if p.exists() and (p == target and me_inside or not remove_tree(p)):  # 돌고 있는 나 자신의 폴더는 나중에
            left.append(p)
    scheduled = False
    if left:
        try:
            remove_later(left)  # 내가 끝난 뒤에 지워진다
            scheduled = True
        except Exception as ex:
            apppaths.log(f"나중에 지우기를 예약하지 못함: {ex!r}")
    if not left or scheduled:
        unregister_entry()
    if not quiet:
        if not left:
            text, icon = f"{TITLE}를 지웠습니다.", 0x40
        elif scheduled:
            text, icon = f"{TITLE}를 지우는 중입니다.\n프로그램 폴더는 잠시 뒤 완전히 지워집니다.", 0x40
        else:
            text = (f"{TITLE}를 다 지우지 못했습니다.\n이 폴더를 직접 지워 주세요:\n"
                    + "\n".join(str(p) for p in left))
            icon = 0x30
        if icon == 0x40:
            u.MessageBoxTimeoutW(None, text, f"{SHOWN} 지우기", icon | 0x40000, 0, 6000)
        else:  # 못 지운 것은 사용자가 읽고 닫을 때까지 둔다
            u.MessageBoxW(None, text, f"{SHOWN} 지우기", icon | 0x40000)
    return 0 if not left or scheduled else 2


# ---------- 설치 (설치 파일이 부른다) ----------
class InstallError(RuntimeError):
    """설치 실패. 메시지는 사용자에게 그대로 보여 줘도 되는 한국어다."""


def _rename_retry(src, dst, seconds=10.0):
    """폴더 이름 바꾸기. 백신·탐색기가 잠깐 쥐고 있으면 잠시 기다려 다시 한다."""
    end = time.time() + seconds
    while True:
        try:
            os.replace(src, dst)
            return
        except OSError:
            if time.time() > end:
                raise
            time.sleep(0.4)


def _extract(payload, dest, progress):
    import tarfile
    dest.mkdir(parents=True, exist_ok=True)
    done = 0
    with tarfile.open(payload, "r|xz") as tar:
        for member in tar:
            name = member.name.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/") or not (member.isfile() or member.isdir()):
                continue
            tar.extract(member, dest)
            done += member.size
            if progress:
                progress(done)


def install(payload, autostart_on=True, desktop_on=True, progress=None):
    """payload(프로그램 폴더를 묶은 tar.xz)를 설치 위치에 풀고 윈도우에 등록한다. 자료·설정은 건드리지 않는다.
    옆 폴더(.new)에 풀어 확인한 뒤 옛 폴더와 바꾼다: 어디서 실패하든 옛 설치가 그대로 돌아온다.
    등록(제거 목록·바로가기·자동 시작)은 교체가 끝난 뒤에만 한다.
    progress(받은 바이트): 진행 표시용. → 설치한 폴더"""
    target = install_dir()
    new, old = target.with_name(APP + ".new"), target.with_name(APP + ".old")
    for stale in (new, old):  # 지난 설치가 도중에 멈춘 흔적
        if stale.exists() and not remove_tree(stale, 10):
            raise InstallError(f"이전 설치의 임시 폴더를 지우지 못했습니다 (다른 프로그램이 쓰고 있습니다).\n{stale}")
    try:
        _extract(payload, new, progress)
        exe = new / f"{APP}.exe"
        if not exe.is_file() or exe.stat().st_size == 0:
            raise InstallError("설치 파일이 온전하지 않습니다 (프로그램 파일이 없습니다). 설치 파일을 다시 받아 주세요.")
    except InstallError:
        remove_tree(new, 5)
        raise
    except Exception as ex:
        remove_tree(new, 5)
        raise InstallError("설치 파일을 푸는 중 문제가 생겼습니다. 디스크 공간이 모자라거나 백신이 막았을 수 있습니다.\n"
                           "이전 버전은 그대로 두었습니다.") from ex
    stop_program(target)  # 새 것이 준비된 다음에야 옛 것을 끈다
    had_old = target.exists()
    try:
        if had_old:
            _rename_retry(target, old)
        try:
            _rename_retry(new, target)
        except OSError:
            if had_old:  # 되돌린다
                _rename_retry(old, target)
            raise
    except OSError as ex:
        remove_tree(new, 5)
        raise InstallError("프로그램 폴더를 바꾸지 못했습니다 (다른 프로그램이 쓰고 있을 수 있습니다). "
                           "이전 버전은 그대로 두었습니다.") from ex
    try:
        register(target, autostart_on, desktop_on)
    except Exception as ex:
        # 등록이 안 됐으면 옛 설치로 돌아간다 (등록 항목은 같은 위치를 가리키므로, 폴더만 되돌리면 켜지는 상태가 된다)
        failed = target.with_name(APP + ".new")
        try:
            _rename_retry(target, failed)
            if had_old:
                _rename_retry(old, target)
            remove_tree(failed, 5)
        except OSError:
            pass
        if not had_old:  # 새로 까는 중이었다면 방금 쓴 등록(제거 목록·바로가기·자동 시작)도 걷어낸다. 없는 폴더를 가리키면 안 된다
            try:
                unregister()
            except Exception:
                pass
        raise InstallError("윈도우에 등록하지 못했습니다. 이전 버전이 있으면 그대로 두었습니다.") from ex
    if had_old:
        remove_tree(old, 10)  # 못 지워도 설치는 성공이다 (다음 설치·제거가 다시 지운다)
    return target


def launch(exe, *args):
    """설치한 프로그램을 따로 띄운다. 설치 파일(묶음 exe)의 실행 환경이 딸려 가지 않게 지우고 띄운다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    k32.SetDllDirectoryW(None)
    return subprocess.Popen([str(exe), *args], cwd=str(Path(exe).parent), env=env, close_fds=True,
                            creationflags=0x00000008 | 0x00000200)  # 부모와 떨어진 새 프로세스
