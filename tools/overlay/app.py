"""D2R 시세 도우미 (화면 위에 뜨는 보조 프로그램).

실행:  python tools/overlay/app.py   (배포판은 exe)
사용:  게임에서 아이템에 마우스를 올리고 단축키 (settings.json 의 hotkeys)
       기본: Alt+Q 시세 확인 · Alt+A 판매 목록에 담기 · Alt+S 방금 담은 것 빼기 · Alt+D 바탕화면에 판매글 txt
       → 툴팁을 읽어 거래 자료(data/history.json)·옵션 범위표(item-stats.json)와 맞춰 보고,
         작은 창에 4가지 분류(싸고/비싸고 · 잘 팔림/잘 안 팔림), 옵션 수치 등급, 실제 낙찰 내역을 보여준다.
게임 파일·메모리는 건드리지 않는다. 화면만 읽는다. 게임 폴더·모드 폴더도 읽지 않는다(모드 유무와 상관없이 동작).
게임 그래픽 설정의 창 모드가 '창 모드' 또는 '전체 화면 (창 모드)'여야 창이 위에 보인다 (게임 문자열 Windowed·FullscreenWindowed 그대로).
"""
import ctypes
import ctypes.wintypes as wt
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apppaths  # noqa: E402
try:
    import ocr  # noqa: E402  (DPI 설정이 Tk보다 먼저 되도록 먼저 import)
    import tooltip  # noqa: E402
    import rec  # noqa: E402  (PP-OCR 줄 읽기 — onnxruntime·모델이 없으면 rec.engines() 가 {} 라 Windows OCR 만 쓴다)
    from PIL import Image  # noqa: E402
    import uistyle as ui  # noqa: E402  (색·글자 크기·아이콘은 여기서 정한다)
    import winstall  # noqa: E402
except Exception as _ex:  # 창 없는 프로그램은 여기서 죽으면 아무 말 없이 사라진다
    apppaths.fatal("프로그램 부품을 불러오지 못해 시작할 수 없습니다.\n"
                   "백신이 파일을 막았거나 설치가 손상됐을 수 있습니다. 설치 파일로 다시 설치해 주세요.", _ex)
    sys.exit(1)

ROOT = apppaths.HOME
CFG = apppaths.settings()
CAPTURES = apppaths.DATA / "captures"  # 실행 중 남기는 판독 기록 (개수 제한: prune)
CORPUS = apppaths.DATA / "corpus"      # 개발용 판독 테스트 자료(정답표가 붙은 저장 캡처). 프로그램은 건드리지 않는다
MOD_NOREPEAT = 0x4000
# 설치 테스트 중(SANDBOX)에는 실제 게임 창에 반응하지 않는다 — 쓰고 있는 프로그램과 단축키를 다투지 않게
GAME_TITLE = "Diablo II: Resurrected" if not apppaths.SANDBOX else "(테스트용 — 게임 창 없음)"
AUTOSTARTED = "--autostart" in sys.argv  # 윈도우가 켜지며 같이 켜진 경우: 안내 창 없이 조용히 켠다
FIRST_RUN = False  # 처음 켠 것인가 (main 이 정한다)
# 단축키는 settings.json 의 hotkeys 에서 온다. {번호: (이벤트 이름, 조합 비트, 글쇠 코드, 표시 이름)}
try:
    KEYS = apppaths.hotkeys()
except Exception as _ex:  # 설정이 뜻밖의 모양이어도 말없이 죽지 않는다
    apppaths.fatal("설정 파일(settings.json)의 단축키를 처리하지 못해 시작할 수 없습니다.\n"
                   "설정 파일을 지우면 기본 설정으로 다시 만들어집니다.", _ex)
    sys.exit(1)
HOTKEYS = {i: (event, *KEYS[kind]) for i, (kind, event) in enumerate(
    (("price", "hotkey"), ("sell_add", "sell_add"), ("sell_undo", "sell_undo"), ("sell_write", "sell_write")), 1)}
HOTKEY_NAME = KEYS["price"][2]
KEY_WORD = {"price": "시세 보기", "sell_add": "판매 목록에 담기", "sell_undo": "방금 담은 것 빼기",
            "sell_write": "판매글 만들기"}  # 설정 파일의 단축키 이름 → 사용자에게 보일 말
WM_TIMER = 0x0113
TRAY = None  # 알림 영역 아이콘 (hotkey_thread 가 만든다)
SCAN_STUCK_SEC = 60  # 판독이 이만큼 지나도 안 끝나면 멈춘 것으로 본다 (보통 2~3초, 옵션을 다시 읽어도 10초 안)
READ_FAIL = "읽는 중 문제가 생겼습니다 · 기록에 남겼습니다 (아이콘 메뉴의 '기록 폴더 열기' 안 logs)"  # 예외가 났을 때 화면에는 이 말만 보인다 (자세한 것은 로그)
REFRESH = {"fails": 0, "why": "", "minutes": 0}  # 시세 자동 받기가 연달아 실패한 상태 (알림 영역 아이콘에 보인다)
RETRY_FIRST, RETRY_MAX = 10, 180  # 시세 받기에 실패하면 다시 시도하기까지 기다리는 분: 10 → 20 → 40 … 최대 180
RETRY_QUICK = 2  # 첫 실패(막힌 것이 아닐 때)만 이만큼 뒤에 한 번 빨리 다시 — 부팅·절전 직후 인터넷이 늦게 붙는 경우
WM_HOTKEY = 0x0312
SHOW_SEC = 15
HANGUL = re.compile(r"[가-힣]")
NOT_FOUND = "툴팁을 찾지 못했습니다."

events = queue.Queue()
match_lock = threading.Lock()
GREEN, ORANGE, RED, BLUE = ui.GOOD, ui.WARN, ui.BAD, ui.INFO  # 판정 줄 색: 좋음 · 애매함 · 나쁨 · 진행 중


def game_focused(u):
    """지금 앞에 나와 있는 창이 게임(또는 이 프로그램의 창)인가. 알 수 없으면 None."""
    fg = u.GetForegroundWindow()
    if not fg:
        return None
    game = u.FindWindowW(None, GAME_TITLE)
    if not game:
        return False
    if fg == game:
        return True
    pid = wt.DWORD()
    u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
    return pid.value == os.getpid()  # 팝업을 눌러 고정·펼치는 동안에도 단축키는 살아 있어야 한다


def intro():
    """켤 때 잠깐 보여 주는 짧은 안내 (처음 켰을 때는 이것 대신 안내 창 Guide 를 띄운다)."""
    k = {kind: v[2] for kind, v in KEYS.items()}
    only = "게임 창이 앞에 있을 때만 단축키가 동작합니다 · " if CFG.get("hotkeys_only_in_game", True) else ""
    every = apppaths.auto_update_minutes()
    fetch = f"{every:g}분마다 카오스큐브 시세를 받아옵니다 · " if every else ""
    return (f"D2R 시세 도우미 실행 중\n아이템에 마우스를 올리고 {k['price']} → 시세 확인\n"
            f"판매글: {k['sell_add']} 담기 · {k['sell_undo']} 방금 담은 것 빼기 · {k['sell_write']} 바탕화면에 글 만들기\n"
            f"({only}{fetch}끄기·설정: 작업 표시줄 오른쪽 아래 아이콘)")


def age_text(minutes):
    """'몇 분 전' 같은 말. 자료가 없으면 None."""
    if minutes > 1e8:
        return None
    if minutes < 1:
        return "방금"
    if minutes < 90:
        return f"{minutes:.0f}분 전"
    if minutes < 48 * 60:
        return f"{minutes / 60:.0f}시간 전"
    return f"{minutes / 1440:.0f}일 전"


