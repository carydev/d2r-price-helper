"""파일 위치와 설정을 한 곳에서 정한다. 게임 폴더·모드 폴더는 어디서도 읽지 않는다.

- 개발(소스로 실행): 저장소 폴더를 그대로 쓴다.
- 배포판(exe): 프로그램에 든 읽기 전용 파일은 RES, 쓰는 파일은 %LOCALAPPDATA%/D2RPriceHelper (HOME).
"""
import datetime
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

APP = "D2RPriceHelper"
TITLE = "D2R 시세 도우미"
VERSION = "0.9.0"
# 새 버전 알림: 하루 한 번 이 주소의 작은 JSON {"latest": "0.9.1", "min_supported": "0.9.0", "message": "...", "url": "https://..."} 를 읽는다.
# 빈 문자열이면 이 기능은 꺼져 있고 어떤 접속도 하지 않는다. 자동 설치는 하지 않는다.
# 공개 저장소(2026-12-17 사용자가 만듦) 맨 위의 update.json — 새 버전을 릴리스에 올릴 때 그 파일의 latest 를 같이 올린다.
UPDATE_URL = "https://raw.githubusercontent.com/carydev/d2r-price-helper/main/update.json"
RELEASES = "https://github.com/carydev/d2r-price-helper/releases/latest"
ISSUES = "https://github.com/carydev/d2r-price-helper/issues"  # 잘못 읽음·오류 신고 받는 곳 (2차 리뷰 안내 #7·#14)
SOURCE_SITE = "chaoscube.co.kr"  # 거래 자료 출처 (안내에 사이트 주소를 적는다, H 비교-6)
UPDATE_EVERY = 24 * 3600
FROZEN = bool(getattr(sys, "frozen", False))
# 테스트용: 이 환경 변수에 폴더를 주면 설치 위치·자료 위치·윈도우 등록 이름이 모두 그 안/다른 이름으로 간다 (실제 설치와 안 섞임)
SANDBOX = os.environ.get("D2R_PRICE_SANDBOX") or None
APP_ID = APP + ("-test" if SANDBOX else "")  # 윈도우에 등록하는 이름 (자동 시작 값, 제거 목록, 중복 실행 표식)
LOCAL = Path(SANDBOX) / "LocalAppData" if SANDBOX else \
    Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
if FROZEN:
    RES = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    HOME = LOCAL / APP
else:
    RES = HOME = Path(__file__).resolve().parent.parent
DATA = HOME / "data"   # 바뀌는 파일: 수집 DB, 시세표, 판매 목록, 캡처 기록
DICT = RES / "data"    # 안 바뀌는 사전: 게임 아이템 이름, 카오스큐브 사전 (프로그램에 들어 있다)
SETTINGS = HOME / "settings.json"
LOGS = HOME / "logs"
TOOLS = ("collect", "history")  # exe 안에서 --tool 로 돌릴 수 있는 것
SEEDED = ("history.json", "chaoscube.sqlite")  # 배포판 첫 실행 때 사용자 폴더에 풀어 주는 초기 데이터

