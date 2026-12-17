"""배포용 설치 파일(exe 한 개)을 만든다. 개발용.

사용:  python tools/dev/build_exe.py
결과:  dist/D2RPriceHelper-Setup.exe — 이 파일 하나만 주면 된다.
       받은 사람이 실행하면 프로그램을 사용자 폴더에 풀고, 윈도우에 등록(앱 목록·시작 메뉴·자동 시작)하고, 바로 켠다.
       파이썬도 게임 모드도 필요 없다. 지울 때는 윈도우 설정 → 앱 → 제거.

만드는 순서
  1. 프로그램 폴더 build/app/D2RPriceHelper  (본체 exe + 파이썬 실행 환경 + 사전 + 지금 시점 거래 자료·수집 DB 사본)
  2. 그 폴더를 묶음 build/payload/payload.tar.xz 로 압축
  3. 묶음 + 설치기(tools/installer/setup_main.py) → dist/D2RPriceHelper-Setup.exe

안에 넣는 것
- 프로그램(오버레이 + 수집·계산 도구), 파이썬 실행 환경
- 사전: 게임 아이템 이름(data/game-names.json), 카오스큐브 아이템 사전, 은어 사전(tools/aliases.json)
- 옵션 범위표(data/item-stats.json, 게임 원본에서 뽑은 유니크·세트·룬워드 옵션 범위)
- 지금 시점의 거래 자료(history.json)와 수집 DB 사본 (받자마자 내역이 보이고, 이후 프로그램이 스스로 이어서 받는다)
넣지 않는 것: 판매 목록, 캡처, 로그, 다른 수집기(reddit·purediablo), 게임 모드에 딱지 붙이는 도구(build_mod).
"""
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import apppaths  # noqa: E402

BUILD = ROOT / "build"
SEED = BUILD / "seed" / "data"
APPDIR = BUILD / "app"
PAYLOAD = BUILD / "payload"
ICON = ROOT / "assets" / "icon.ico"
NAME = apppaths.APP
SETUP = f"{NAME}-Setup"
STATIC = ["game-names.json", "dict-fast-item-list.json", "dict-base-items.json", "item-stats.json"]
PRICES = ["history.json"]  # 4가지 분류 + 실제 낙찰 내역 (2026-12-09부터 옛 시세표 5개 대신)
# 설치 파일 속 거래 DB 에 있어도 되는 표와 칸 (공개 거래 목록에 보이는 것만 — 글쓴이·입찰자 아이디는 받지 않는다)
SEED_TABLES = {"auction": sorted(["id", "board", "title", "kind", "status", "start_price", "now_price", "instant_price",
                                  "bids", "start_date", "end_date", "fetched_at"]),
               "gap": sorted(["low_id", "run"])}
FORBIDDEN = ("reddit", "purediablo", "build_mod", "sell_list", "sell_history", "captures", "corpus", ".env", "daily")
HEAVY = ("matplotlib", "pandas", "scipy", "IPython", "pytest", "curl_cffi", "requests", "PyQt5", "PySide6",
         "sympy", "rapidocr",  # onnxruntime 은 sympy 없이 돈다 (도구 기능에서만 씀). rapidocr 는 모델 받을 때만 썼다
         # 아래는 numpy·logging 이 '있으면 쓰는' 선택 부품이라 이 PC 에 깔려 있으면 딸려 들어왔다 (2026-12-13 확인):
         # psutil(numpy.testing), yaml(numpy.__config__.show), charset_normalizer(numpy.f2py),
         # pyreadline3(readline), win32evtlog 등(logging.handlers 의 NT 이벤트 로그). 이 프로그램은 하나도 안 쓴다
         "psutil", "yaml", "charset_normalizer", "pyreadline3", "readline",
         "win32evtlog", "win32evtlogutil", "win32api", "win32con", "pywintypes",
         "win32pdh")  # numpy.testing 이 메모리 재기에 있으면 쓴다 (pywintypes39.dll 까지 딸려 온다)