def guide_lines(first):
    """안내 창에 쓸 줄들 [(종류, 글)]. 지금 설정·상태를 그대로 반영한다.
    종류: title 제목 · head 구역 제목 · good/bad/off 상태 한 줄(체크·가위표·줄 표식을 그려 붙인다) ·
          key '단축키<탭>하는 일' · line 보통 글 · item 목록 한 줄(점 표식) · dim 흐린 덧붙임 ·
          more 여기서부터는 '자세히'를 눌러야 보인다 (글은 단추 이름)."""
    k = {kind: v[2] for kind, v in KEYS.items()}
    every = apppaths.auto_update_minutes()
    installed = winstall.is_installed_copy()
    out = [("title", f"{apppaths.TITLE}가 켜졌습니다" if first else f"{apppaths.TITLE} 사용 안내"),
           ("head", f"준비 상태 · 버전 {apppaths.VERSION}")]
    if ocr.available():
        out.append(("good", "화면 글자 읽기(한국어) 사용 가능"))
        # 보조 판독(PP-OCR)은 없어도 돌지만 흐린 글자를 덜 읽는다. 백신이 onnxruntime 파일만 지우면 조용히 꺼진다 (2차 리뷰 설치 #11)
        if pp_ocr_on():
            out.append(("good", "보조 글자 읽기(PP-OCR) 켜짐"))
        else:
            out.append(("off", "보조 글자 읽기(PP-OCR) 꺼짐 · 흐린 글자를 덜 읽습니다\n"
                               "백신이 프로그램 파일 일부를 지웠을 수 있습니다. 설치 파일로 다시 설치해 보세요"))
    else:
        out.append(("bad", "이 윈도우에 한국어 글자 판독 기능이 없어 아이템을 읽을 수 없습니다\n"
                           "설치: " + ocr.OCR_HELP))
    if apppaths.update_required:
        out.append(("bad", "이 버전은 더 쓸 수 없습니다. 새 버전을 받아 주세요" + (f"\n{apppaths.update_message}"
                                                                    if apppaths.update_message else "")))
    prices = apppaths.DATA / "history.json"
    if prices.exists():
        made = time.strftime("%m월 %d일 %H:%M", time.localtime(prices.stat().st_mtime))
        out.append(("good", f"거래 자료: {made} 기준" + (f" · {every:g}분마다 스스로 갱신" if every else " · 자동 갱신 꺼짐")))
    else:
        out.append(("bad", "거래 자료가 아직 없습니다" + (" · 곧 받아옵니다" if every else "")))
    if winstall.autostart():
        out.append(("good", "윈도우를 켜면 같이 켜집니다"))
    else:
        out.append(("off", "윈도우를 켤 때 같이 켜지지 않습니다 (아이콘 메뉴에서 켤 수 있음)"))
    only = "단축키는 게임 창이 앞에 있을 때만 동작합니다 · " if CFG.get("hotkeys_only_in_game", True) else ""
    out += [("head", "쓰는 법"),
            ("key", f"{k['price']}\t아이템에 마우스를 올리고 누르면 시세가 뜹니다"),
            ("key", f"{k['sell_add']}\t팔 물건을 판매 목록에 담기"),
            ("key", f"{k['sell_undo']}\t방금 담은 것 빼기"),
            ("key", f"{k['sell_write']}\t담은 것으로 판매글 만들기 (바탕화면에 txt 파일 · 가격 칸은 비워 둡니다)"),
            ("dim", f"시세 창은 {SHOW_SEC}초 뒤 사라집니다. 마우스를 올려 두면 그대로 있고, '고정'을 누르면 닫을 때까지 떠 있습니다"),
            ("dim", only + "게임은 한국어, 그래픽 설정의 창 모드가 '창 모드' 또는 '전체 화면 (창 모드)'여야 합니다 ('전체 화면'이면 시세 창이 가려집니다)")]
    if every:
        out.append(("dim", f"켜져 있는 동안 {every:g}분마다 카오스큐브에서 최신 거래를 받습니다 (아이콘 메뉴에서 끌 수 있음)"))
    else:
        out.append(("dim", "시세 자동 받기가 꺼져 있습니다 (아이콘 메뉴에서 켤 수 있음 · 판매글을 만들 때는 그때 한 번 받습니다)"))
    # 첫 안내는 쓰는 법·끄는 법까지만 보이고, 나머지(뒤에서 하는 일·저장하는 것·출처·분류 기준·고지)는 '자세히'로 접는다
    # (2차 리뷰 안내 #19 — 설치 창에서 같은 고지를 이미 보여 준다)
    out += stop_lines(installed)
    out += [("more", "자세히 보기 (뒤에서 하는 일 · 저장하는 것 · 출처 · 분류 기준)"),
            ("head", "뒤에서 하는 일")]
    if every:
        out.append(("line", f"켜져 있는 동안 {every:g}분마다 카오스큐브에서 최신 거래를 받아 시세를 다시 계산합니다"))
    else:
        out.append(("line", "시세 자동 받기가 꺼져 있습니다 (아이콘 메뉴에서 켤 수 있음 · 판매글을 만들 때는 그때 한 번 받습니다)"))
    mode, keep = CFG.get("captures", "tooltip"), keep_count("keep_failed_screens", 10)
    if mode == "off":
        saved = "판독 기록(화면)은 저장하지 않습니다"
    else:
        saved = ((f"누를 때마다 전체 화면을 최근 {keep_count('keep_captures', 30)}장까지" if mode == "full" else
                  f"읽지 못했을 때는 전체 화면(채팅 등이 보일 수 있음)을 최근 {keep}장까지")
                 + " 이 PC에만 저장합니다 (어디로도 보내지 않습니다)\n"
                   "끄려면 settings.json 의 \"captures\" 를 \"off\" 로 바꾸세요")
    out += [("head", "알아 두세요"),
            ("item", "화면은 단축키를 누를 때만 읽습니다. 게임 파일·메모리·입력은 건드리지 않습니다"),
            ("item", saved),
            ("item", f"시세: 카오스큐브({apppaths.SOURCE_SITE}) '래더 소프트코어 경매' 낙찰가 "
                     "(스탠다드·하드코어와는 다를 수 있음)"),
            ("dim", "카오스큐브는 국내 D2R 아이템 거래 사이트이고, 값에 붙는 CP 는 그 사이트의 거래 단위입니다"),
            ("dim", "분류 기준: 싸다/비싸다 = 가장 최근 낙찰 20건의 가운데 값이 999 CP 이하/초과 · "
                    "잘 팔림 = 최근 14일 낙찰 20건 이상, 또는 5건 이상이면서 올라온 판매 글의 40% 이상이 팔림"),
            ("item", "블리자드 공식 프로그램이 아닙니다 · 계정 제재 여부를 장담할 수 없습니다 · 사용 책임은 사용자에게 있습니다"),
            ("item", f"잘못 읽음·오류 신고: {apppaths.ISSUES.replace('https://', '')} "
                     "(아이콘 메뉴 → '신고용 기록 모으기'로 만든 파일을 붙여 주세요)")]
    if apppaths.FROZEN:
        out.append(("dim", "함께 들어 있는 오픈소스 부품의 라이선스: 프로그램 폴더의 THIRD_PARTY_NOTICES.txt"))
    return out


def stop_lines(installed):
    """안내 창의 '끄기 · 멈추기 · 지우기' 구역 (접지 않는 쪽)."""
    out = [("head", "끄기 · 멈추기" + (" · 지우기" if installed else "")),
           ("line", "작업 표시줄 오른쪽 아래(시계 옆)의 금색 '시' 아이콘을 우클릭하세요"),
           ("dim", "아이콘이 안 보이면 그 옆의 ∧ 를 누르면 나옵니다"),
           ("item", "끄기: 프로그램과 시세 받기가 모두 멈춥니다"
                    + ("" if not winstall.autostart() else " (윈도우를 다시 켜면 같이 켜기 설정에 따라 또 켜집니다)")
                    + (f" (다시 켜기: 시작 메뉴 → {apppaths.TITLE})" if installed else "")),
           ("item", "시세 자동 받기 / 윈도우 켤 때 같이 켜기: 각각 따로 켜고 끌 수 있습니다")]
    if installed:
        out.append(("item", f"프로그램 지우기: 그 메뉴에서, 또는 윈도우 설정 → 앱 → {apppaths.TITLE} → 제거 "
                            "(Windows 10 은 설정 → 앱 → 앱 및 기능)"))
    return out


def keep_count(key, default):
    """남길 기록 개수 설정. 숫자가 아니면 기본값 (설정 검사를 거쳤어도 한 번 더 막는다)."""
    try:
        return max(int(CFG.get(key, default)), 1)
    except (TypeError, ValueError):
        return default