DEFAULTS = {
    "_도움말": [
        "이 파일은 메모장으로 고쳐 저장한 뒤 프로그램을 다시 켜면 적용됩니다. 콜론(:) 뒤의 값만 바꾸고 따옴표·쉼표는 그대로 두세요 (true = 켜기, false = 끄기).",
        "hotkeys 의 이름: price = 시세 보기, sell_add = 판매 목록에 담기, sell_undo = 방금 담은 것 빼기, sell_write = 판매글 만들기.",
        "hotkeys: 조합키(Alt, Ctrl, Shift, Win) + 글쇠. 예: Alt+Q, Ctrl+Shift+F1, F9. 바꾼 뒤 프로그램을 다시 켜야 적용됩니다.",
        "hotkeys_only_in_game: true 면 게임 창이 앞에 있을 때만 단축키가 동작합니다(다른 프로그램의 같은 단축키를 가로채지 않음).",
        "captures: 판독 기록 저장 방식. tooltip = 툴팁 조각만(읽기 실패 때만 전체 화면), full = 항상 전체 화면, off = 저장 안 함.",
        "keep_captures / keep_failed_screens: 남겨 둘 기록 개수 / 그중 전체 화면 개수. 넘으면 오래된 것부터 지웁니다.",
        "auto_update: true 면 켜져 있는 동안 카오스큐브에서 시세를 스스로 받아 옵니다 (알림 영역 아이콘 메뉴에서도 켜고 끕니다).",
        "auto_update_minutes: 시세를 스스로 갱신하는 간격(분). 10분보다 짧게 적어도 10분마다 받습니다 (카오스큐브에 부담을 주지 않게).",
    ],
    "hotkeys": {"price": "Alt+Q", "sell_add": "Alt+A", "sell_undo": "Alt+S", "sell_write": "Alt+D"},
    "hotkeys_only_in_game": True,
    "captures": "tooltip",
    "keep_captures": 30,
    "keep_failed_screens": 10,
    "auto_update": True,
    "auto_update_minutes": 30,
}
MOD_BITS = {"ALT": 0x1, "CTRL": 0x2, "CONTROL": 0x2, "SHIFT": 0x4, "WIN": 0x8}
VK = {**{str(i): 0x30 + i for i in range(10)}, **{chr(c): c for c in range(0x41, 0x5B)},
      **{f"F{i}": 0x6F + i for i in range(1, 13)}, "`": 0xC0, "TAB": 0x09, "SPACE": 0x20, "INSERT": 0x2D,
      "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD,
      ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF}
_settings = None
_broken = False  # settings.json 이 깨져 있어 못 읽었는가 (그 위에 덮어쓰기 전에 사본을 남긴다)
warnings = []  # 설정을 읽다 생긴 문제 (시작할 때 팝업으로 알린다)
# 새 버전 확인 결과. 시세 창 쪽에서 update_required 가 True 면 시세 대신 '새 버전을 받아 주세요'를 보여 줄 수 있다
update_required = False  # 이 버전이 최소 지원 버전(min_supported)보다 낮다
update_latest = ""       # 서버가 알려 준 최신 버전 (모르면 빈 문자열)
update_message = ""      # 서버가 알려 준 안내문
update_page = ""         # 서버가 알려 준 내려받기 주소 (https 만)


def tool_cmd(name, *args):
    """수집·계산 도구 하나를 따로 실행하는 명령. 배포판은 exe 자신을 --tool 로 다시 부른다."""
    if FROZEN:
        return [sys.executable, "--tool", name, *args]
    return [sys.executable, str(RES / "tools" / f"{name}.py"), *args]


def ro_uri(path):
    """읽기 전용 SQLite 주소. 사용자 폴더 이름에 '#'·'%'·'?'·띄어쓰기가 있어도 되게 퍼센트 인코딩한다
    (그냥 f"file:{경로}" 로 열면 '#' 뒤가 잘려 엉뚱한 파일을 연다)."""
    return Path(path).resolve().as_uri() + "?mode=ro"


def _sqlite_ok(path):
    """sqlite 파일이 온전한가: 머리글이 맞고, 머리글이 말하는 크기만큼 파일이 있고, 열어서 목록을 읽을 수 있다.
    '깨짐'은 파일 내용으로 확실할 때만이다. 잠김·백신이 잠깐 쥠·디스크 일시 오류처럼 읽지 못한 것은 깨진 게 아니다
    (깨졌다고 보면 사용자가 모은 DB를 치우고 처음 자료로 바꾼다 — 2차 리뷰 설치 #14)"""
    try:
        for tail in ("-journal", "-wal"):  # 쓰다 끊긴 흔적: 다음에 열 때 sqlite 가 스스로 되돌린다. 깨졌다고 보면 안 된다
            if path.with_name(path.name + tail).exists():
                return True
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(100)
    except OSError:
        return True  # 읽지 못했다 → 알 수 없다. 그대로 둔다 (다음 시작 때 다시 본다)
    if len(head) < 100 or head[:16] != b"SQLite format 3\x00":
        return False
    page = int.from_bytes(head[16:18], "big") or 65536
    pages = int.from_bytes(head[28:32], "big")
    valid = head[24:28] == head[92:96]  # 머리글의 쪽 수는 이 두 값이 같을 때만 믿을 수 있다
    if valid and pages and size < pages * page:
        return False
    try:
        db = sqlite3.connect(ro_uri(path), uri=True, timeout=5)
        try:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            db.close()
    except sqlite3.DatabaseError as ex:  # 'file is not a database'·'malformed' 만 깨짐. 잠김·디스크 I/O 오류는 아니다
        return not any(w in str(ex) for w in ("not a database", "malformed", "corrupt"))
    except OSError:
        return True
    return True