# 제3자 고지: 묶음에 들어가는 부품 → 라이선스 원문을 가진 배포 이름 (write_notices). 새 부품이 생기면 빌드가 알려 준다
NOTICE_DISTS = {"numpy": "numpy", "numpy.libs": "numpy", "cv2": "opencv-python-headless", "PIL": "Pillow",
                "winsdk": "winsdk", "onnxruntime": "onnxruntime"}
NOT_PACKAGES = {"data", "assets", "models", "tools", "_tcl_data", "_tk_data", "tcl8"}  # 우리 자료·Tcl/Tk 자료 폴더
# _internal 맨 위에 놓여도 되는 낱개 파일: 파이썬 본체·표준 확장 모듈과 그 DLL(고지는 파이썬 LICENSE·아래 EXTRA_NOTICES),
# Microsoft 런타임. 여기 없는 .dll·.pyd 가 묶이면 빌드가 멈춘다
KNOWN_LOOSE = re.compile(r"(?i)^(python3\d*\.dll|_\w+\.pyd|pyexpat\.pyd|select\.pyd|unicodedata\.pyd|winsound\.pyd"
                         r"|libcrypto-[\w]+\.dll|libssl-[\w]+\.dll|libffi-\d+\.dll|sqlite3\.dll|tcl86t\.dll|tk86t\.dll"
                         r"|vcruntime140(_1)?\.dll|msvcp140(_\d)?\.dll|ucrtbase\.dll|api-ms-win-[\w-]+\.dll)$")
EXTRA_NOTICES = """Expat XML parser (Python pyexpat)
Copyright (c) 1998-2000 Thai Open Source Software Center Ltd and Clark Cooper
Copyright (c) 2001-2019 Expat maintainers

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of
the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

zlib (Python zlib module)
Copyright (C) 1995-2017 Jean-loup Gailly and Mark Adler

This software is provided 'as-is', without any express or implied warranty. In no event will the authors be held
liable for any damages arising from the use of this software. Permission is granted to anyone to use this software
for any purpose, including commercial applications, and to alter it and redistribute it freely, subject to the
following restrictions: 1. The origin of this software must not be misrepresented; you must not claim that you wrote
the original software. If you use this software in a product, an acknowledgment in the product documentation would be
appreciated but is not required. 2. Altered source versions must be plainly marked as such, and must not be
misrepresented as being the original software. 3. This notice may not be removed or altered from any source
distribution.

SQLite (sqlite3.dll) and xz / liblzma (Python _lzma module) are in the public domain.

Microsoft Visual C++ runtime (vcruntime140*.dll, msvcp140*.dll) and the Universal C Runtime (ucrtbase.dll,
api-ms-win-*.dll) are Microsoft redistributable files, included as permitted by the Visual Studio redistribution terms.
"""
VERSION_INFO = """# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041204B0', [
      StringStruct('CompanyName', 'D2R Price Helper'),
      StringStruct('FileDescription', '{desc}'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', '{title}'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [0x0412, 1200])])
  ]
)
"""

sys.stdout.reconfigure(encoding="utf-8")


