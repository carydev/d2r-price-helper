"""'신고용 기록 모으기'(app.report_bundle) 테스트: 공개 이슈에 붙일 zip 에 전체 화면·사용자 이름·배틀태그가 안 들어가는가 (X12)

가짜 사용자(홍길동)·가짜 배틀태그를 심은 로그·설정·판독 기록을 임시 폴더에 만들고 묶음을 만든 뒤 안을 뒤진다.
실제 로그·기록·바탕화면은 건드리지 않는다.

사용:  python tools/overlay/tests/t_report.py      (틀리면 종료 코드 1)
"""
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2])]
sys.stdout.reconfigure(encoding="utf-8")
os.environ["D2R_PRICE_TEST"] = "1"
import apppaths  # noqa: E402
import app  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + name)


tmp = Path(tempfile.mkdtemp(prefix="d2r_report_"))
try:
    user = "홍길동"
    home = "\\".join(["C:", "Users", user])  # 가짜 사용자 폴더 (경로를 글자 그대로 적지 않는다 — 공개 전 검사가 내 PC 경로로 본다)
    os.environ.update(USERNAME=user, USERPROFILE=home, LOCALAPPDATA=home + "\\AppData\\Local", APPDATA=home + "\\AppData\\Roaming")
    apppaths.LOGS = tmp / "logs"
    apppaths.SETTINGS = tmp / "settings.json"
    app.CAPTURES = tmp / "captures"
    apppaths.LOGS.mkdir()
    secret = [user, "Fakename#1234", "먹튀왕#12345"]
    (apppaths.LOGS / "overlay.log").write_text(
        f"[2026-12-18 01:00:00] 켬\n오류: {home}\\Desktop\\판매글.txt 를 열지 못함\n"
        f"경로 {home.replace(chr(92), '/')}/AppData/Local/D2RPriceHelper\n거래 글: 샤코 팝니다 Fakename#1234\n", encoding="utf-8")
    apppaths.SETTINGS.write_text('{"note": "%s\\\\Documents", "who": "먹튀왕#12345"}' % home.replace("\\", "\\\\"), encoding="utf-8")
    for i in range(12):
        d = app.CAPTURES / f"20261218-0100{i:02d}"
        d.mkdir(parents=True)
        (d / "ocr.txt").write_text(f"샤코\n{user} 님의 귓속말\n", encoding="utf-8")
        (d / "cursor.txt").write_text("100 200", encoding="utf-8")
        (d / "tooltip.png").write_bytes(b"png")
        (d / "screen.png").write_bytes(b"full screen")
    (tmp / "out").mkdir()
    path = app.report_bundle(tmp / "out")
    check(f"묶음 zip 을 만든다: {Path(path).name}", Path(path).exists())
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        text = "\n".join(z.read(n).decode("utf-8", "replace") for n in names if not n.endswith(".png"))
    check("정보·설정·로그가 들어 있다", {"정보.txt", "settings.json", "logs/overlay.log"} <= set(names))
    check(f"최근 판독 기록 10건만 (툴팁 글·그림) — {sum(n.endswith('ocr.txt') for n in names)}건",
          sum(n.endswith("ocr.txt") for n in names) == 10 and sum(n.endswith("tooltip.png") for n in names) == 10)
    check("전체 화면(screen.png)은 하나도 없다", not any(n.endswith("screen.png") for n in names))
    left = [s for s in secret if s in text]
    check(f"사용자 이름·배틀태그가 글에 남지 않는다 (남은 것: {left})", not left)
    check("사용자 폴더 경로는 %USERPROFILE% 등으로 바뀐다", "%USERPROFILE%" in text or "%LOCALAPPDATA%" in text)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