def _json_ok(path):
    try:
        return isinstance(json.loads(path.read_bytes().decode("utf-8-sig")), dict)
    except (OSError, ValueError):
        return False


def _seeded_ok(path):
    return _sqlite_ok(path) if path.suffix == ".sqlite" else _json_ok(path)


def json_format(path):
    """거래 자료(history.json)의 형식 번호 (맨 앞 몇 글자만 읽는다). 번호가 없으면 1, 못 읽으면 None."""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(200)
    except (OSError, ValueError):
        return None
    m = re.search(r'"format"\s*:\s*(\d+)', head)
    return int(m.group(1)) if m else 1


def seed(repair=True):
    """쓸 폴더를 만들고, 배포판이면 프로그램에 든 초기 시세·수집 DB를 사용자 폴더에 푼다.
    이미 있으면 그대로 두되, 잘리거나 깨져 못 읽는 것은 다시 푼다(repair — 프로그램을 켤 때만. 30분마다 도는
    도구 실행이 쓰는 중인 DB를 깨졌다고 보고 바꾸지 않게). 풀 때는 옆에 다 쓴 뒤 이름을 바꾼다
    (도중에 끊겨도 반쪽짜리 파일이 제 이름으로 남지 않는다)."""
    DATA.mkdir(parents=True, exist_ok=True)
    if not FROZEN:
        return
    (HOME / "docs").mkdir(exist_ok=True)  # 시세 계산이 사람이 읽는 표도 같이 쓴다
    for name in SEEDED:
        src, dst = DICT / name, DATA / name
        if not src.exists():
            continue
        # 형식이 바뀐 새 버전으로 덮어 설치한 첫 실행: 옛 형식의 거래 자료는 새 팝업이 못 쓴다 → 설치 파일에 든 자료로 바꾼다
        # (그대로 두면 다시 계산이 끝날 때까지 '거래 자료 없음' — 2차 리뷰 I9). 바꾼 자료는 만든 때 시각이라 곧 새로 받는다
        stale = repair and name == "history.json" and dst.exists() and json_format(src) not in (None, json_format(dst))
        if dst.exists() and not stale:
            if not repair or _seeded_ok(dst):
                continue
            log(f"처음 자료 {name} 이(가) 깨져 있어 다시 풀어 줍니다")
        elif stale:
            log(f"거래 자료 형식이 바뀌어(형식 {json_format(dst)} → {json_format(src)}) 설치 파일에 든 자료로 바꿉니다")
        tmp = dst.with_name(dst.name + ".seeding")
        try:
            shutil.copyfile(src, tmp)
            if name == "history.json":
                # 파일 시각을 '시세를 만든 때'로 맞춘다. 풀어 놓은 시각(지금)으로 두면 오래된 시세를 새것으로 알고 갱신을 미룬다
                try:
                    made = time.mktime(time.strptime(json.loads(tmp.read_text(encoding="utf-8"))["generated"][:16],
                                                     "%Y-%m-%d %H:%M"))  # 예: '2026-11-29 01:03'
                    os.utime(tmp, (made, made))
                except (KeyError, ValueError, OSError):
                    pass
            if dst.exists() and not stale:  # 깨진 것은 지우지 않고 옆으로 치운다 (잘못 판단했어도 잃지 않게)
                os.replace(dst, dst.with_name(dst.name + ".bad"))
            os.replace(tmp, dst)
        except OSError as ex:
            log(f"처음 자료 {name} 을(를) 풀지 못함: {ex}")
            try:
                tmp.unlink()
            except OSError:
                pass