def tray_menu():
    """알림 영역 아이콘을 눌렀을 때의 메뉴. 맨 위 줄은 지금 상태(누를 수 없음)."""
    import sell
    age = age_text(sell.data_age_min())
    status = "시세 받는 중…" if sell.busy() else f"거래 자료: {age} 갱신" if age else "거래 자료 없음"
    if REFRESH["fails"]:
        status = f"시세 받기 실패 · {REFRESH['minutes']}분 뒤 다시 ({REFRESH['why']})"
    try:
        minutes = float(CFG.get("auto_update_minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    items = [(0, status, False), (0, f"{apppaths.TITLE} {apppaths.VERSION}", False)]
    if apppaths.update_required:
        items.append((0, "이 버전은 더 쓸 수 없습니다 · 새 버전을 받아 주세요", False))
    if not pp_ocr_on():
        items.append((0, "보조 글자 읽기(PP-OCR) 꺼짐 · 설치 파일로 다시 설치해 보세요", False))
    items += [None,
             (1, "사용 안내 보기", False),
             (5, f"시세 자동 받기 ({minutes or 30:g}분마다)", bool(apppaths.auto_update_minutes())),
             (4, "윈도우 켤 때 같이 켜기", winstall.autostart()),
             None,
             (2, "설정 파일 열기 (단축키 바꾸기)", False),
             (3, "기록 폴더 열기", False),
             (6, "신고용 기록 모으기 (잘못 읽었을 때)", False),
             None]
    if winstall.is_installed_copy():
        items.append((8, "프로그램 지우기 (제거)…", False))
    # 끄기는 이번 한 번만이다: '윈도우 켤 때 같이 켜기'가 켜져 있으면 다음 부팅 때 다시 켜진다
    return items + [(9, "끄기 (시세 받기도 멈춤" + (" · 윈도우를 켜면 다시 켜짐)" if winstall.autostart() else ")"), False)]


def _scrub(text):
    """신고 묶음에 넣을 글에서 이 PC 사용자 이름과 남의 배틀태그를 가린다 (공개 이슈에 붙이는 파일이다)."""
    for key in ("USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        v = os.environ.get(key)
        if v:
            text = text.replace(v, f"%{key}%").replace(v.replace("\\", "/"), f"%{key}%")
    user = os.environ.get("USERNAME")
    if user and len(user) >= 3:
        text = text.replace(user, "<사용자>")
    return apppaths.mask_ids(text)


def report_bundle(dest=None, captures=10):
    """'신고용 기록 모으기' (H-04): 최근 로그·최근 판독 기록(툴팁 글·툴팁 그림)·버전·설정을 zip 하나로.
    전체 화면 캡처(screen.png)는 넣지 않는다 (채팅·다른 창이 보일 수 있다). → 만든 파일"""
    import platform
    import zipfile
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = Path(dest) if dest else None
    if dest is None:
        import sell
        dest = sell.desktop()
    path = dest / f"D2R시세도우미_신고_{stamp}.zip"
    try:
        zf = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
    except OSError:  # 바탕화면에 못 쓰는 PC → 자료 폴더에
        path = apppaths.DATA / path.name
        zf = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
    with zf:
        info = [f"버전 {apppaths.VERSION}", f"윈도우 {platform.version()} ({platform.release()})",
                f"화면 {ctypes.windll.user32.GetSystemMetrics(0)}x{ctypes.windll.user32.GetSystemMetrics(1)}",
                f"PP-OCR {'켜짐' if pp_ocr_on() else '꺼짐'} · 한국어 글자 판독 {'있음' if ocr.available() else '없음'}",
                f"설치판 {'예' if winstall.is_installed_copy() else '아니오'} · 배율 인식 {ocr.DPI_MODE}"]
        zf.writestr("정보.txt", "\n".join(info) + "\n")
        try:
            zf.writestr("settings.json", _scrub(apppaths.SETTINGS.read_text(encoding="utf-8")))
        except OSError:
            pass
        for log in sorted(apppaths.LOGS.glob("*.log")):
            try:
                raw = log.read_bytes()[-300_000:]  # 끝부분만 (최근 일)
                zf.writestr(f"logs/{log.name}", _scrub(raw.decode("utf-8", "replace")))
            except OSError:
                pass
        dirs = sorted((d for d in CAPTURES.iterdir() if d.is_dir() and STAMP.match(d.name)), reverse=True) \
            if CAPTURES.is_dir() else []
        for d in dirs[:captures]:
            for name in ("ocr.txt", "cursor.txt", "tooltip.png"):  # screen.png(전체 화면)는 넣지 않는다
                f = d / name
                if not f.exists():
                    continue
                try:
                    if f.suffix == ".png":
                        zf.write(f, f"captures/{d.name}/{name}")
                    else:
                        zf.writestr(f"captures/{d.name}/{name}", _scrub(f.read_text(encoding="utf-8", errors="replace")))
                except OSError:
                    pass
    return path


def open_path(path):
    """파일·폴더를 연다. .json 을 열 프로그램이 정해지지 않은 PC 에서는 메모장으로, 그래도 안 되면 위치를 알린다."""
    try:
        os.startfile(str(path))
        return
    except OSError as ex:
        apppaths.log(f"열기 실패 ({path}): {ex}")
    try:
        subprocess.Popen(["notepad.exe" if Path(path).is_file() else "explorer.exe", str(path)], close_fds=True)
    except OSError:
        events.put(("error", f"열지 못했습니다. 직접 열어 주세요:\n{path}"))


def tray_pick(cmd):
    """아이콘 메뉴를 고르면. 창 처리 함수 안에서 불리므로 오류가 나면 말없이 묻힌다 → 여기서 잡아 알린다."""
    try:
        _tray_pick(cmd)
    except Exception as ex:
        apppaths.log_exc(f"아이콘 메뉴 {cmd} 처리 오류")
        events.put(("error", f"메뉴를 처리하지 못했습니다: {type(ex).__name__}\n(기록 폴더의 logs 에 자세히 남겼습니다)"))


def _tray_pick(cmd):
    if cmd == 1:
        events.put(("guide", None))
    elif cmd == 2:
        open_path(apppaths.SETTINGS)
    elif cmd == 3:
        open_path(apppaths.HOME)
    elif cmd == 4:
        on = winstall.autostart(not winstall.autostart())
        events.put(("info", "이제 윈도우를 켜면 같이 켜집니다." if on else
                    "이제 윈도우를 켜도 같이 켜지지 않습니다.\n"
                    "지금은 그대로 켜져 있고, 다음에 윈도우를 켠 뒤에는 시작 메뉴에서 직접 켜야 합니다"))
    elif cmd == 5:
        import sell
        if apppaths.auto_update_minutes():
            apppaths.save_setting("auto_update", False)
            sell.stop()
            events.put(("info", "시세 자동 받기를 껐습니다.\n지금 가진 거래 자료로 계속 보여 주고, 새 거래는 받지 않습니다.\n"
                                "(판매글을 만들 때만 그때 한 번 받습니다)"))
        else:
            try:
                positive = float(CFG.get("auto_update_minutes") or 0) > 0
            except (TypeError, ValueError):
                positive = False
            if not positive:
                apppaths.save_setting("auto_update_minutes", 30)
            apppaths.save_setting("auto_update", True)
            events.put(("info", f"시세 자동 받기를 켰습니다.\n켜져 있는 동안 {apppaths.auto_update_minutes():g}분마다 "
                                "카오스큐브에서 받아옵니다."))
    elif cmd == 6:
        path = report_bundle()
        try:
            subprocess.Popen(["explorer.exe", "/select,", str(path)], close_fds=True)
        except OSError:
            pass
        events.put(("info", f"신고용 기록을 만들었습니다: {path.name}\n({path.parent})\n"
                            "최근 로그와 최근 판독 기록(툴팁 글·그림)만 넣었고, 전체 화면은 넣지 않았습니다.\n"
                            f"신고하는 곳: {apppaths.ISSUES.replace('https://', '')}"))
    elif cmd == 8:
        subprocess.Popen([sys.executable, "--uninstall"], close_fds=True)
    elif cmd == 9:
        events.put(("quit", None))


def hotkey_thread():
    """단축키와 알림 영역 아이콘. 단축키는 게임 창이 앞에 있을 때만 등록한다
    (Alt+A 같은 조합을 다른 프로그램에서 가로채지 않게)."""
    global TRAY
    u = ctypes.windll.user32
    state = {"held": False, "warned": False}

    def register():
        bad = [name for hid, (_, mods, vk, name) in HOTKEYS.items()
               if not u.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk)]
        state["held"] = True
        if bad and not state["warned"]:
            state["warned"] = True
            apppaths.log(f"단축키 등록 실패 (다른 프로그램이 쓰는 중): {', '.join(bad)}")
            kind_of = {KEYS[kind][2]: kind for kind in KEYS}  # 표시 이름(Alt+Q) → 설정 키 이름(price)
            which = ", ".join(f'"{kind_of.get(b, "?")}"({KEY_WORD.get(kind_of.get(b), "?")})' for b in bad)
            events.put(("error", f"{', '.join(bad)} 단축키를 등록하지 못했습니다 (다른 프로그램이 쓰고 있습니다).\n"
                                 f"아이콘 메뉴 → 설정 파일 열기 → \"hotkeys\" 의 {which} 값을 \"Alt+W\" 처럼 다른 키로 바꾸고\n"
                                 f"프로그램을 다시 켜세요. (설정 파일: {apppaths.SETTINGS})"))

    try:
        import tray
        TRAY = tray.Tray(winstall.SHOWN, tray_menu, tray_pick, apppaths.RES / "assets" / "icon.ico")
        apppaths.log(f"알림 영역 아이콘: {'표시됨' if TRAY.ok else '만들지 못함'}")
        if FIRST_RUN and TRAY.ok and not apppaths.SANDBOX:  # 아이콘이 어디 있는지 한 번 알려 준다
            TRAY.balloon(apppaths.TITLE, "여기서 실행 중입니다. 이 아이콘을 우클릭하면 끄기·설정 메뉴가 나옵니다.")
    except Exception as ex:  # 아이콘이 없어도 단축키는 돌아야 한다
        apppaths.log(f"알림 영역 아이콘을 만들지 못함: {ex}")
    only_in_game = CFG.get("hotkeys_only_in_game", True)
    if not only_in_game:
        register()
    u.SetTimer(None, 0, 250, None)
    ticks = 0
    msg = wt.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        try:  # 한 번의 오류로 이 스레드가 죽으면 단축키·아이콘 메뉴가 말없이 영영 멈춘다
            if msg.message == WM_HOTKEY and msg.wParam in HOTKEYS:
                events.put((HOTKEYS[msg.wParam][0], None))
            elif msg.message == WM_TIMER and not msg.hWnd:
                ticks += 1
                # 윈도우가 막 켜져 작업 표시줄이 아직 없을 때 켜지면 아이콘을 못 넣는다 → 5초마다, 5분 동안 다시 해 본다
                if TRAY is not None and not TRAY.ok and ticks % 20 == 0 and ticks <= 1200 and TRAY.add():
                    apppaths.log("알림 영역 아이콘: 표시됨 (다시 시도해서)")
                if ticks == 1200 and (TRAY is None or not TRAY.ok):  # 5분을 해 봐도 없다 → 끄는 길을 알려 둔다
                    events.put(("error", "알림 영역 아이콘을 만들지 못했습니다 (단축키는 그대로 동작합니다).\n"
                                         f"끄려면: 작업 관리자(Ctrl+Shift+Esc) → {apppaths.TITLE} → 작업 끝내기"))
                if not only_in_game:
                    continue
                focused = game_focused(u)
                if focused and not state["held"]:
                    register()
                    apppaths.log("게임 창이 앞에 옴 → 단축키 켬: " + ", ".join(v[3] for v in HOTKEYS.values()))
                elif focused is False and state["held"]:
                    for hid in HOTKEYS:
                        u.UnregisterHotKey(None, hid)
                    state["held"] = False
                    apppaths.log("게임 창이 뒤로 감 → 단축키 끔")
            else:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            apppaths.log_exc("단축키·아이콘 처리 오류 (계속 돈다)")


FAILS = (NOT_FOUND, "아이템 이름을", "유니크 아이템인데", "세트 아이템인데")
STAMP = re.compile(r"\d{8}-\d{6}$")


def prune(mode="tooltip"):
    """판독 기록을 정해진 개수만 남긴다. 전체 화면(못 읽은 판독의 증거)은 더 적게 남긴다.
    captures 가 full 이면 전체 화면이 기록마다 있으니, 기록 개수(keep_captures)로만 자른다."""
    try:
        dirs = sorted(d for d in CAPTURES.iterdir() if d.is_dir() and STAMP.match(d.name))
        for d in dirs[:-keep_count("keep_captures", 30)]:
            shutil.rmtree(d, ignore_errors=True)
        if mode != "full":
            screens = [d / "screen.png" for d in dirs if (d / "screen.png").exists()]
            for f in screens[:-keep_count("keep_failed_screens", 10)]:
                f.unlink()
    except OSError:
        pass


def scan(before=None, after=None):
    """커서 주변을 캡처해 툴팁을 찾고 읽는다. (보여줄 글, 기록 폴더 또는 None)
    before: 찍기 직전에 부른다 (팝업 숨기기 — 화면을 통째로 찍으므로 팝업이 툴팁을 가리면 안 된다)
    after: 찍은 직후에 부른다 ('읽는 중' 안내 — 판독에 2~3초 걸리는 동안 눌린 걸 알 수 있게)

    기록(settings 의 captures): 기본은 툴팁 조각과 읽은 글자만 남기고, 전체 화면은 못 읽었을 때만 남긴다.
    예전엔 누를 때마다 전체 화면(약 7MB)을 저장해 222번에 1.5GB가 쌓였다."""
    rect = ocr.game_rect()
    if not rect:
        return ("게임 창을 찾지 못했습니다.\n게임을 켠 채로, 그래픽 설정의 창 모드를 '창 모드' 또는 '전체 화면 (창 모드)'로 두고 눌러 주세요.\n"
                "(전체 화면 독점 모드에서는 화면을 읽지 못할 수 있습니다)"), None
    if rect[2] - rect[0] < 200 or rect[3] - rect[1] < 200:
        return "게임 창이 최소화돼 있습니다.", None
    mx, my = ocr.cursor()
    cx, cy = mx - rect[0], my - rect[1]
    mode = CFG.get("captures", "tooltip")
    out = None
    if mode != "off":
        try:  # 기록을 못 남겨도(디스크 가득·백신 잠금) 시세 확인은 한다
            out = CAPTURES / time.strftime("%Y%m%d-%H%M%S")
            out.mkdir(parents=True, exist_ok=True)
            (out / "cursor.txt").write_text(f"{cx} {cy}", encoding="utf-8")
        except OSError as ex:
            apppaths.log(f"판독 기록을 남기지 못함 (판독은 계속): {ex}")
            out = None

    def grab():
        if before:
            before()
        shot = ocr.capture(rect)
        if after:
            after()
        return shot

    shot = grab()
    text = analyze(shot, cx, cy, out)
    if text.startswith(NOT_FOUND):  # 툴팁이 뜨기 직전에 눌린 경우가 있다 → 잠깐 뒤 한 번 더 찍는다
        time.sleep(0.3)
        shot = grab()
        text = analyze(shot, cx, cy, out)
    if out:
        try:
            if mode == "full" or text.startswith(FAILS):
                shot.save(out / "screen.png")
            prune(mode)  # full 도 오래된 기록을 지운다 (안 지우면 디스크가 끝없이 찬다)
        except OSError as ex:
            apppaths.log(f"판독 기록 화면을 남기지 못함: {ex}")
    return text, out


def note(out, log):
    """조정용 기록(읽은 글자·판정)을 남긴다. 기록을 끈 경우(out 없음)엔 아무것도 안 한다."""
    if out:
        try:
            (out / "ocr.txt").write_text("\n".join(log), encoding="utf-8")
        except OSError as ex:
            apppaths.log(f"판독 기록 글을 남기지 못함: {ex}")


USE_REC = rec.ENABLED  # PP-OCR 줄 읽기 (환경 변수 D2R_REC=0 이면 끈다 — 비교 테스트용)


def pp_ocr_on():
    """보조 판독(PP-OCR)이 실제로 켜졌나. 일부러 끈 것(D2R_REC=0)은 고장이 아니므로 켜진 것으로 친다.
    모델은 시작할 때 한 번 불러 두므로 여기서는 결과만 본다."""
    return not USE_REC or bool(rec.engines())


REF_H = 1440  # 판독 기준 화면 높이: 툴팁 찾기·줄 다시 읽기의 픽셀 숫자는 2560x1440 게임 화면에 맞춰 정했다


def analyze(shot, cx, cy, out, wide=False):
    """캡처 한 장 → 보여줄 글. 조정용 기록을 out/ocr.txt 에 남긴다.
    툴팁 찾기·줄 다시 읽기의 픽셀 숫자(줄 가운데 차 45 등)는 2560x1440 게임 화면에 맞춰 정했다.
    게임 글자는 화면 높이에 비례하므로 높이가 다르면 기준 높이(1440)로 맞춰 읽는다.
    - 더 큰 화면(4K 등): 줄여서 읽는다. 줄여도 글자가 충분히 크고 그림이 작아져 빠르다.
    - 더 작은 화면(1080p 등): 그대로 먼저 읽고, 툴팁·이름을 못 찾았을 때만 늘려서 한 번 더 읽는다.
      늘린 그림은 흐려서 이름을 비슷한 다른 이름으로 읽는 일이 생긴다(롱 소드→룬 소드) — 처음부터 늘리지 않는다.
    흉내 테스트(저장 화면 크기만 바꿈, 2026-12-09): 4K 크기 85→97/98, 1080p 크기 91→96/98."""
    k = REF_H / shot.height
    if abs(k - 1) <= 0.05:
        return _analyze(shot, cx, cy, out, wide)
    norm = shot.resize((round(shot.width * k), REF_H), Image.LANCZOS)
    nx, ny = round(cx * k), round(cy * k)
    if k < 1:
        return _analyze(norm, nx, ny, out, wide)
    text = _analyze(shot, cx, cy, out, wide)
    if text.startswith(FAILS[:2]):  # 툴팁을 못 찾음 · 이름을 못 읽음
        again = _analyze(norm, nx, ny, out, wide)
        if not again.startswith(FAILS[:2]):
            return again
    return text


def _analyze(shot, cx, cy, out, wide=False):
    group = tooltip.locate(ocr.read(shot), cx, cy)
    log = [f"cursor {cx},{cy}"]
    if not group:
        note(out, log)
        return NOT_FOUND + "\n아이템 위에 마우스를 올린 채로 눌러 주세요."
    # 툴팁 위의 화면 글자(보관함 룬 탭의 칸 이름표)가 툴팁 줄로 딸려 오지 않게 상자 위쪽 경계를 잰다
    edge = tooltip.top_edge(shot, group)
    if edge is not None:
        inside = [l for l in group if l[2] + l[4] > edge + 3]  # 경계에 걸친 줄은 툴팁 줄이다
        if len(inside) >= 2:
            group = inside
        else:
            edge = None
    box = tooltip.bbox(group)
    # 맨 아래 짧은 옵션 줄(힘 +3)은 전체 화면 판독에서 빠지기 쉬워 한 줄 반 더 잘라 온다
    lh = sorted(l[4] for l in group)[len(group) // 2]
    # 위쪽도: 배경이 복잡하면 이름 줄을 전체 화면 판독이 통째로 놓친다
    # 툴팁은 가운데 정렬이다. 이름 줄이 길면(모드가 붙인 [30E45]·아이콘, 예전의 시세확인 딱지) 앞쪽 이름이
    # 판독에서 떨어져 나가 상자 밖에 남는다 → 가운데를 기준으로 좌우를 같은 폭으로 넓힌다.
    mids = sorted(l[1] + l[3] / 2 for l in group)
    mid = mids[len(mids) // 2]
    half = max(max(mid - l[1], l[1] + l[3] - mid) for l in group) + lh * 1.5
    if not wide:  # 평소엔 판독된 글 범위만. 이름을 못 찾았을 때만 넓혀서 다시 읽는다
        half = 0
    box = (max(int(min(box[0], mid - half)), 0), max(box[1] - int(lh * 1.4), 0),
           min(int(max(box[2], mid + half)), shot.width), min(box[3] + int(lh * 1.6), shot.height))
    crop = shot.crop(box)
    if edge is not None and edge > box[1]:  # 경계 위는 검게 지운다 (이름 줄을 놓쳤을 때 쓰는 여유분이 화면 글자를 끌고 온다)
        crop.paste((0, 0, 0), (0, 0, crop.width, edge - box[1]))
    if out:
        try:
            crop.save(out / "tooltip.png")
        except OSError as ex:
            apppaths.log(f"판독 기록 그림을 남기지 못함: {ex}")
    log.append(f"box {box} edge {edge}\n== full")
    for text, x, y, w, h in group:
        color = tooltip.line_color(shot, (x, y, w, h))
        log.append(f"{text}    color={color}")
    rows = [(t[0], tooltip.line_color(shot, t[1:]), None) for t in group]
    extra = [t[0] for t in group]
    for name, img in tooltip.variants(crop):
        log.append(f"\n== {name}")
        read = ocr.read(img)
        for text, *_ in read:
            log.append(text)
        extra += [t[0] for t in read]
        if name == "raw2x" and read:
            rows = tooltip.rows(read, img)  # 2배 확대본이 가장 정확하다
    cut = next((i for i, r in enumerate(rows) if tooltip.is_hint(r[0])), len(rows))
    rows = rows[:cut]  # 조작 안내 줄(Ctrl + 클릭 …)부터는 아이템 정보가 아니다
    # 이름이 있을 위쪽 줄과 홈 줄은 한 줄씩 따로 다시 읽어 후보를 늘린다 (2배 확대 좌표 → 원본 좌표)
    alts = []
    for i, (text, _, span) in enumerate(rows):
        # 무형 줄('무형 (수리 불가)')도 다시 읽는다 — 한 벌 판독에서만 보이면 무형을 놓친다 (2차 적대 리뷰 #13)
        wanted = i < 6 or any(w in text for w in ("있음", "홈", "불가", "수리", "무형", "무명"))
        if not (span and wanted):
            alts.append([])
            continue
        pad = lh * 3  # 글자 양옆으로 세 글자쯤 여유 (첫 판독이 줄 일부만 잡았을 수 있다)
        # 이름이 있을 맨 위 몇 줄은 배경 지우기(top-hat) 판독도 더한다
        alts.append(tooltip.line_reads(crop, span[0] // 2, span[1] // 2, ocr.read,
                                       span[2] // 2 - pad, span[3] // 2 + pad, tophat=i < 4))
        if USE_REC:  # 같은 줄을 PP-OCR 한국어 모델로도 읽어 후보에 더한다 (tooltip.rec_reads)
            alts[-1] += tooltip.rec_reads(crop, span[0] // 2, span[1] // 2, span[2] // 2 - pad, span[3] // 2 + pad)
    texts, colors = [r[0] for r in rows], [r[1] for r in rows]
    with match_lock:  # 판매글 작성(다른 스레드)도 같은 판독기를 쓴다
        result = matcher().describe(texts, colors, extra, alts)
    if USE_REC and "읽혔지만" in result and "옵션" in result:
        # 이름은 읽었는데 옵션 대조에서 막혔다 → 옵션 줄도 PP-OCR 로 읽어 후보에 더하고 한 번 더 대조한다.
        # 옵션 줄은 평소엔 Windows 통째 판독 한 벌뿐이라 숫자가 깨지기 쉽다('피해 +174%' → '피매 +1747。').
        # 막혔을 때만 하므로 평소 속도는 그대로다
        for i, (text, _, span) in enumerate(rows):
            if span and not alts[i]:
                pad = lh * 3
                alts[i] = tooltip.rec_reads(crop, span[0] // 2, span[1] // 2, span[2] // 2 - pad, span[3] // 2 + pad)
        with match_lock:
            result = matcher().describe(texts, colors, extra, alts)
    data ={"texts": texts, "colors": [list(c) if c else None for c in colors], "extra": extra,
            "alts": alts, "capture": out.name if out else "", "box": list(box)}  # 판매 목록에 담을 때 다시 계산하려고 남긴다
    log.append("\n== rows\n" + "\n".join(f"{r[0]}    color={r[1]}    alts={a}" for r, a in zip(rows, alts)))
    log.append("\n== result\n" + result)
    note(out, log)
    if result.startswith("아이템 이름을") and not wide:
        again = _analyze(shot, cx, cy, out, wide=True)
        if not again.startswith("아이템 이름을"):
            return again
        note(out, log)
    analyze.last = data
    return result


_matcher = None
_matcher_lock = threading.Lock()


def matcher():
    global _matcher
    with _matcher_lock:  # 켤 때 미리 만드는 것과 첫 Alt+Q 판독 스레드가 겹쳐도 한 번만 만든다
        if _matcher is None:
            import match
            _matcher = match.Matcher()
    return _matcher


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def work_area(x, y):
    """(x, y) 가 있는 모니터의 사용 영역(작업 표시줄 제외) (왼, 위, 오른, 아래). 못 구하면 None."""
    try:
        u = ctypes.WinDLL("user32")  # 공유 user32 의 인자 형식을 바꾸지 않으려고 따로 연다
        u.MonitorFromPoint.argtypes, u.MonitorFromPoint.restype = [wt.POINT, wt.DWORD], wt.HANDLE
        u.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MONITORINFO)]
        mon = u.MonitorFromPoint(wt.POINT(int(x), int(y)), 2)  # 2 = 가장 가까운 모니터
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if mon and u.GetMonitorInfoW(mon, ctypes.byref(info)):
            r = info.rcWork
            return r.left, r.top, r.right, r.bottom
    except (OSError, AttributeError, ctypes.ArgumentError):
        pass
    return None


def clamp_to(x, y, w, h, area):
    """w×h 창이 area 안에 들어오게 왼쪽 위 모서리를 옮긴다 (창이 더 크면 왼쪽·위를 맞춘다)."""
    left, top, right, bottom = area
    return max(left, min(x, right - w)), max(top, min(y, bottom - h))


class Popup:
    """시세 창. 이름 → 판정(크게, 색)과 가격 → 내 아이템(표) → 참고(작고 흐리게) 순으로 보여준다.
    색·글자 크기·아이콘은 uistyle 에서 온다. 맨 아래 가는 막대는 창이 닫히기까지 남은 시간이다."""
    WRAP = 500  # 글 줄 너비(포인트). 넘으면 줄을 바꾼다
    MIN = 240   # 창의 최소 너비(포인트). 글이 짧아도 창 너비가 들쭉날쭉하지 않게
    TAG = re.compile(r"\[([^\]]+)\]\s*(.*)$")  # 이름 줄 맨 앞의 [유니크] 같은 등급 딱지
    PRICE = re.compile(r"^가격 (약 .+ CP)$")   # 판정 설명 끝의 '가격 약 1.1천 CP' → 판정 옆에 따로 보여준다

    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.95)
        self.win.configure(bg=ui.EDGE)  # 안쪽 면을 1픽셀 들여 놓아, 이 색이 테두리가 된다
        self.win.withdraw()
        self.pinned = False
        self.more = False  # '자세히' 펼침 상태 (기억한다)
        self.text = ""
        self.color = None
        self.left = self.total = 0.0  # 사라지기까지 남은 초 / 처음에 받은 초
        self.timer = None  # 남은 시간 막대
        self.tick()

    def px(self, pt):
        return ui.px(self.win, pt)

    def tick(self):
        """0.2초마다: 고정했거나 마우스가 창 위에 있으면 시간을 멈춘다."""
        try:
            if self.win.state() == "normal" and not self.pinned:
                x, y = self.win.winfo_pointerxy()
                x0, y0 = self.win.winfo_rootx(), self.win.winfo_rooty()
                inside = x0 <= x <= x0 + self.win.winfo_width() and y0 <= y <= y0 + self.win.winfo_height()
                if not inside:
                    self.left -= 0.2
                    if self.left <= 0:
                        self.win.withdraw()
                if self.timer and self.total > 0:
                    self.timer.set(self.left / self.total)
        except Exception:
            apppaths.log_exc("시세 창 타이머 오류")
        finally:  # 한 번 오류가 나도 다음 확인을 걸어 둔다 (안 걸면 창이 안 닫히고 게임 위에 남는다)
            self.win.after(200, self.tick)

    def redraw(self):
        """같은 글을 다시 그린다 (고정·펼침이 바뀌었을 때). 남은 시간은 그대로 둔다."""
        left, total = self.left, self.total
        self.show(self.text, self.color)
        self.left, self.total = left, total
        if total > 0:
            self.timer.set(1.0 if self.pinned else left / total)

    def toggle_pin(self, _event=None):
        self.pinned = not self.pinned
        if self.pinned:
            self.redraw()
        else:
            self.win.withdraw()

    def toggle_more(self, _event=None):
        self.more = not self.more
        self.redraw()

    def hide(self):
        self.win.withdraw()

    def press(self, parent, items, command, color, hover):
        """누르는 곳 한 덩이. items: 글(문자열) 또는 아이콘 (이름, 크기). 마우스를 올리면 hover 색으로 바뀐다."""
        box = tk.Frame(parent, bg=ui.BG, cursor="hand2")
        parts = []
        for it in items:
            w = ui.icon_label(box, it[0], it[1], color) if isinstance(it, tuple) else ui.label(box, it, ui.META, color)
            w.pack(side="left", padx=(self.px(4) if parts else 0, 0))
            parts.append((w, it))

        def paint(c):
            for w, it in parts:
                if isinstance(it, tuple):
                    w.config(image=ui.icon(box, it[0], it[1], c))
                else:
                    w.config(fg=c)

        for w in [box] + [p[0] for p in parts]:
            w.bind("<Button-1>", command)
            w.bind("<Enter>", lambda _e: paint(hover))
            w.bind("<Leave>", lambda _e: paint(color))
        return box

    def bar(self, parent, size):
        """맨 위 오른쪽의 고정 단추. 고정하면 닫을 때까지 떠 있고, 고정된 뒤 다시 누르면 닫힌다.
        size: 같은 줄에 놓이는 글자 크기 (그 줄 높이의 가운데에 맞춘다)."""
        if self.pinned:
            ctl = self.press(parent, [("pin_on", 9), "고정됨 · 닫기"], self.toggle_pin, ui.GOLD, ui.GOLD_HI)
        else:
            ctl = self.press(parent, [("pin", 9), "고정"], self.toggle_pin, ui.INK3, ui.INK)
        top = (ui.metrics(parent, ui.font(size, True))[0] - ui.metrics(parent, ui.font(ui.META))[0]) // 2
        ctl.pack(side="right", anchor="n", padx=(self.px(14), 0), pady=(max(top, 0), 0))

    def plain(self, body, text):
        """안내·오류 글: 맨 첫 줄은 굵게, 덩이의 첫 줄은 또렷하게, 나머지는 한 단 흐리게. 빈 줄로 나뉜 덩이 사이는 띄운다."""
        wrap = self.px(self.WRAP)
        head = tk.Frame(body, bg=ui.BG)
        head.pack(fill="x")
        self.bar(head, ui.BODY)
        for b, block in enumerate(text.split("\n\n")):
            for i, line in enumerate(l for l in block.split("\n") if l.strip()):
                if b == 0 and i == 0:
                    ui.label(head, line, ui.BODY, ui.INK, True, wrap - self.px(96)).pack(side="left", anchor="n")
                else:
                    ui.label(body, line, ui.BODY, ui.INK2 if i else ui.INK, wrap=wrap).pack(
                        anchor="w", pady=(self.px(1 if i else 8), 0))

    @staticmethod
    def pair(line):
        """'무엇 → 어떻다' 또는 '무엇: 어떻다' 줄을 (무엇, 어떻다)로 나눈다. 그런 줄이 아니면 None."""
        cuts = [(line.index(sep), sep) for sep in (" → ", ": ") if sep in line]
        if line.startswith(" ") or not cuts:
            return None
        at, sep = min(cuts)
        return line[:at], line[at + len(sep):]

    def verdict(self, body, lines, v, color):
        """판정이 있는 글: 이름 줄 / ▶ 판정 / 한 줄 설명 / 내 아이템 줄들 / (참고) / 각주."""
        import match
        px, wrap = self.px, self.px(self.WRAP)
        word = lines[v][1:].strip()
        # 4가지 분류(match.py): 잘 팔림 = 초록, 잘 안 팔림 = 주황, 거래 기록 없음·판단 보류 = 회색. 새 버전 필요 = 빨강
        color = color or (ui.INK2 if "판단 보류" in word or "거래 기록 없음" in word else
                          RED if "더 이상" in word else
                          ORANGE if "안 팔림" in word else GREEN)
        r = lines.index(match.REF_MARK) if match.REF_MARK in lines else len(lines) - 1

        # 이름 줄: 이름(굵게) + 등급 딱지(작게, 게임의 등급 색) ……… 고정 단추
        head = tk.Frame(body, bg=ui.BG)
        head.pack(fill="x")
        self.bar(head, ui.NAME)
        first = lines[0] if v else ""
        m = self.TAG.match(first)
        tag, rest = (m.group(1), m.group(2)) if m else ("", first)
        rest, _, guess = rest.partition("  ※ ")  # 이름을 흐리게 읽어 짐작한 경우의 덧붙임
        name, _, extra = rest.partition(" · ") if tag else (rest, "", "")
        down = ui.metrics(head, ui.font(ui.NAME, True))[1] - ui.metrics(head, ui.font(ui.META))[1]  # 밑선 맞추기
        ui.label(head, name, ui.NAME, ui.INK, True, wrap - px(110)).pack(side="left", anchor="s")
        if tag:
            ui.label(head, tag, ui.META, ui.QUALITY.get(tag, ui.INK2)).pack(side="left", anchor="s", padx=(px(6), 0),
                                                                          pady=(0, max(down, 0)))
        if extra:  # 룬워드의 '베이스: 모너크 · 일반(무형 아님)'
            ui.label(body, extra, ui.SMALL, ui.INK2, wrap=wrap).pack(anchor="w")
        if guess:
            ui.label(body, guess, ui.META, ui.WARN, wrap=wrap).pack(anchor="w")
        for line in lines[1:v]:
            ui.label(body, line, ui.BODY, ui.INK2, wrap=wrap).pack(anchor="w")

        # 판정: 표식 + 판정(크게, 상태색) ……… 가격
        summary = lines[v + 1].strip() if v + 1 < r else ""
        parts = summary.split(" · ")
        m = self.PRICE.match(parts[-1])
        price = m.group(1) if m else ""
        if m:
            summary = " · ".join(parts[:-1])
        row = tk.Frame(body, bg=ui.BG)
        row.pack(fill="x", pady=(px(5), 0))
        big = ui.font(ui.BIG, True)
        high, low = ui.metrics(row, big)
        ui.icon_label(row, "diamond", 9, color).pack(side="left", anchor="n", padx=(0, px(6)),
                                                    pady=(max((high - px(9)) // 2, 0), 0))
        room = wrap - px(15)
        if price:
            room -= ui.measure(row, ui.font(ui.NAME, True), price) + px(18)
            ui.label(row, price, ui.NAME, ui.INK, True).pack(
                side="right", anchor="s", padx=(px(18), 0),
                pady=(0, max(low - ui.metrics(row, ui.font(ui.NAME, True))[1], 0)))
        tk.Label(row, text=word, bg=ui.BG, fg=color, font=big, justify="left", anchor="w", wraplength=room, bd=0,
                 padx=0, pady=0, highlightthickness=0).pack(side="left", anchor="n")
        if summary:
            ui.label(body, summary, ui.BODY, ui.INK, wrap=wrap).pack(anchor="w", pady=(px(1), 0))

        # 내 아이템 줄들: '무엇 → 어떻다' · '무엇: 어떻다' 는 두 칸 표로 (앞말은 흐리게, 값은 또렷하게)
        facts = lines[v + 2:r]
        if facts:
            box = tk.Frame(body, bg=ui.BG)
            box.pack(fill="x", pady=(px(8), 0))
            box.grid_columnconfigure(1, weight=1)  # 긴 줄 때문에 늘어나는 너비는 값 칸이 가져간다
            face, gap = ui.font(ui.BODY), px(12)
            rows = [(line, self.pair(line)) for line in facts]
            rows = [(line, p, ui.measure(box, face, p[0]) if p else 0) for line, p in rows]
            limit = wrap * 0.3  # 앞말이 이보다 짧은 줄만 칸을 맞춘다 (긴 앞말 하나가 값 칸을 밀어내지 않게)
            wide = max((n for _, p, n in rows if p and n <= limit), default=0)
            for i, (line, p, n) in enumerate(rows):
                if p and n <= limit:
                    ui.label(box, p[0], ui.BODY, ui.INK2).grid(row=i, column=0, sticky="nw", pady=1)
                    ui.label(box, p[1], ui.BODY, ui.INK, wrap=wrap - wide - gap).grid(
                        row=i, column=1, sticky="nw", padx=(gap, 0), pady=1)
                elif p:  # 앞말이 길면 칸을 맞추지 않고 바로 옆에 값을 붙인다
                    cell = tk.Frame(box, bg=ui.BG)
                    cell.grid(row=i, column=0, columnspan=2, sticky="w", pady=1)
                    ui.label(cell, p[0], ui.BODY, ui.INK2).pack(side="left", anchor="n")
                    ui.label(cell, p[1], ui.BODY, ui.INK, wrap=max(wrap - n - gap, px(120))).pack(
                        side="left", anchor="n", padx=(gap, 0))
                else:  # 목록(가운뎃점으로 이은 긴 줄)과 소제목(쌍점으로 끝나는 줄)은 한 단 흐리게
                    quiet = line.count(" · ") >= 3 or line.rstrip().endswith(":")
                    ui.label(box, line, ui.BODY, ui.INK2 if quiet else ui.INK, wrap=wrap).grid(
                        row=i, column=0, columnspan=2, sticky="w", pady=1)

        # 참고: 접어 두고, 누르면 펼친다
        ref = [l for l in lines[r:-1] if l != match.REF_MARK]
        if ref:
            more = self.press(body, ["접기", ("up", 7)] if self.more else ["자세히", ("down", 7)], self.toggle_more,
                              ui.INK2, ui.INK)
            if not self.more:
                count = ui.label(more, f"참고 {len(ref)}줄", ui.META, ui.INK3)
                count.pack(side="left", padx=(px(8), 0))
                count.bind("<Button-1>", self.toggle_more)
            more.pack(anchor="w", pady=(px(8), 0))
            if self.more:
                tk.Frame(body, bg=ui.LINE, height=1).pack(fill="x", pady=(px(5), px(5)))
                ui.label(body, "\n".join(ref), ui.META, ui.INK2, wrap=wrap).pack(anchor="w")
        foot = lines[-1].strip()
        if foot.startswith("(") and foot.endswith(")"):  # 작고 흐린 글씨가 이미 '덧붙임'을 나타낸다
            foot = foot[1:-1]
        if foot:
            ui.label(body, foot, ui.META, ui.INK3, wrap=wrap).pack(anchor="w", pady=(px(7), 0))

    def show(self, text, color=None, sec=SHOW_SEC):
        """color: 판정 줄(▶) 색을 직접 정할 때 (판매 목록 안내). sec: 몇 초 뒤에 닫을지."""
        self.text, self.color = text, color
        for w in self.win.winfo_children():
            w.destroy()
        shell = tk.Frame(self.win, bg=ui.BG)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        self.timer = ui.Bar(shell, ui.GOLD if self.pinned else ui.GOLD_DIM, ui.BG)
        self.timer.track.pack(side="bottom", fill="x")
        self.timer.set(1.0)
        body = tk.Frame(shell, bg=ui.BG)
        body.pack(fill="both", expand=True, padx=self.px(12), pady=self.px(8))
        lines = text.split("\n")
        v = next((i for i, l in enumerate(lines) if l.startswith("▶")), None)
        if v is None:  # 안내·오류 글
            self.plain(body, text)
        else:
            self.verdict(body, lines, v, color)
        self.win.update_idletasks()
        w, h = max(self.win.winfo_reqwidth(), self.px(self.MIN)), self.win.winfo_reqheight()
        rect = ocr.game_rect() or (0, 0, self.win.winfo_screenwidth(), 0)
        if apppaths.SANDBOX:  # 설치 테스트 중에는 화면 밖에 둔다 (쓰는 사람을 방해하지 않게)
            rect = (-5000, -5000, 0, 0)
        x, y = rect[0] + 20, rect[1] + 260  # 게임 창 왼쪽, 예전 오른쪽 때와 같은 높이
        area = None if apppaths.SANDBOX else work_area(x, y)
        if area:  # 작은 화면·높은 배율에서 창이 화면 밖으로 잘리지 않게
            x, y = clamp_to(x, y, w, h, area)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.deiconify()
        self.win.lift()
        self.left = self.total = sec


class Guide:
    """안내 창: 처음 켰을 때와 알림 영역 메뉴 '사용 안내 보기'. 잠깐 떴다 사라지는 시세 창과 달리 확인을 누를 때까지 떠 있다.
    무엇을 하는 프로그램인지, 뒤에서 무엇이 도는지, 어떻게 끄고 지우는지를 한 장에 보여 준다."""
    WRAP = 540  # 글 줄 너비(포인트). 안내가 길어져도 창이 화면보다 커지지 않게 넓게 잡는다
    MARK = {"good": ("check", ui.GOOD, ui.INK), "bad": ("cross", ui.BAD, ui.INK), "off": ("dash", ui.INK3, ui.INK2)}

    def __init__(self, root):
        self.root, self.win = root, None

    def show(self, first=False):
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
        w = self.win = tk.Toplevel(self.root)
        w.withdraw()  # 숨긴 채 내용을 채우고 자리를 정한 뒤 보여 준다 (보인 뒤에 옮기면 자리 지정이 무시될 때가 있다)
        w.title(winstall.SHOWN)

        def px(pt):
            return ui.px(w, pt)

        w.configure(bg=ui.BG, padx=px(22), pady=px(18))
        w.resizable(False, False)
        w.attributes("-topmost", True)
        try:
            w.iconbitmap(str(apppaths.RES / "assets" / "icon.ico"))
        except tk.TclError:
            pass
        wrap, keys = px(self.WRAP), None
        # 내용은 캔버스 안에 둔다: 화면이 작거나 배율이 높아 창이 화면보다 커지면 스크롤이 생기고, 확인 단추는 늘 보인다
        holder = tk.Frame(w, bg=ui.BG)
        holder.pack(fill="both", expand=True)
        canvas = tk.Canvas(holder, bg=ui.BG, highlightthickness=0, bd=0)
        inner = tk.Frame(canvas, bg=ui.BG)
        canvas.create_window(0, 0, window=inner, anchor="nw")
        bar = tk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        place, self.detail, self.more_btn = inner, None, None
        for kind, text in guide_lines(first):
            if kind != "key":
                keys = None  # 단축키 줄이 끝났다
            if kind == "more":  # 여기서부터는 접어 둔다 (2차 리뷰 안내 #19: 첫 안내가 길다)
                self.more_btn = ui.button(inner, text + "  ▾", lambda: self.toggle(fit))
                self.more_btn.label = text
                self.more_btn.pack(anchor="w", pady=(px(14), 0))
                place = self.detail = tk.Frame(inner, bg=ui.BG)
                continue
            if kind == "title":
                ui.label(place, text, ui.BIG, ui.INK, True, wrap).pack(anchor="w")
            elif kind == "head":  # 구역 제목: 위는 넓게, 아래는 좁게 띄워 아래 내용과 한 덩이로 보이게
                ui.label(place, text, ui.SMALL, ui.GOLD, True, wrap).pack(anchor="w", pady=(px(14), px(4)))
            elif kind in self.MARK:  # 상태 한 줄: 표식만 색을 입히고 글은 보통 색으로
                name, color, fg = self.MARK[kind]
                main, _, sub = text.partition("\n")
                ui.mark_row(place, main, name, color, wrap, fg, sub.strip() or None).pack(anchor="w", pady=px(1.5))
            elif kind == "item":
                ui.mark_row(place, text, "dot", ui.INK3, wrap).pack(anchor="w", pady=px(1.5))
            elif kind == "key":  # 이어지는 단축키 줄은 한 표에 넣어 글쇠 칸 너비를 맞춘다
                if keys is None:
                    keys = tk.Frame(place, bg=ui.BG)
                    keys.pack(anchor="w")
                combo, _, what = text.partition("\t")
                at = keys.grid_size()[1]
                ui.keycaps(keys, combo).grid(row=at, column=0, sticky="w", pady=px(2))
                ui.label(keys, what, ui.SMALL, ui.INK, wrap=wrap - px(110)).grid(row=at, column=1, sticky="w",
                                                                                padx=(px(12), 0))
            else:  # line 보통 글 · dim 흐린 덧붙임
                dim = kind == "dim"
                ui.label(place, text, ui.META if dim else ui.SMALL, ui.INK2 if dim else ui.INK, wrap=wrap).pack(
                    anchor="w", pady=(px(4 if dim else 1.5), px(0 if dim else 1.5)))

        def fit():
            """펼치고 접을 때마다: 내용 높이에 맞추되 화면보다 커지면 스크롤 (확인 단추는 늘 보인다)."""
            inner.update_idletasks()
            need, room = inner.winfo_reqheight(), int(w.winfo_screenheight() * 0.9) - px(150)  # 150: 제목줄·여백·확인 단추
            canvas.configure(width=inner.winfo_reqwidth(), height=min(need, max(room, px(200))),
                             scrollregion=(0, 0, inner.winfo_reqwidth(), need))
            if need > room:
                bar.pack(side="right", fill="y")
                w.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            else:
                bar.pack_forget()
                canvas.yview_moveto(0)
                w.unbind("<MouseWheel>")

        canvas.pack(side="left", fill="both", expand=True)
        fit()
        ui.button(w, "확인", w.destroy, primary=True).pack(anchor="e", pady=(px(16), 0))
        w.bind("<Return>", lambda _e: w.destroy())
        w.bind("<Escape>", lambda _e: w.destroy())
        w.update_idletasks()
        x = (w.winfo_screenwidth() - w.winfo_reqwidth()) // 2  # 화면 가운데, 조금 위쪽
        y = max((w.winfo_screenheight() - w.winfo_reqheight()) // 3, 0)
        if apppaths.SANDBOX:  # 설치 테스트 중에는 화면 밖에 둔다 (쓰는 사람을 방해하지 않게)
            x, y = -5000, -5000
        w.geometry(f"+{x}+{y}")
        w.deiconify()
        w.lift()

    def toggle(self, fit):
        """'자세히 보기'를 펼치거나 접는다."""
        if self.detail is None:
            return
        if self.detail.winfo_ismapped():
            self.detail.pack_forget()
            self.more_btn.config(text=self.more_btn.label + "  ▾")
        else:
            self.detail.pack(anchor="w", fill="x")
            self.more_btn.config(text="접기  ▴")
        fit()


def single_instance():
    """이미 켜져 있으면 알리고 False. (두 개가 뜨면 단축키를 서로 뺏는다)"""
    if os.environ.get("D2R_PRICE_TEST"):
        return True
    single_instance.handle = winstall.k32.CreateMutexW(None, False, winstall.MUTEX)
    if ctypes.get_last_error() == 183:  # 같은 이름의 표식이 이미 있다
        if not AUTOSTARTED:  # 윈도우가 켜며 띄운 것이면 조용히 물러난다
            ctypes.windll.user32.MessageBoxW(None, f"{apppaths.TITLE}가 이미 실행 중입니다.\n"
                                             "(작업 표시줄 오른쪽 아래 아이콘을 확인하세요)", apppaths.TITLE, 0x40)
        return False
    return True


def refresh_result(ok, why=""):
    """시세 받기 결과를 기록하고 다음에 확인하기까지 기다릴 초를 돌려준다.
    성공하면 60초. 실패하면 10분 → 20분 → 40분 … 최대 180분으로 늘리고, 이유를 알림 영역 아이콘 설명에 보인다.
    다만 첫 실패는 2분 뒤 한 번 빨리 다시 해 본다: 부팅·절전에서 깬 직후에는 인터넷이 아직 안 붙어 실패하기 쉽다
    (2차 리뷰 실행 #18). 카오스큐브가 막은 것(429·403·401)은 빨리 다시 하지 않는다 (부담을 더 주지 않게)."""
    if ok:
        REFRESH.update(fails=0, why="", minutes=0)
        wait = 60
    else:
        n = REFRESH["fails"] + 1
        text = str(why)
        blocked = any(w in text for w in ("429", "403", "401", "막음"))
        if n == 1 and not blocked:
            minutes = RETRY_QUICK
        else:
            minutes = min(RETRY_FIRST * 2 ** max(0, n - 1 - (0 if blocked else 1)), RETRY_MAX)
        short = (str(why).strip().splitlines() or ["알 수 없음"])[0][:50]
        REFRESH.update(fails=n, why=short, minutes=minutes)
        wait = minutes * 60
    if TRAY is not None:
        try:
            TRAY.set_tip(f"{winstall.SHOWN} · 시세 받기 실패: {REFRESH['why']} ({REFRESH['minutes']}분 뒤 다시)"
                         if REFRESH["fails"] else winstall.SHOWN)
        except Exception:
            apppaths.log_exc("아이콘 설명을 바꾸지 못함")
    return wait


def updater(job):
    """켜져 있는 동안 시세를 스스로 갱신한다 (settings 의 auto_update · auto_update_minutes, 알림 영역 메뉴에서 켜고 끈다).
    오래 꺼져 있어 밀린 구간이 있으면, 한 번에 다 받지 않고 여러 번에 나눠 쉬지 않고 이어 받는다."""
    import sell
    time.sleep(20)
    seen = None  # 지난번 갱신 뒤에도 남아 있던 밀린 구간. 그대로면 진전이 없는 것이니 서두르지 않는다
    while True:
        wait = 60
        try:
            if not job and not sell.busy() and sell.old_format():
                # 거래 자료 형식이 바뀐 새 버전으로 덮어 설치했다 → 받아 둔 거래로 곧바로 다시 계산한다 (인터넷 안 씀).
                # 자동 받기를 꺼 뒀어도 한다 — 안 하면 다음 받기까지 팝업이 '거래 자료 없음'이다
                ok, why = sell.refresh(lambda m: None, local=True)
                apppaths.log(f"거래 자료 형식이 달라 다시 계산: {why if ok else '실패 · ' + why}")
            minutes = apppaths.auto_update_minutes()
            if not minutes and REFRESH["fails"]:  # 자동 받기를 꺼 뒀으면 지난 실패 표시도 치운다
                refresh_result(True)
            # 판매글이 마침 시세를 받고 있으면 이번엔 건너뛴다 (겹친 것을 '실패'로 세어 쉬는 시간을 늘리지 않게)
            if minutes and not job and not sell.busy() and ocr.available():  # 글자 판독이 없는 PC 는 시세를 봐도 쓸 데가 없다 → 받지 않는다
                behind = sell.backlog()
                if sell.data_age_min() >= minutes or (behind and behind != seen):
                    seen = behind
                    ok, why = sell.refresh(lambda m: None)
                    left = sell.backlog()
                    apppaths.log(f"시세 자동 갱신: {why}" + (f" · 밀린 구간 {len(left)}곳 남음(이어서 받음)" if left else ""))
                    if apppaths.auto_update_minutes():
                        wait = refresh_result(ok, why)  # 실패(인터넷 끊김·차단)면 점점 길게 쉰다
        except Exception as ex:
            apppaths.log(f"시세 자동 갱신 오류: {ex}")
            try:
                wait = refresh_result(False, "프로그램 오류 (로그 참고)")
            except Exception:
                wait = 600
        time.sleep(wait)


def update_worker():
    """새 버전 안내를 확인한다 (apppaths.UPDATE_URL 이 있을 때만 켠다). 접속은 하루 한 번만 (apppaths.update_check)."""
    time.sleep(30)
    while True:
        try:
            msg = apppaths.update_check()
            if msg:
                events.put(("update", msg))
        except Exception:
            apppaths.log_exc("새 버전 확인 오류")
        time.sleep(3600)


def main():
    """시작점. 시작 단계에서 죽으면 한국어 창과 로그를 남긴다 (창 없는 프로그램이 말없이 사라지지 않게)."""
    try:
        run()
    except Exception as ex:
        apppaths.fatal("프로그램이 시작하다 멈췄습니다.", ex)
        raise


def run():
    global FIRST_RUN
    hook = apppaths.setup_logging()
    if not single_instance():
        return
    quit_event = winstall.k32.CreateEventW(None, True, False, winstall.QUIT_EVENT)  # 설치·제거가 '끝내 달라'고 켜는 신호
    apppaths.seed()
    FIRST_RUN = not apppaths.state("welcomed")
    if USE_REC:
        # PP-OCR 모델은 창을 띄우기 전에 불러 둔다(1~2초). onnxruntime 은 모델을 읽는 동안 파이썬을 붙잡아서,
        # 뒤 스레드로 불러도 화면 일정이 0.9초씩 멈췄다(t_scanthread). 첫 Alt+Q 에서 부르면 그때 멈춘다
        rec.engines()
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = hook
    popup = Popup(root)
    guide = Guide(root)
    threading.Thread(target=hotkey_thread, daemon=True).start()
    notes = list(dict.fromkeys(apppaths.warnings))  # 같은 경고가 두 번 쌓였으면 한 번만
    no_ocr = [] if ocr.available() else [
        "이 윈도우에 한국어 글자 판독 기능이 없어 아이템을 읽을 수 없습니다.\n"
        "설치: " + ocr.OCR_HELP]
    apppaths.log(f"켬 (v{apppaths.VERSION}{', 처음' if FIRST_RUN else ''}{', 윈도우 시작과 함께' if AUTOSTARTED else ''}"
                 f", 시세 자동 받기 {apppaths.auto_update_minutes():g}분, 배율 인식 {ocr.DPI_MODE})")
    if FIRST_RUN:  # 처음: 무엇이 돌고 어떻게 끄는지 안내 창으로 (글자 판독 문제는 그 창에 같이 나온다)
        guide.show(first=True)
        apppaths.set_state("welcomed", apppaths.VERSION)
        if notes:
            popup.show("\n\n".join(notes), sec=40)
    elif AUTOSTARTED:  # 윈도우와 같이 켜졌으면 조용히. 문제가 있을 때만 알린다
        if notes + no_ocr:
            popup.show("\n\n".join([intro()] + notes + no_ocr), sec=40)
    else:
        popup.show("\n\n".join([intro()] + notes + no_ocr), sec=40 if notes + no_ocr else SHOW_SEC)
    job = {}  # 판매글 작성(카큐 갱신)은 오래 걸려 따로 돈다. 도는 동안 {'start': 시작 시각, 'eta': 예상 초}
    threading.Thread(target=updater, args=(job,), daemon=True).start()
    if apppaths.UPDATE_URL:  # 주소가 비어 있으면 새 버전 확인 기능은 통째로 꺼져 있다 (접속 없음)
        threading.Thread(target=update_worker, daemon=True).start()

    def write_job():
        import sell
        try:
            ok, text = sell.write(matcher(), lock=match_lock)
            color = GREEN if ok else ORANGE
        except Exception:
            apppaths.log_exc("판매글 작성 오류")
            text, color = ("판매글을 만들지 못했습니다\n▶ 오류가 났습니다\n   자세한 내용은 기록 폴더의 logs 에 남겼습니다\n"
                           "판매 목록은 그대로 있습니다\n "), RED
        events.put(("sell_done", (text, color)))

    def hide():
        """화면을 찍기 전에 팝업을 치운다 (화면에서 실제로 사라질 때까지 잠깐 기다린다)."""
        popup.hide()
        root.update()
        time.sleep(0.06)

    scan_busy = threading.Event()  # 판독 중 (그동안 누른 시세 확인·담기는 쌓지 않고 버린다)

    def scan_job(kind, gen=0):
        """판독(2~3초)은 화면 처리와 따로 돈다 — 그동안 창이 멈추지 않고, 누른 키가 쌓이지 않게.
        화면을 만지는 일(찍기 전 팝업 숨기기, '읽는 중' 안내, 결과)은 events 로 화면 쪽에 부탁한다."""
        label = ("판매 목록에 담는 중…\n아이템을 읽고 있습니다 (2~3초)" if kind == "sell_add"
                 else "시세 확인 중…\n아이템을 읽고 있습니다 (2~3초)")

        def before():  # 찍기 직전: 팝업이 툴팁을 가리면 안 된다 → 화면 쪽이 숨길 때까지 기다린다
            ev = threading.Event()
            events.put(("_hide", ev))
            ev.wait(2)

        def after():
            events.put(("_reading", label))

        text, color = READ_FAIL, None
        try:
            if kind == "sell_add":
                import sell
                color = RED
                try:
                    analyze.last = None
                    text, _ = scan(before, after)
                    ok, text = sell.add(analyze.last, text, matcher()) if analyze.last else \
                        (False, sell.fail(text.split("\n")[0]))
                    color = GREEN if ok else ORANGE if ok is None else RED
                except Exception:
                    apppaths.log_exc("판매 목록 담기 오류")
                    text = "판매 목록에 담지 못했습니다\n▶ 오류가 났습니다\n   자세한 내용은 기록 폴더의 logs 에 남겼습니다\n "
            else:
                try:
                    text, _ = scan(before, after)
                except Exception:  # 한 번 실패해도 프로그램은 계속
                    apppaths.log_exc("시세 확인 오류")
                    text = READ_FAIL
                    if not ocr.available():
                        text = "한국어 글자 판독 기능이 없어 읽을 수 없습니다\n설치: " + ocr.OCR_HELP
        finally:
            events.put(("_scan_done", (text, color, gen)))

    scan_state = {"gen": 0, "began": 0.0}

    def start_scan(kind):
        if scan_busy.is_set():
            if time.time() - scan_state["began"] < SCAN_STUCK_SEC:
                return  # 읽는 중에 또 눌렀다 → 버린다 (예전엔 쌓였다가 마우스를 옮긴 뒤의 아이템을 읽었다)
            # 판독이 끝나지 않는다(윈도우 글자 판독이 멈춤 등) → 멈춘 것으로 보고 새로 읽는다. 늦게 온 옛 결과는 버린다
            apppaths.log(f"판독이 {SCAN_STUCK_SEC}초 넘게 끝나지 않음 → 멈춘 것으로 보고 새로 읽음")
        scan_state["gen"] += 1
        scan_state["began"] = time.time()
        scan_busy.set()
        threading.Thread(target=scan_job, args=(kind, scan_state["gen"]), daemon=True).start()

    def poll():
        again = True  # 끄는 경우만 False — 그 밖에는 어떤 오류가 나도 다음 처리를 예약한다 (안 그러면 단축키가 영영 먹통)
        try:
            if quit_event and winstall.k32.WaitForSingleObject(quit_event, 0) == 0:
                events.put(("quit", None))
            while True:
                kind, data = events.get_nowait()
                if kind == "quit":  # 끄기: 돌고 있는 시세 받기도 같이 멈춘다
                    if "sell" in sys.modules:
                        sys.modules["sell"].stop()
                    if TRAY:
                        TRAY.remove()
                    apppaths.log("끔")
                    again = False
                    root.destroy()
                    return
                if kind == "guide":
                    guide.show()
                elif kind in ("error", "info"):
                    popup.show(data)
                elif kind == "update":  # 새 버전 알림: 아이콘 옆 풍선말 (아이콘이 없으면 시세 창)
                    if TRAY is not None and TRAY.ok:
                        TRAY.balloon(apppaths.TITLE, data)
                    else:
                        popup.show(data)
                elif kind == "sell_done":
                    job.clear()
                    popup.show(data[0], data[1], sec=45)  # 다 됐다는 알림은 오래 띄워 둔다
                elif kind in ("sell_add", "sell_undo") and job:
                    import sell
                    popup.show(sell.running(time.time() - job["start"], job["eta"],
                                            "판매글 만드는 중이라 지금은 담거나 뺄 수 없습니다"), BLUE, sec=6)
                elif kind == "sell_undo":
                    import sell
                    ok, text = sell.undo()
                    popup.show(text, ORANGE if ok else RED)
                elif kind == "sell_write":
                    import sell
                    if job:
                        popup.show(sell.running(time.time() - job["start"], job["eta"]), BLUE, sec=6)
                    elif not sell.load():
                        popup.show(sell.EMPTY, RED)
                    else:
                        fetch = sell.will_fetch()  # 시세표가 새것이면 받지 않고 바로 쓴다 (몇 초)
                        job.update(start=time.time(), eta=sell.eta() if fetch else 5)
                        popup.show(sell.started(len(sell.load()), job["eta"], fetch), BLUE, sec=7)  # 안내 뒤 곧 닫힌다
                        threading.Thread(target=write_job, daemon=True).start()
                elif kind == "_hide":  # 판독 스레드가 찍기 직전에 부탁한다
                    try:
                        hide()
                    finally:
                        data.set()
                elif kind == "_reading":
                    if scan_busy.is_set():
                        popup.show(data, sec=30)
                elif kind == "_scan_done":
                    text, color, gen = data
                    if gen != scan_state["gen"]:  # 멈춘 줄 알고 버린 옛 판독이 늦게 끝났다 → 보이지 않는다
                        apppaths.log("늦게 끝난 옛 판독 결과는 버림")
                    else:
                        scan_busy.clear()
                        popup.show(text, color) if color else popup.show(text)
                elif kind == "sell_add":
                    start_scan("sell_add")
                else:
                    start_scan("price")
        except queue.Empty:
            pass
        except Exception:
            apppaths.log_exc("이벤트 처리 중 오류")
            try:
                popup.show(READ_FAIL)
            except Exception:
                apppaths.log_exc("오류 안내를 띄우지 못함")
        finally:
            if again:
                try:
                    root.after(50, poll)
                except tk.TclError:  # 창이 이미 없다
                    pass

    root.after(200, matcher)  # 시세표·이름 색인을 미리 읽어 첫 판독이 늦지 않게
    poll()
    root.mainloop()


if __name__ == "__main__":
    main()
