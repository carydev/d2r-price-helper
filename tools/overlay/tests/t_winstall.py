"""설치·등록·제거 부품 테스트 (설치 파일을 만들지 않고, 테스트용 이름·임시 폴더에서).

실제 설치와 섞이지 않게 D2R_PRICE_SANDBOX 로 돌린다: 폴더는 임시 폴더 안, 윈도우 등록 이름은 'D2RPriceHelper-test'.
- 등록: 제거 목록(레지스트리), 시작 메뉴·바탕화면 바로가기, 자동 시작
- 자동 시작 켜고 끄기 (작업 관리자에서 꺼 둔 기록까지)
- 켜져 있는 프로그램 끄기: 신호로, 안 되면 강제로
- 제거: 등록·자료·프로그램 폴더가 모두 없어지는가, 실행 중이라 못 지운 폴더가 나중에 지워지는가
- 엉뚱한 폴더는 지우지 않는가

사용:  python tools/overlay/tests/t_winstall.py      (틀리면 종료 코드 1)
"""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

SANDBOX = Path(tempfile.mkdtemp(prefix="d2r_sandbox_"))
os.environ["D2R_PRICE_SANDBOX"] = str(SANDBOX)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import apppaths  # noqa: E402
import winstall  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
ok = True
HKCU = winreg.HKEY_CURRENT_USER
PING = Path(os.environ["SystemRoot"]) / "System32" / "ping.exe"


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what)


def reg(path, name=None):
    """레지스트리 값(name 이 None 이면 키가 있는지)."""
    try:
        with winreg.OpenKey(HKCU, path) as key:
            return True if name is None else winreg.QueryValueEx(key, name)[0]
    except FileNotFoundError:
        return None


def read_lnk(path):
    """바로가기를 윈도우 셸로 다시 읽는다 → [대상, 인자, 시작 폴더, 아이콘]"""
    cmd = ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new(); "
           "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); "
           "$s.TargetPath; $s.Arguments; $s.WorkingDirectory; $s.IconLocation")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], env=dict(os.environ, LNK=str(path)),
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    return [line.strip() for line in out.splitlines()]


def fake_program():
    """설치된 프로그램 폴더 흉내: 그 안의 exe 로 오래 도는 프로세스를 띄울 수 있게 ping 을 복사해 둔다."""
    folder = winstall.install_dir()
    (folder / "_internal").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PING, folder / f"{apppaths.APP}.exe")
    (folder / "_internal" / "큰파일.bin").write_bytes(b"x" * 300_000)
    return folder


def spawn(folder):
    return subprocess.Popen([str(folder / f"{apppaths.APP}.exe"), "-n", "120", "127.0.0.1"],
                            stdout=subprocess.DEVNULL, creationflags=winstall.NO_WINDOW)