CAPTURE_MODES = ("tooltip", "full", "off")
_BOOLS = ("hotkeys_only_in_game", "auto_update")
_INTS = {"keep_captures": (1, 1000), "keep_failed_screens": (1, 1000)}
_NUMS = {"auto_update_minutes": (0, 7 * 24 * 60)}  # 0 = 안 받음


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _sanitize(user, cfg):
    """settings.json 에서 읽은 항목을 형식 검사해 cfg 에 넣는다. 틀린 것은 기본값을 두고 알림(warnings)만 남긴다."""
    def bad(key, default):
        warnings.append(f"설정 '{key}' 의 값이 올바르지 않아 기본값({default})으로 실행합니다.\n{SETTINGS}")

    for key, v in user.items():
        d = DEFAULTS.get(key)
        if key == "hotkeys":
            if not isinstance(v, dict):
                bad(key, "Alt+Q 등")
                continue
            for name, text in v.items():
                if name in d and not isinstance(text, str):
                    bad(f"hotkeys.{name}", d[name])
                else:
                    cfg["hotkeys"][name] = text
        elif key in _BOOLS:
            if isinstance(v, bool):
                cfg[key] = v
            else:
                bad(key, "true" if d else "false")
        elif key in _INTS:
            lo, hi = _INTS[key]
            if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
                cfg[key] = v
            else:
                bad(key, d)
        elif key in _NUMS:
            lo, hi = _NUMS[key]
            if _is_num(v) and math.isfinite(v) and lo <= v <= hi:
                cfg[key] = v
            else:
                bad(key, d)
        elif key == "captures":
            if isinstance(v, str) and v in CAPTURE_MODES:
                cfg[key] = v
            else:
                bad(key, d + " — tooltip, full, off 중 하나")
        else:
            cfg[key] = v  # 모르는 항목(도움말 등)은 그대로 둔다


def settings():
    """settings.json + 기본값. 파일이 없으면 기본값으로 만든다. 틀린 항목은 항목별로 기본값을 쓰고 warnings 에 알린다."""
    global _settings, _broken
    if _settings is None:
        cfg = json.loads(json.dumps(DEFAULTS))
        try:
            if SETTINGS.exists():
                user = json.loads(SETTINGS.read_bytes().decode("utf-8-sig"))
                if not isinstance(user, dict):
                    raise ValueError("맨 바깥이 { } 가 아님")
                _sanitize(user, cfg)
            else:
                SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                SETTINGS.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as ex:
            _broken = SETTINGS.exists()
            log(f"설정 파일을 읽지 못함: {ex!r}")
            warnings.append("설정 파일(settings.json)을 읽지 못해 기본값으로 실행합니다.\n"
                            f"쉼표·따옴표·괄호가 틀리지 않았는지 확인해 주세요: {SETTINGS}")
        _settings = cfg
    return _settings


def write_text(path, text):
    """파일을 통째로 바꿔 쓴다: 옆에 다 쓴 뒤 이름을 바꾼다. 쓰는 도중 꺼져도 반쯤 쓰인 파일이 남지 않는다."""
    path = Path(path)
    # 임시 파일 이름은 쓰는 쪽마다 다르게 (두 스레드가 같은 파일을 동시에 쓰면 서로의 임시 파일을 옮겨 버렸다)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # 다른 쪽이 마침 읽고 있다 → 잠깐 뒤 다시
            if attempt == 19:
                raise
            time.sleep(0.1)


def save_setting(key, value):
    """설정 한 항목을 바꿔 settings.json 에 적는다 (프로그램 메뉴에서 켜고 끄는 것들)."""
    global _broken
    settings()[key] = value  # 지금 돌고 있는 프로그램에도 바로
    cfg, disk_bad = None, _broken
    if not _broken and SETTINGS.exists():
        # 켜 둔 동안 사용자가 설정 파일을 고쳤을 수 있다(메뉴 '설정 파일 열기') → 지금 파일을 다시 읽어
        # 이 항목 하나만 바꾼다. 켤 때 읽어 둔 것으로 통째로 덮으면 방금 고친 단축키 등이 사라진다.
        try:
            disk = json.loads(SETTINGS.read_bytes().decode("utf-8-sig"))
            if isinstance(disk, dict):
                cfg = disk
            else:
                disk_bad = True
        except ValueError:
            disk_bad = True
        except OSError:
            pass
    if cfg is None:
        cfg = dict(settings())
    cfg[key] = value
    cfg["_도움말"] = DEFAULTS["_도움말"]
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        if disk_bad and SETTINGS.exists():
            # 못 읽는 설정 파일 위에 덮어쓰기 전에 사본을 남긴다 (사용자가 적어 둔 것을 잃지 않게)
            shutil.copyfile(SETTINGS, SETTINGS.with_name("settings.json.bad"))
            _broken = False
        write_text(SETTINGS, json.dumps(cfg, ensure_ascii=False, indent=2))
    except OSError as ex:
        log(f"설정을 저장하지 못함: {ex}")


