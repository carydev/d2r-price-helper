"""설치 파일을 실제로 돌려 보는 테스트: 설치 → 처음 실행 → 시세 스스로 받기 → 끄기 → 윈도우 시작 흉내 → 덮어 설치 → 제거.

만들어 둔 dist/D2RPriceHelper-Setup.exe 를 쓴다. 실제 설치와 섞이지 않게 D2R_PRICE_SANDBOX 로 돌린다
(폴더는 임시 폴더 안, 윈도우 등록 이름은 'D2RPriceHelper-test', 게임 창에 반응하지 않고 안내 창은 화면 밖에 뜬다).
파이썬이 없는 PC처럼 PATH·환경 변수에서 파이썬을 빼고 돌린다. 카오스큐브에 실제로 접속한다. 8~10분 걸린다.

사용:  python tools/overlay/tests/t_install.py [--quick] [--hangul]
       --quick: 시세 받기 한 바퀴를 기다리지 않는다 · --hangul: 설치 위치에 한글과 빈칸이 든 경우
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# --hangul: 사용자 이름이 한글이고 빈칸이 있는 PC처럼, 설치·자료 위치에 한글과 빈칸이 들게 한다
SANDBOX = Path(tempfile.mkdtemp(prefix="d2r 설치 테스트_" if "--hangul" in sys.argv else "d2r_install_"))
os.environ["D2R_PRICE_SANDBOX"] = str(SANDBOX)
sys.path.insert(0, str(ROOT / "tools"))
import apppaths  # noqa: E402
import winstall  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
SETUP = ROOT / "dist" / f"{apppaths.APP}-Setup.exe"
QUICK = "--quick" in sys.argv
HKCU = winreg.HKEY_CURRENT_USER
ENV = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
ENV["PATH"] = os.pathsep.join(p for p in ENV["PATH"].split(os.pathsep) if "python" not in p.lower())
PROGRAM, DATA = winstall.install_dir(), winstall.data_dir()
EXE = PROGRAM / f"{apppaths.APP}.exe"
LOG = DATA / "logs" / "overlay.log"
ok = True
u = ctypes.windll.user32
u.FindWindowW.restype = ctypes.c_void_p
u.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what, flush=True)


def reg(path, name=None):
    try:
        with winreg.OpenKey(HKCU, path) as key:
            return True if name is None else winreg.QueryValueEx(key, name)[0]
    except FileNotFoundError:
        return None


def procs():
    """설치 폴더의 exe 로 돌고 있는 프로세스 [(pid, 명령 줄)]."""
    cmd = ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new(); Get-CimInstance Win32_Process | "
           "Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($env:D2R_DIR, 'OrdinalIgnoreCase') } | "
           "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], env=dict(os.environ, D2R_DIR=str(PROGRAM)),
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    return [tuple(line.split("\t", 1)) for line in out.splitlines() if "\t" in line]


def wait(cond, seconds, step=0.5):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


def log():
    return LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""


def guide_window():
    return u.FindWindowW("TkTopLevel", winstall.SHOWN)


def setup(*args):
    t0 = time.time()
    code = subprocess.run([str(SETUP), "--silent", *args], env=ENV, cwd=str(SANDBOX)).returncode
    return code, time.time() - t0


try:
    if not SETUP.exists():
        sys.exit(f"설치 파일이 없습니다: {SETUP} (먼저 python tools/dev/build_exe.py)")
    print(f"설치 파일 {SETUP.stat().st_size / 1e6:.0f}MB · 테스트 폴더 {SANDBOX}", flush=True)

    # 1. 설치
    code, took = setup()
    check(f"설치가 끝났다 (종료 코드 {code}, {took:.0f}초)", code == 0)
    size = winstall.folder_size(PROGRAM) if PROGRAM.exists() else 0
    check(f"프로그램이 사용자 프로그램 폴더에 풀렸다 ({size / 1e6:.0f}MB)", EXE.exists() and (PROGRAM / "_internal").is_dir())
    check("제거 목록에 등록됐다 (이름·버전·아이콘·지우는 명령·크기)",
          reg(winstall.UNINSTALL_KEY, "DisplayName") == winstall.SHOWN
          and reg(winstall.UNINSTALL_KEY, "DisplayVersion") == apppaths.VERSION
          and reg(winstall.UNINSTALL_KEY, "DisplayIcon") == str(EXE)
          and reg(winstall.UNINSTALL_KEY, "UninstallString") == f'"{EXE}" --uninstall'
          and abs((reg(winstall.UNINSTALL_KEY, "EstimatedSize") or 0) * 1024 - size) < 2_000_000)
    menu, desk = winstall.shortcuts()
    check("시작 메뉴·바탕화면 바로가기가 생겼다", menu.exists() and desk.exists())
    check("윈도우 켤 때 같이 켜기가 등록됐다", winstall.autostart() and reg(winstall.RUN_KEY, apppaths.APP_ID) == f'"{EXE}" --autostart')

    # 2. 처음 실행 (설치가 끝나며 스스로 켠다)
    check("설치 뒤 프로그램이 켜졌다", wait(winstall.running, 40))
    check("처음 켠 것으로 기록했다 · 알림 영역 아이콘이 떴다",
          wait(lambda: "알림 영역 아이콘: 표시됨" in log() and ", 처음" in log(), 30))
    check("처음이라 안내 창이 떠 있다", wait(guide_window, 15))
    check("설정 파일과 초기 시세·수집 DB가 사용자 자료 폴더에 생겼다",
          (DATA / "settings.json").exists() and (DATA / "data" / "history.json").exists()
          and (DATA / "data" / "chaoscube.sqlite").stat().st_size > 5_000_000)
    cfg = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    check(f"기본 설정: 시세 자동 받기 켜짐, {cfg.get('auto_update_minutes')}분마다", cfg.get("auto_update") is True and cfg.get("auto_update_minutes") == 30)
    first = [p for p in procs()]
    check(f"돌고 있는 것은 본체 하나 ({len(first)}개)", len(first) == 1)
    # 설치된 프로그램 안에서 화면 판독 → 이름 찾기 → 시세 붙이기가 도는가 (저장해 둔 게임 화면 한 장으로)
    shot = ROOT / "data" / "corpus" / "20261128-223153"
    if shot.exists():
        res = subprocess.run([str(EXE), "--selftest", str(shot)], env=ENV, cwd=str(SANDBOX), timeout=180)
        told = (DATA / "selftest.txt").read_text(encoding="utf-8") if (DATA / "selftest.txt").exists() else ""
        check(f"설치판이 저장된 화면을 읽고 시세를 붙인다: {told.splitlines()[:2]}", res.returncode == 0 and "굴 룬" in told and "▶" in told)

    # 3. 시세를 스스로 받는다 (시세표를 2시간 전 것으로 만들어 '낡았다'고 보게 한다)
    prices = DATA / "data" / "history.json"  # 거래 자료 (예전 시세표 prices.json 대신)
    made0 = json.loads(prices.read_text(encoding="utf-8"))["generated"]
    old = time.time() - 7200
    os.utime(prices, (old, old))
    t0 = time.time()
    started = wait(lambda: any("--tool" in c for _, c in procs()), 120, 2)
    check(f"시세표가 낡으면 스스로 받기 시작한다 ({time.time() - t0:.0f}초 뒤, 받는 프로세스가 따로 돈다)", started)
    if not QUICK:
        done = wait(lambda: "시세 자동 갱신: 카오스큐브 최신 거래까지 반영" in log(), 600, 5)
        made1 = json.loads(prices.read_text(encoding="utf-8"))["generated"]
        check(f"한 바퀴를 마치고 시세표를 새로 만들었다 ({time.time() - t0:.0f}초, {made0} → {made1})", done and made1 != made0)
        os.utime(prices, (old, old))
        started = wait(lambda: any("--tool" in c for _, c in procs()), 120, 2)
        check("다시 낡게 하면 또 받기 시작한다", started)

    # 4. 끄기: 받는 도중에 끄면 받는 프로세스도 같이 멈춘다
    during = procs()
    t0 = time.time()
    gone = winstall.ask_quit(15)
    left = wait(lambda: not procs(), 10)
    check(f"끄기 신호를 받으면 꺼진다 ({time.time() - t0:.1f}초) · 받던 프로세스({len(during) - 1}개)도 같이 멈춘다",
          gone and left and len(during) >= 2)
    check("'끔'을 기록했다", "] 끔" in log())
    check("시세표는 멀쩡하다 (반쯤 쓰인 파일 없음)",
          json.loads(prices.read_text(encoding="utf-8")).get("generated") and not list((DATA / "data").glob("*.tmp")))

    # 5. 윈도우가 켜질 때처럼 (조용히)
    subprocess.Popen(reg(winstall.RUN_KEY, apppaths.APP_ID), env=ENV, cwd=str(SANDBOX))
    check("자동 시작 명령으로 켜진다", wait(winstall.running, 40))
    check("조용히 켜진다 (안내 창 없음, '윈도우 시작과 함께'로 기록)",
          wait(lambda: "윈도우 시작과 함께" in log(), 20) and not guide_window())
    again = subprocess.run(reg(winstall.RUN_KEY, apppaths.APP_ID), env=ENV, cwd=str(SANDBOX), timeout=60)
    check("이미 켜져 있으면 두 번째는 조용히 물러난다", again.returncode == 0 and len(procs()) == 1)

    # 6. 덮어 설치(새 버전): 켜져 있는 것을 끄고 바꾼 뒤 다시 켠다. 설정·자료는 그대로
    cfg["keep_captures"] = 31
    (DATA / "settings.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    pid_before = procs()[0][0]
    db_time = (DATA / "data" / "chaoscube.sqlite").stat().st_mtime
    code, took = setup("--no-desktop")
    check(f"덮어 설치가 끝났다 (종료 코드 {code}, {took:.0f}초)", code == 0)
    check("새로 켜졌다 (다른 프로세스)", wait(winstall.running, 40) and wait(lambda: len(procs()) == 1, 20)
          and procs()[0][0] != pid_before)
    check("설정과 받아 둔 자료는 그대로다", json.loads((DATA / "settings.json").read_text(encoding="utf-8")).get("keep_captures") == 31
          and (DATA / "data" / "chaoscube.sqlite").stat().st_mtime == db_time)
    check("처음이 아니므로 안내 창은 다시 뜨지 않는다", not guide_window())
    check("이번엔 바탕화면 바로가기를 빼라고 했으니 없어졌다 · 자동 시작은 그대로", not desk.exists() and winstall.autostart())

    # 7. 제거 (윈도우 설정 → 앱 → 제거 가 실행하는 명령 그대로, 묻는 창만 뺌)
    quiet = reg(winstall.UNINSTALL_KEY, "QuietUninstallString")
    post = winstall.desktop_dir() / "판매글_20261129-0000.txt"
    post.parent.mkdir(parents=True, exist_ok=True)
    post.write_text("내가 만든 판매글", encoding="utf-8")
    t0 = time.time()
    code = subprocess.run(quiet, env=ENV, cwd=str(SANDBOX), timeout=120).returncode
    check(f"제거 명령이 끝났다 (종료 코드 {code}, {time.time() - t0:.0f}초)", code == 0)
    check("켜져 있던 프로그램이 꺼졌다", wait(lambda: not winstall.running() and not procs(), 15))
    check("제거 목록·자동 시작 등록이 없어졌다",
          reg(winstall.UNINSTALL_KEY) is None and reg(winstall.RUN_KEY, apppaths.APP_ID) is None)
    check("바로가기가 없어졌다", not menu.exists() and not desk.exists())
    check("자료 폴더(설정·시세·수집 DB·기록·로그)가 없어졌다", wait(lambda: not DATA.exists(), 20))
    # 돌고 있던 자기 폴더는 지금 못 지우므로 다음 로그인 때 윈도우가 한 번 지운다 (RunOnce — 1차 O-12, 숨은 cmd 되풀이 대신)
    later = winstall.pending_removal() or ""
    check(f"프로그램 폴더는 다음 로그인 때 지우도록 예약했다: {later}",
          later.startswith("cmd.exe /d /c rmdir /s /q ") and os.path.expandvars(later).count(str(PROGRAM)) == 1
          and "ping" not in later)
    check("바탕화면의 판매글은 남아 있다", post.exists())
    left = [str(p.relative_to(SANDBOX)) for p in SANDBOX.rglob("*") if p.is_file()]
    check("테스트 폴더에는 판매글과 지워지기를 기다리는 프로그램 폴더만 남았다",
          all(x == str(post.relative_to(SANDBOX)) or Path(SANDBOX / x).is_relative_to(PROGRAM) for x in left))

    # 8. 설치 창에서 [설치] 단추를 누른 것처럼 (창은 화면 밖에 뜬다. 같은 설치기 코드를 소스로 돌린다)
    import tkinter
    sys.path.insert(0, str(ROOT / "tools" / "installer"))
    import setup_main
    if setup_main.PAYLOAD.exists():
        win = setup_main.Window(json.loads(setup_main.INFO.read_text(encoding="utf-8")))
        win.root.update()
        fresh = not win.upgrade and win.auto.get() and win.desk.get()
        win.go.invoke()
        shown, end = set(), time.time() + 180
        try:
            while time.time() < end:
                win.root.update()
                shown.add(win.status.cget("text").split("  ")[0])
                time.sleep(0.05)
        except tkinter.TclError:  # 설치가 끝나면 창이 스스로 닫힌다
            pass
        check("다음 로그인 전에 다시 설치하면 지우기 예약이 풀린다 (새로 깐 프로그램이 지워지지 않게)",
              winstall.pending_removal() is None)
        check(f"설치 창: (폴더가 남아 있어도) 처음 설치로 보고, 단추를 누르면 진행을 보여 주다 끝나면 닫힌다 {sorted(shown)}",
              fresh and "설치하는 중…" in shown and "설치가 끝났습니다. 프로그램을 켭니다…" in shown and time.time() < end)
        check("설치 창으로 설치해도 등록되고 프로그램이 켜진다 (처음이라 안내 창)",
              EXE.exists() and winstall.autostart() and menu.exists() and desk.exists()
              and wait(winstall.running, 40) and wait(guide_window, 20))
        code = subprocess.run(reg(winstall.UNINSTALL_KEY, "QuietUninstallString"), env=ENV, cwd=str(SANDBOX), timeout=120).returncode
        later = winstall.pending_removal()
        check("다시 제거하면 등록·자료가 없어지고 프로그램 폴더는 지우기 예약",
              code == 0 and wait(lambda: not DATA.exists() and not procs(), 60) and later
              and reg(winstall.UNINSTALL_KEY) is None and reg(winstall.RUN_KEY, apppaths.APP_ID) is None)
        # 다음 로그인 흉내: 윈도우는 RunOnce 값을 지운 뒤 명령을 돌린다
        winstall.cancel_removal()
        subprocess.run(later, env=ENV, cwd=str(SANDBOX), timeout=120,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        left = [str(p.relative_to(SANDBOX)) for p in SANDBOX.rglob("*") if p.is_file()]
        check(f"다음 로그인 때(흉내) 프로그램 폴더까지 지워져 판매글만 남는다: {left}",
              not PROGRAM.exists() and left == [str(post.relative_to(SANDBOX))])
finally:
    winstall.ask_quit(5)
    winstall.kill_under(SANDBOX)
    winstall.unregister()
    winstall.cancel_removal()  # 테스트가 남긴 다음 로그인 지우기 예약 (테스트 이름 -test-remove) 도 지운다
    shutil.rmtree(SANDBOX, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