try:
    check(f"테스트용 이름·폴더를 쓴다 ({apppaths.APP_ID}, {winstall.install_dir().parent.parent.name})",
          apppaths.APP_ID.endswith("-test") and str(winstall.install_dir()).startswith(str(SANDBOX))
          and str(winstall.data_dir()).startswith(str(SANDBOX)))

    # 1. 등록
    folder = fake_program()
    winstall.register(folder, autostart_on=True, desktop_on=True)
    exe = folder / f"{apppaths.APP}.exe"
    check("제거 목록에 이름·버전·지우는 명령이 있다",
          reg(winstall.UNINSTALL_KEY, "DisplayName") == winstall.SHOWN
          and reg(winstall.UNINSTALL_KEY, "DisplayVersion") == apppaths.VERSION
          and reg(winstall.UNINSTALL_KEY, "UninstallString") == f'"{exe}" --uninstall'
          and reg(winstall.UNINSTALL_KEY, "QuietUninstallString") == f'"{exe}" --uninstall --quiet'
          and reg(winstall.UNINSTALL_KEY, "NoModify") == 1 and reg(winstall.UNINSTALL_KEY, "EstimatedSize") >= 290)
    menu, desk = winstall.shortcuts()
    got = read_lnk(menu)
    check(f"시작 메뉴 바로가기가 프로그램을 가리킨다 ({menu.name})",
          menu.exists() and len(got) >= 4 and got[0].lower() == str(exe).lower() and got[1] == ""
          and got[2].lower() == str(folder).lower() and got[3].lower().startswith(str(exe).lower()))
    check("바탕화면 바로가기도 있다", desk.exists() and read_lnk(desk)[0].lower() == str(exe).lower())
    check("자동 시작이 켜져 있다 (조용히 켜는 표시가 붙은 명령)",
          winstall.autostart() and reg(winstall.RUN_KEY, apppaths.APP_ID) == f'"{exe}" --autostart')

    # 2. 자동 시작 켜고 끄기
    check("끄면 값이 없어진다", winstall.autostart(False) is False and reg(winstall.RUN_KEY, apppaths.APP_ID) is None)
    check("켜면 다시 생긴다", winstall.autostart(True) is True and "--autostart" in reg(winstall.RUN_KEY, apppaths.APP_ID))
    with winreg.CreateKey(HKCU, winstall.APPROVED_KEY) as key:  # 작업 관리자에서 '사용 안 함'으로 바꾼 것처럼
        winreg.SetValueEx(key, apppaths.APP_ID, 0, winreg.REG_BINARY, bytes([3] + [0] * 11))
    check("작업 관리자에서 꺼 둔 것은 '꺼짐'으로 본다", winstall.autostart() is False)
    check("여기서 다시 켜면 그 기록을 지우고 켠다",
          winstall.autostart(True) is True and reg(winstall.APPROVED_KEY, apppaths.APP_ID) is None)
    winstall.register(folder, autostart_on=False, desktop_on=False)
    check("다시 설치하며 둘 다 끄면: 자동 시작 꺼짐, 바탕화면 바로가기 없음, 시작 메뉴는 그대로",
          not winstall.autostart() and not desk.exists() and menu.exists())
    winstall.register(folder, autostart_on=True, desktop_on=True)

    # 3. 켜져 있는 프로그램 끄기
    check("꺼져 있을 때: 켜져 있지 않다고 본다, 끄기 부탁도 바로 끝난다", not winstall.running() and winstall.ask_quit(1))
    mutex = winstall.k32.CreateMutexW(None, False, winstall.MUTEX)
    event = winstall.k32.CreateEventW(None, True, False, winstall.QUIT_EVENT)
    t0 = time.time()
    check("켜져 있는 표식이 있으면 켜져 있다고 본다", winstall.running())
    check("끄기 부탁을 보내면 신호가 켜진다 (받는 쪽이 안 끝내면 기다리다 False)",
          winstall.ask_quit(1.0) is False and winstall.k32.WaitForSingleObject(event, 0) == 0 and time.time() - t0 < 3)
    winstall.k32.CloseHandle(mutex)
    winstall.k32.CloseHandle(event)
    p1, p2 = spawn(folder), spawn(folder)
    time.sleep(0.5)
    other = subprocess.Popen([str(PING), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=winstall.NO_WINDOW)
    n = winstall.kill_under(folder)
    check(f"프로그램 폴더에서 도는 프로세스만 끝낸다 (끝낸 것 {n}개, 다른 폴더의 같은 프로그램은 그대로)",
          n == 2 and p1.poll() is not None and p2.poll() is not None and other.poll() is None)
    other.kill()

    # 4. 엉뚱한 폴더는 지우지 않는다
    wrong = SANDBOX / "남의폴더" / apppaths.APP
    wrong.mkdir(parents=True)
    for bad in (wrong, SANDBOX, winstall.install_dir().parent, Path(os.environ["SystemRoot"])):
        try:
            winstall.remove_tree(bad)
            refused = False
        except RuntimeError:
            refused = True
        check(f"지우기를 거절한다: …/{bad.parent.name}/{bad.name}", refused and bad.exists())
    try:
        winstall.remove_later([wrong])
        refused = False
    except RuntimeError:
        refused = True
    check("나중에 지우기도 거절한다", refused)

    # 5. 실행 중이라 지금 못 지우는 폴더는 프로세스가 끝난 뒤에 지워진다
    p = spawn(folder)
    time.sleep(0.5)
    check("실행 중인 exe 가 있으면 폴더가 바로는 안 지워진다", winstall.remove_tree(folder, 1.0) is False and exe.exists())
    winstall.remove_later([folder])
    time.sleep(2.5)
    still = folder.exists()
    p.kill()
    t0 = time.time()
    while folder.exists() and time.time() - t0 < 15:
        time.sleep(0.3)
    check(f"프로세스가 끝나자 지워진다 (끝나기 전엔 남아 있음: {still}, 끝난 뒤 {time.time() - t0:.1f}초)",
          still and not folder.exists())

    # 6. 제거: 켜져 있는 것을 끄고, 등록·자료·프로그램을 모두 지운다
    folder = fake_program()
    winstall.register(folder, autostart_on=True, desktop_on=True)
    data = winstall.data_dir()
    (data / "data" / "captures" / "20261129-000000").mkdir(parents=True)
    (data / "settings.json").write_text("{}", encoding="utf-8")
    (data / "data" / "chaoscube.sqlite").write_bytes(b"x" * 100_000)
    (data / "logs").mkdir()
    (data / "logs" / "overlay.log").write_text("기록", encoding="utf-8")
    post = winstall.desktop_dir() / "판매글_20261129-0000.txt"
    post.write_text("내가 만든 판매글", encoding="utf-8")
    running = spawn(folder)
    time.sleep(0.5)
    code = winstall.uninstall(quiet=True)
    time.sleep(0.5)
    check("제거가 끝났다고 알린다 · 돌던 프로세스를 끝냈다", code == 0 and running.poll() is not None)
    check("제거 목록·자동 시작 등록이 없어졌다",
          reg(winstall.UNINSTALL_KEY) is None and reg(winstall.RUN_KEY, apppaths.APP_ID) is None
          and reg(winstall.APPROVED_KEY, apppaths.APP_ID) is None)
    check("바로가기 두 개가 없어졌다", not menu.exists() and not desk.exists())
    check("자료 폴더(설정·시세·기록·로그)가 없어졌다", not data.exists())
    check("프로그램 폴더가 없어졌다", not folder.exists())
    check("바탕화면의 판매글은 남아 있다", post.read_text(encoding="utf-8") == "내가 만든 판매글")
    check("한 번 더 제거해도 탈이 없다", winstall.uninstall(quiet=True) == 0)

    # 7. 설치: 옆 폴더에 풀어 바꾼다. 어디서 실패하든 옛 설치가 그대로 남는다
    import tarfile

    def make_payload(name, marker, with_exe=True, cut=False):
        path = SANDBOX / name
        with tarfile.open(path, "w:xz") as tar:
            if with_exe:
                tar.add(PING, arcname=f"{apppaths.APP}.exe")
            note = SANDBOX / f"{marker}.txt"
            note.write_text(marker, encoding="utf-8")
            tar.add(note, arcname="_internal/marker.txt")
            blob = SANDBOX / "blob.bin"
            blob.write_bytes(os.urandom(400_000))  # 압축이 안 되는 내용 (잘랐을 때 확실히 모자라게)
            tar.add(blob, arcname="_internal/blob.bin")
        if cut:
            path.write_bytes(path.read_bytes()[:-20_000])
        return path

    def marker():
        f = winstall.install_dir() / "_internal" / "marker.txt"
        return f.read_text(encoding="utf-8") if f.exists() else None

    def leftovers():
        base = winstall.install_dir().parent
        return sorted(q.name for q in base.iterdir() if q.name != apppaths.APP)

    target = winstall.install(make_payload("v1.tar.xz", "v1"), True, True)
    check("처음 설치: 풀리고 등록된다, 옆 폴더는 남지 않는다",
          marker() == "v1" and reg(winstall.UNINSTALL_KEY, "DisplayName") == winstall.SHOWN and not leftovers())
    winstall.install(make_payload("v2.tar.xz", "v2"), True, True)
    check("덮어 설치: 새 것으로 바뀌고 옛 폴더·옆 폴더가 남지 않는다", marker() == "v2" and not leftovers())

    calls = []
    real_register = winstall.register
    winstall.register = lambda *a, **k: calls.append(a) or real_register(*a, **k)
    for what, payload in (("잘린 설치 파일", make_payload("cut.tar.xz", "v3", cut=True)),
                          ("프로그램 파일이 없는 설치 파일", make_payload("noexe.tar.xz", "v3", with_exe=False))):
        try:
            winstall.install(payload, True, True)
            err = None
        except winstall.InstallError as ex:
            err = str(ex)
        check(f"{what}: 한국어 이유로 실패, 옛 설치(v2)가 그대로, 등록은 안 건드림, 옆 폴더 없음",
              err and "설치" in err and marker() == "v2" and not leftovers() and not calls)

    def broken_register(*a, **k):
        real_register(*a, **k)
        raise OSError("등록 실패 흉내")
    winstall.register = broken_register
    try:
        winstall.install(make_payload("v3.tar.xz", "v3"), True, True)
        err = None
    except winstall.InstallError as ex:
        err = str(ex)
    winstall.register = real_register
    check("등록이 실패하면 옛 설치(v2)로 되돌린다", err and marker() == "v2" and not leftovers()
          and (winstall.install_dir() / f"{apppaths.APP}.exe").exists())

    winstall.uninstall(quiet=True)  # 처음 까는 중에 등록이 실패하는 경우
    winstall.register = broken_register
    try:
        winstall.install(make_payload("f1.tar.xz", "f1"), True, True)
        err = None
    except winstall.InstallError as ex:
        err = str(ex)
    winstall.register = real_register
    check("처음 설치 중 등록이 실패하면: 폴더·제거 목록·자동 시작·바로가기가 모두 남지 않는다",
          err and not winstall.install_dir().exists() and not leftovers() and reg(winstall.UNINSTALL_KEY) is None
          and reg(winstall.RUN_KEY, apppaths.APP_ID) is None and not winstall.shortcuts()[0].exists())
    winstall.install(make_payload("v2b.tar.xz", "v2"), True, True)  # 아래 테스트을 위해 다시 설치

    (winstall.install_dir().parent / f"{apppaths.APP}.new").mkdir()  # 지난 설치가 남긴 흔적
    winstall.install(make_payload("v4.tar.xz", "v4"), True, True)
    check("지난 설치의 흔적이 있어도 설치된다", marker() == "v4" and not leftovers())
    leftover = winstall.install_dir().parent / f"{apppaths.APP}.old"
    leftover.mkdir()
    check("제거는 설치 중 남은 .old 도 지운다 · 제거 목록은 파일이 지워진 뒤 지운다",
          winstall.uninstall(quiet=True) == 0 and not leftover.exists() and not winstall.install_dir().exists()
          and reg(winstall.UNINSTALL_KEY) is None)
finally:
    for path, name in ((winstall.RUN_KEY, apppaths.APP_ID), (winstall.APPROVED_KEY, apppaths.APP_ID)):
        try:
            with winreg.OpenKey(HKCU, path, 0, winreg.KEY_WRITE) as key:
                winreg.DeleteValue(key, name)
        except OSError:
            pass
    try:
        winreg.DeleteKey(HKCU, winstall.UNINSTALL_KEY)
    except OSError:
        pass
    winstall.kill_under(SANDBOX)  # 테스트이 도중에 멈췄어도 테스트용 프로세스가 남지 않게
    shutil.rmtree(SANDBOX, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