def auto_update_minutes():
    """시세를 스스로 받는 간격(분). 꺼져 있으면 0."""
    cfg = settings()
    try:
        minutes = float(cfg.get("auto_update_minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    if 0 < minutes < MIN_UPDATE_MINUTES:  # 너무 잦게 받으면 카오스큐브에 부담 → 막힌다
        minutes = MIN_UPDATE_MINUTES
    return minutes if cfg.get("auto_update", True) and minutes > 0 else 0


MIN_UPDATE_MINUTES = 10


def state(key, default=None):
    """프로그램이 기억해 두는 것 (data/state.json). 예: 처음 켰을 때 안내를 보여 줬는가."""
    try:
        return json.loads((DATA / "state.json").read_text(encoding="utf-8")).get(key, default)
    except (OSError, ValueError):
        return default


def set_state(key, value):
    try:
        cur = json.loads((DATA / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur[key] = value
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        write_text(DATA / "state.json", json.dumps(cur, ensure_ascii=False))
    except OSError as ex:
        log(f"상태를 저장하지 못함: {ex}")


def parse_hotkey(text):
    """'Alt+Q' → (조합 비트, 글쇠 코드, 표시 이름). 모르는 표기면 None."""
    parts = [p for p in str(text).replace(" ", "").split("+") if p]
    if not parts:
        return None
    mods, names = 0, []
    for p in parts[:-1]:
        bit = MOD_BITS.get(p.upper())
        if not bit:
            return None
        mods |= bit
        names.append("Ctrl" if bit == 0x2 else p.capitalize())
    key = parts[-1].upper()
    if key not in VK:
        return None
    return mods, VK[key], "+".join(names + [key if len(key) <= 3 else key.capitalize()])


def hotkeys():
    """{기능: (조합 비트, 글쇠 코드, 표시 이름)}. 잘못 적혔거나 겹치는 것은 기본값으로 돌린다. 형식이 틀려도 죽지 않는다."""
    given = settings().get("hotkeys")
    if not isinstance(given, dict):
        given = {}
    out, used, bad = {}, set(), []
    for kind, default in DEFAULTS["hotkeys"].items():  # 1) 사용자가 적은 것 중 쓸 수 있는 것부터 자리를 잡는다
        raw = given.get(kind, default)
        hk = parse_hotkey(raw) if isinstance(raw, str) else None
        if hk is None or hk[:2] in used:
            bad.append((kind, raw))
            continue
        used.add(hk[:2])
        out[kind] = hk
    for kind, raw in bad:  # 2) 못 쓰는 것은 기본값으로, 기본값도 이미 쓰였으면 남는 조합으로 (대신한 것끼리 겹치지 않게, H-25)
        for cand in (DEFAULTS["hotkeys"][kind], *SPARE_HOTKEYS):
            hk = parse_hotkey(cand)
            if hk and hk[:2] not in used:
                break
        used.add(hk[:2])
        out[kind] = hk
        warnings.append(f"설정의 단축키 '{raw}' 를 쓸 수 없어(없는 글쇠이거나 다른 기능과 겹침) {hk[2]} 로 대신합니다.\n"
                        f"바꾸려면 settings.json 의 hotkeys → {kind} 를 고치고 프로그램을 다시 켜세요.")
    return {kind: out[kind] for kind in DEFAULTS["hotkeys"]}


SPARE_HOTKEYS = ("Alt+Z", "Alt+X", "Alt+C", "Alt+V", "Ctrl+Alt+Q", "Ctrl+Alt+A", "Ctrl+Alt+S", "Ctrl+Alt+D")


# 거래 글 제목 속 배틀태그(이름#1234). 남의 아이디(먹튀 고발 글 등)를 팝업·설치 파일에 퍼뜨리지 않게 가린다
# (배틀태그는 글자로 시작한다 — '30#2000' 같은 숫자 표기는 건드리지 않는다. 2026-12-13 29.8만 건 중 1건)
BATTLETAG = re.compile(r"(?<![0-9A-Za-z가-힣])[A-Za-z가-힣][0-9A-Za-z가-힣]{1,11}#\d{4,6}(?!\d)")


def mask_ids(title):
    return BATTLETAG.sub("(아이디 가림)", title or "")


def log(msg):
    try:  # 로그를 못 남겨도 부른 쪽은 계속 돈다
        print(time.strftime("[%Y-%m-%d %H:%M:%S]"), msg, flush=True)
    except Exception:
        pass


def log_exc(where):
    """지금 처리 중인 예외를 자세히(트레이스백까지) 로그에 남긴다. 화면에는 이 내용을 보이지 않는다."""
    log(f"{where}\n{traceback.format_exc()}")


def fatal(msg, ex=None):
    """시작 단계에서 죽을 때: 로그에 남기고 한국어 창으로 알린다 (창 없는 프로그램이 말없이 사라지지 않게)."""
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "overlay.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + f"시작하지 못함: {msg}\n")
            if ex is not None:
                f.write("".join(traceback.format_exception(type(ex), ex, ex.__traceback__)))
    except OSError:
        pass
    if os.environ.get("D2R_PRICE_TEST") or SANDBOX:  # 자동 테스트 중에는 창을 띄우지 않는다
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"{msg}\n\n자세한 내용은 이 폴더의 logs 안 overlay.log 에 있습니다:\n{HOME}\n\n"
                                               f"문의·신고: {ISSUES.replace('https://', '')}", TITLE, 0x10)
    except Exception:
        pass


class _RollingLog:
    """로그 파일. 쓰는 중에도 1MB 가 넘으면 <이름>.old.log 로 넘기고 새로 쓴다
    (켜 둔 채 몇 주씩 돌아도 끝없이 커지지 않게 — 예전엔 켤 때 한 번만 봤다)."""
    LIMIT = 1_000_000
    encoding = "utf-8"

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.retry_at = 0.0  # 넘기기(이름 바꾸기)가 막혔으면 이 시각까지 다시 시도하지 않는다
        self.f = open(path, "a", encoding="utf-8", buffering=1)

    def write(self, s):
        """절대 예외를 내지 않는다: 로그가 막혀도(백신 잠금·디스크 가득) 부른 쪽(단축키·갱신 스레드)이 죽지 않게."""
        with self.lock:
            try:
                if self.f is None or self.f.closed:  # 지난번에 다시 열지 못했다 → 지금 다시
                    self.f = open(self.path, "a", encoding="utf-8", buffering=1)
                self.f.write(s)
                if self.f.tell() > self.LIMIT and time.time() >= self.retry_at:
                    self.f.close()
                    try:
                        self.path.replace(self.path.with_name(self.path.stem + ".old.log"))
                    except OSError:  # 옛 로그를 누가 열어 두었다 → 몇 분 뒤에 다시 (매 줄마다 닫고 열지 않게)
                        self.retry_at = time.time() + 300
                    self.f = open(self.path, "a", encoding="utf-8", buffering=1)
            except Exception:
                try:
                    if self.f is not None:
                        self.f.close()
                except Exception:
                    pass
                self.f = None
            return len(s)

    def reconfigure(self, **kw):
        """도구(collect·history)가 첫 줄에 sys.stdout.reconfigure(utf-8) 를 부른다 — 이 로그는 원래 utf-8 이라 할 일 없음
        (없으면 창 없는 exe 를 출력 연결 없이 --tool 로 부를 때 바로 죽었다, 12-18 실제 설치 테스트)."""

    def flush(self):
        with self.lock:
            try:
                if self.f is not None:
                    self.f.flush()
            except Exception:
                pass

    def isatty(self):
        return False


def setup_logging(name="overlay"):
    """창 없이 도는 프로그램(pythonw·exe)은 오류가 화면에 안 보인다 → logs/<name>.log 에 남긴다."""
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / f"{name}.log"
    try:
        if path.exists() and path.stat().st_size > _RollingLog.LIMIT:  # 1MB 넘으면 넘기고 시작
            path.replace(path.with_name(f"{name}.old.log"))
    except OSError:
        pass
    f = _RollingLog(path)
    if sys.stdout is None or FROZEN:
        sys.stdout = f
    if sys.stderr is None or FROZEN:
        sys.stderr = f

    def hook(etype, value, tb):
        f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + "".join(traceback.format_exception(etype, value, tb)))

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
    global _crash_file
    try:  # 파이썬 밖에서 죽는 경우(onnxruntime·OCR 등)에도 흔적을 남긴다
        import faulthandler
        _crash_file = open(LOGS / f"{name}.crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=_crash_file)
    except Exception:
        pass
    return hook


_crash_file = None


# ---------- 새 버전 알림 (UPDATE_URL 이 비어 있으면 아무것도 하지 않는다) ----------
KST = datetime.timezone(datetime.timedelta(hours=9), "KST")


def kst_stamp(ts=None, fmt="%Y-%m-%dT%H:%M:%S"):
    """유닉스 시각 → 한국 시간 글자. 카오스큐브 글의 시각이 한국 시간이라, PC 시간대가 한국이 아니어도
    '최근 14일'·'30일 지난 글' 같은 기간을 맞게 자르려고 (1차 T1)."""
    return datetime.datetime.fromtimestamp(time.time() if ts is None else ts, KST).strftime(fmt)


def version_tuple(text):
    """'0.9.1' → (0, 9, 1). 읽을 수 없으면 None."""
    nums = re.findall(r"\d+", str(text or ""))
    return tuple(int(n) for n in nums[:4]) if nums else None


def _fetch_update_info(url):
    """작은 JSON 한 개를 짧은 제한 시간으로 받는다. https 만."""
    if not url.lower().startswith("https://"):
        raise ValueError("https 주소가 아님")
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP}/{VERSION}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as res:
        data = json.loads(res.read(65536).decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("JSON 모양이 다름")
    return data


def _apply_update(info):
    """받은 안내(또는 저장해 둔 것)를 전역 값에 반영한다. → 이 버전보다 새 버전이 있는가"""
    global update_required, update_latest, update_message, update_page
    latest, minimum = info.get("latest"), info.get("min_supported")
    update_latest = latest if isinstance(latest, str) and version_tuple(latest) else ""
    msg, page = info.get("message"), info.get("url")
    update_message = msg[:200] if isinstance(msg, str) else ""
    update_page = page if isinstance(page, str) and page.startswith("https://") else ""
    mine, floor = version_tuple(VERSION), version_tuple(minimum) if isinstance(minimum, str) else None
    update_required = bool(floor and mine < floor)
    return bool(update_latest and mine < version_tuple(update_latest))


def board_override():
    """새 버전 안내(update.json)에 적힌 거래 게시판 이름 — 카오스큐브가 게시판 주소를 바꿔도 새 버전 없이 따라가게 (O-01).
    적혀 있지 않거나 모양이 이상하면 None (프로그램에 든 기본 게시판을 쓴다)."""
    info = state("update_info")
    board = info.get("board") if isinstance(info, dict) else None
    return board if isinstance(board, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{3,79}", board) else None


def update_check(fetch=None, now=None):
    """하루에 한 번 새 버전 안내를 확인한다 (배경 스레드에서 부른다). 알릴 새 버전이 있으면 알림 글을, 아니면 None.
    같은 새 버전은 한 번만 알린다. 접속에 실패해도 그날은 다시 시도하지 않는다 (게시판 서버에 부담 주지 않게)."""
    if not UPDATE_URL:
        return None
    now = time.time() if now is None else now
    last, info = state("update_checked", 0), state("update_info")
    if not isinstance(last, (int, float)) or last > now or now - last >= UPDATE_EVERY or not isinstance(info, dict):
        try:
            info = (fetch or _fetch_update_info)(UPDATE_URL)
            set_state("update_info", info)
        except Exception as ex:
            log(f"새 버전 확인 실패: {ex!r}")
            info = info if isinstance(info, dict) else None
        set_state("update_checked", now)
    if not isinstance(info, dict):
        return None
    newer = _apply_update(info)
    if not newer or state("update_notified") == update_latest:
        return None
    set_state("update_notified", update_latest)
    where = (update_page or RELEASES).replace("https://", "")
    return (f"새 버전 {update_latest} 이(가) 나왔습니다" + (f" · {update_message}" if update_message else "")
            + (f"\n받는 곳: {where}" if where else ""))[:250]  # 풍선말은 255자까지