def make_icon():
    """알림 영역·exe 아이콘: 어두운 바탕에 금색 '시'."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 247, 247), radius=48, fill=(24, 22, 18, 255), outline=(212, 175, 85, 255), width=14)
    font = ImageFont.truetype("C:/Windows/Fonts/malgunbd.ttf", 170)
    box = d.textbbox((0, 0), "시", font=font)
    d.text(((256 - box[2] - box[0]) / 2, (256 - box[3] - box[1]) / 2), "시", font=font, fill=(232, 196, 104, 255))
    ICON.parent.mkdir(parents=True, exist_ok=True)
    img.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])


def make_seed():
    """프로그램에 넣을 데이터 폴더를 새로 만든다."""
    shutil.rmtree(SEED, ignore_errors=True)
    SEED.mkdir(parents=True)
    for name in STATIC + PRICES:
        shutil.copyfile(ROOT / "data" / name, SEED / name)
    # 수집 DB는 쓰는 중일 수 있어 사본을 뜬다 (빈 공간을 뺀 깨끗한 파일)
    db = sqlite3.connect(apppaths.ro_uri(ROOT / 'data' / 'chaoscube.sqlite'), uri=True, timeout=120)
    db.execute("VACUUM INTO ?", (str(SEED / "chaoscube.sqlite"),))
    db.close()
    # 거래 글 제목에 연락처(전화·오픈채팅·주소)가 섞여 있으면 설치 파일로 퍼진다 → 있으면 멈춘다 (2026-12-13: 29.8만 건 중 0건)
    contact = __import__("re").compile(r"01[016789][-. ]?\d{3,4}[-. ]?\d{4}|open\.kakao|오픈\s*(톡|채팅)|카톡\s*[:：]?\s*\w{3,}"
                                       r"|https?://|discord\.gg", __import__("re").I)
    seed = sqlite3.connect(SEED / "chaoscube.sqlite")
    # 설치 파일에 들어가는 표·칸은 정해 둔 것뿐이어야 한다 (판매자 아이디 같은 칸이 나중에 생겨도 조용히 퍼지지 않게, O-14)
    shape = {t: sorted(r[1] for r in seed.execute(f"PRAGMA table_info({t})"))
             for (t,) in seed.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
    if shape != SEED_TABLES:
        seed.close()
        sys.exit(f"빌드 멈춤 — 설치 파일에 넣을 거래 DB 의 표·칸이 정해 둔 것과 다르다: {shape} (SEED_TABLES 를 확인할 것)")
    # 배틀태그(남의 아이디 — 먹튀 고발 글 등)는 사본에서 가린다. 덮어 설치는 사용자 DB를 두므로 한 번 퍼지면 못 거둔다
    tagged = [(i, t) for (i, t) in seed.execute("SELECT id, title FROM auction") if t and apppaths.BATTLETAG.search(t)]
    seed.executemany("UPDATE auction SET title = ? WHERE id = ?", [(apppaths.mask_ids(t), i) for i, t in tagged])
    seed.commit()
    if tagged:
        seed.execute("VACUUM")  # 지운 글자가 빈 공간에 남지 않게
        print(f"  거래 글 제목의 아이디 {len(tagged)}건을 가림")
    found = [t for (t,) in seed.execute("SELECT title FROM auction")
             if t and (contact.search(t) or apppaths.BATTLETAG.search(t))]
    seed.close()
    hist = (SEED / "history.json").read_text(encoding="utf-8")
    found += [m.group(0) for m in contact.finditer(hist)] + [m.group(0) for m in apppaths.BATTLETAG.finditer(hist)]
    if found:
        sys.exit(f"빌드 멈춤 — 거래 글 제목 {len(found)}건에 연락처·아이디 같은 글이 있다 (예: {found[0][:40]!r}). 지우고 다시 빌드할 것")
    for f in sorted(SEED.iterdir()):
        print(f"  넣는 데이터: {f.name} {f.stat().st_size / 1e6:.1f}MB")


def version_file(name, desc):
    nums = ", ".join((apppaths.VERSION.split(".") + ["0"] * 4)[:4])
    path = BUILD / f"version-{name}.txt"
    path.write_text(VERSION_INFO.format(nums=nums, ver=apppaths.VERSION, name=name, desc=desc, title=apppaths.TITLE),
                    encoding="utf-8")
    return path


def pyinstaller(args, log):
    res = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", *args],
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (BUILD / log).write_text(res.stdout + "\n" + res.stderr, encoding="utf-8")
    if res.returncode != 0:
        print((res.stderr or res.stdout)[-3000:])
        sys.exit(f"빌드 실패 — build/{log} 참고")


def leaked(work):
    """들어가면 안 되는 것이 섞였는지: 묶인 파이썬 모듈·데이터 목록을 훑는다."""
    toc = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in work.glob("*.toc"))
    return sorted({w for w in FORBIDDEN if w in toc.lower()})


def build_app():
    """1. 프로그램 폴더."""
    shutil.rmtree(APPDIR, ignore_errors=True)
    args = ["--onedir", "--name", NAME, "--icon", str(ICON), "--version-file", str(version_file(NAME, apppaths.TITLE)),
            "--paths", str(ROOT / "tools"), "--paths", str(ROOT / "tools" / "overlay"),
            "--add-data", f"{SEED};data", "--add-data", f"{ROOT / 'tools' / 'aliases.json'};tools",
            "--add-data", f"{ICON};assets",
            # PP-OCR 한국어 글자 인식 모델 + 라이선스 고지 (rec.py 가 RES/models 에서 읽는다)
            "--add-data", f"{ROOT / 'tools' / 'overlay' / 'models'};models",
            "--distpath", str(APPDIR), "--workpath", str(BUILD / "pyi"), "--specpath", str(BUILD / "pyi")]
    for mod in ("collect", "history", "rolls", "prices", "magic_rare", "sell", "match", "tray", "winstall",
                "rec", "onnxruntime"):
        args += ["--hidden-import", mod]
    for mod in HEAVY:
        args += ["--exclude-module", mod]
    pyinstaller(args + [str(ROOT / "tools" / "overlay" / "main_entry.py")], "pyinstaller-app.log")
    folder = APPDIR / NAME
    if not (folder / f"{NAME}.exe").exists():
        sys.exit("빌드 실패 — 프로그램 exe 가 없음")
    for extra in (folder / "_internal" / "cv2").glob("opencv_videoio_ffmpeg*.dll"):
        extra.unlink()  # 영상 파일을 읽을 때만 쓰는 부품(약 29MB). 이 프로그램은 화면 그림만 다룬다
    write_notices(folder)
    return folder


def write_notices(folder):
    """제3자 라이선스 고지: 묶음에 들어간 오픈소스 부품의 라이선스 원문을 한 파일(THIRD_PARTY_NOTICES.txt)로 모은다.
    PP-OCR 모델 고지는 models/NOTICE.txt·models/licenses/ 에 따로 있다. 고지 없는 부품이 묶였으면 빌드를 멈춘다."""
    import importlib.metadata as md
    import re
    inner = folder / "_internal"
    packages = sorted(p.name for p in inner.iterdir() if p.is_dir() and not p.name.endswith((".dist-info", ".egg-info"))
                      and p.name not in NOT_PACKAGES)
    unknown = [p for p in packages if p not in NOTICE_DISTS]
    if unknown:
        sys.exit(f"빌드 멈춤 — 라이선스 고지를 정하지 않은 부품이 묶였다: {unknown} (NOTICE_DISTS 또는 HEAVY 에 넣을 것)")
    # PP-OCR 고지(models/NOTICE.txt)에 적은 onnxruntime 버전이 실제로 묶이는 것과 같아야 한다 (2차 리뷰 설치 #8)
    ort = md.version("onnxruntime")
    notice = (ROOT / "tools" / "overlay" / "models" / "NOTICE.txt").read_text(encoding="utf-8")
    said = re.findall(r"ONNX Runtime (\d+(?:\.\d+)+)", notice)
    if said != [ort]:
        sys.exit(f"빌드 멈춤 — models/NOTICE.txt 의 ONNX Runtime 버전 {said} 이(가) 묶이는 {ort} 와 다르다 (고지를 고칠 것)")
    base = Path(sys.base_prefix)
    sections, seen, summary = [], set(), []

    def add(title, path):
        text = Path(path).read_text(encoding="utf-8", errors="replace").strip()
        if text in seen:
            return
        seen.add(text)
        sections.append(f"{'=' * 78}\n{title}\n{'=' * 78}\n\n{text}\n")

    # 맨 위 낱개 파일(.dll·.pyd)도 본다: 폴더만 보면 고지 없는 확장 모듈(예: pywin32 의 win32api.pyd)이 말없이 들어간다
    loose = sorted(p.name for p in inner.iterdir() if p.is_file() and p.suffix.lower() in (".dll", ".pyd"))
    stray = [n for n in loose if not KNOWN_LOOSE.match(n)]
    if stray:
        sys.exit(f"빌드 멈춤 — 고지를 정하지 않은 낱개 파일이 묶였다: {stray} (KNOWN_LOOSE 또는 HEAVY 에 넣을 것)")
    summary.append(f"Python {sys.version.split()[0]} — PSF License (안에 OpenSSL·libffi·bzip2 고지가 함께 있음)")
    add(f"Python {sys.version.split()[0]} — LICENSE.txt", base / "LICENSE.txt")
    if (base / "tcl" / "tk8.6" / "license.terms").exists():  # Tcl 과 Tk 는 같은 라이선스 글이다 (파이썬 폴더엔 Tk 쪽만 있다)
        summary.append("Tcl/Tk 8.6 — Tcl/Tk License (BSD 형식)")
        add("Tcl/Tk 8.6 — license.terms", base / "tcl" / "tk8.6" / "license.terms")
    summary += ["Expat (파이썬 pyexpat) — MIT", "zlib — zlib License", "SQLite · xz(liblzma) — 퍼블릭 도메인",
                "Microsoft Visual C++ 런타임·Universal CRT (vcruntime·msvcp·ucrtbase·api-ms-win-*) — Microsoft 재배포 가능 파일"]
    sections.append(f"{'=' * 78}\nExpat · zlib · SQLite · xz · Microsoft 런타임\n{'=' * 78}\n\n{EXTRA_NOTICES}\n")
    pat = re.compile(r"(LICEN[CS]E|COPYING|NOTICE)", re.I)
    for dist in dict.fromkeys(NOTICE_DISTS[p] for p in packages):
        d = md.distribution(dist)
        lic = d.metadata.get("License-Expression") or d.metadata.get("License") or ""
        if not lic or "\n" in lic.strip() or len(lic) > 40 or lic.lower().startswith("copyright"):  # 원문 전체가 들어 있으면 분류 이름으로
            lic = ", ".join(c.split("::")[-1].strip() for c in d.metadata.get_all("Classifier") or []
                            if c.startswith("License")) or lic.splitlines()[0][:60]
        summary.append(f"{d.metadata['Name']} {d.version} — {lic}")
        for f in sorted((f for f in d.files or [] if pat.search(f.name)), key=str):
            add(f"{d.metadata['Name']} {d.version} — {f}", f.locate())
    pyi = md.distribution("pyinstaller")
    summary.append(f"PyInstaller {pyi.version} 부트로더 — GPLv2 + 실행 파일 배포 예외 (만든 exe 는 GPL 을 따르지 않아도 됨)")
    for f in pyi.files or []:
        if pat.search(f.name):
            add(f"PyInstaller {pyi.version} — {f}", f.locate())
    head = ("D2R 시세 도우미에 함께 들어 있는 오픈소스 부품과 그 라이선스 원문입니다.\n"
            "이 프로그램 자체는 MIT 라이선스입니다 (같은 폴더의 LICENSE.txt).\n"
            "Third-party software included in D2R Price Helper, with their license texts.\n\n"
            "PP-OCR 한국어 글자 인식 모델(Apache-2.0)의 고지는 _internal/models/NOTICE.txt 와 _internal/models/licenses/ 에 있습니다.\n"
            "Diablo 는 Blizzard Entertainment 의 상표이며, 이 프로그램은 블리자드와 관계없습니다.\n"
            "아이템 이름·옵션 범위 자료(_internal/data/game-names.json·item-stats.json)는 게임 파일에서 꺼낸 것으로 "
            "Blizzard Entertainment 의 저작물입니다.\n\n"
            "들어 있는 부품:\n" + "\n".join(f"  - {s}" for s in summary) + "\n\n")
    (folder / "THIRD_PARTY_NOTICES.txt").write_text(head + "\n".join(sections), encoding="utf-8")
    print(f"  제3자 고지: 부품 {len(summary)}개, 원문 {len(sections)}개 → THIRD_PARTY_NOTICES.txt")
    # 이 프로그램 자체의 라이선스 (MIT, 2026-12-16 사용자 결정) — 실행 파일만 받은 사람도 볼 수 있게 같이 넣는다
    (folder / "LICENSE.txt").write_text((ROOT / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8")


def pack(folder):
    """2. 프로그램 폴더 → 묶음 파일 + 크기 정보."""
    shutil.rmtree(PAYLOAD, ignore_errors=True)
    PAYLOAD.mkdir(parents=True)
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    size = sum(p.stat().st_size for p in files)
    with tarfile.open(PAYLOAD / "payload.tar.xz", "w:xz", preset=6) as tar:
        for p in files:
            tar.add(p, arcname=p.relative_to(folder).as_posix(), recursive=False)
    (PAYLOAD / "payload.json").write_text(json.dumps(
        {"version": apppaths.VERSION, "bytes": size, "files": len(files), "built": time.strftime("%Y-%m-%d %H:%M")},
        ensure_ascii=False), encoding="utf-8")
    return size, len(files)


def build_setup():
    """3. 설치 파일."""
    args = ["--onefile", "--name", SETUP, "--icon", str(ICON),
            "--version-file", str(version_file(SETUP, f"{apppaths.TITLE} 설치")),
            "--paths", str(ROOT / "tools"),
            "--add-data", f"{PAYLOAD / 'payload.tar.xz'};.", "--add-data", f"{PAYLOAD / 'payload.json'};.",
            "--add-data", f"{ICON};assets",
            "--distpath", str(ROOT / "dist"), "--workpath", str(BUILD / "pyi-setup"), "--specpath", str(BUILD / "pyi-setup")]
    for mod in HEAVY + ("numpy", "PIL", "winsdk"):
        args += ["--exclude-module", mod]
    pyinstaller(args + [str(ROOT / "tools" / "installer" / "setup_main.py")], "pyinstaller-setup.log")
    exe = ROOT / "dist" / f"{SETUP}.exe"
    if not exe.exists():
        sys.exit("빌드 실패 — 설치 파일이 없음")
    return exe


def main():
    t0 = time.time()
    if not ICON.exists():
        make_icon()
    make_seed()
    folder = build_app()
    print(f"1. 프로그램 폴더 ({time.time() - t0:.0f}초)")
    size, count = pack(folder)
    packed = (PAYLOAD / "payload.tar.xz").stat().st_size
    print(f"2. 묶음: 파일 {count}개 {size / 1e6:.0f}MB → {packed / 1e6:.0f}MB ({time.time() - t0:.0f}초)")
    exe = build_setup()
    old = ROOT / "dist" / f"{NAME}.exe"  # 예전 방식(설치 없이 실행만 하는 exe)은 더 만들지 않는다. 헷갈리지 않게 치운다
    if old.exists():
        old.unlink()
    print(f"3. 완성: {exe} ({exe.stat().st_size / 1e6:.0f}MB, 버전 {apppaths.VERSION}, 모두 {time.time() - t0:.0f}초)")
    bad = leaked(BUILD / "pyi" / NAME) + leaked(BUILD / "pyi-setup" / SETUP)
    print("들어가면 안 되는 이름:", bad or "없음")
    if bad:  # 내 PC 전용 도구·개인 자료가 섞였다 → 이 설치 파일은 쓰면 안 된다
        exe.unlink()
        sys.exit(f"빌드 멈춤 — 들어가면 안 되는 것이 묶였다: {bad} (설치 파일을 지웠다)")
    # 받은 사람이 파일이 바뀌지 않았는지 맞춰 볼 수 있게 SHA256 을 적어 둔다 (README·릴리스 본문에 같은 값을 싣는다)
    import hashlib
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (ROOT / "dist" / "SHA256SUMS.txt").write_text(f"{digest}  {exe.name}\n", encoding="utf-8")
    print(f"SHA256: {digest}  → dist/SHA256SUMS.txt")


if __name__ == "__main__":
    main()
