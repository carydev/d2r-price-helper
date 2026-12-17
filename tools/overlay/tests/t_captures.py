"""판독 기록 정책 테스트: 무엇을 남기고 무엇을 지우는가 (게임 없이, 임시 폴더에서).

저장된 테스트 자료(data/corpus)의 화면을 '방금 찍은 화면'인 것처럼 넣어 scan() 을 돌린다.
- 읽기에 성공하면: 툴팁 조각과 읽은 글자만 남고 전체 화면은 없다
- 못 읽으면: 전체 화면도 남는다
- 기록 폴더는 keep_captures 개, 전체 화면은 keep_failed_screens 장까지만 남는다
- captures 가 off 면 아무것도 남기지 않는다

사용:  python tools/overlay/tests/t_captures.py
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["D2R_PRICE_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image  # noqa: E402

import app  # noqa: E402
import ocr  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
GOOD, BAD = "20261128-223153", "20261128-223101"  # 굴 룬(읽힘) / 툴팁 없이 누른 화면(못 읽음)
real = app.CAPTURES
tmp = Path(tempfile.mkdtemp(prefix="d2r_captures_"))
app.CAPTURES = tmp
ok = True


def press(name, stamp):
    """corpus 의 한 장을 지금 화면인 것처럼 scan() 에 넣는다. 기록 폴더 이름은 stamp."""
    d = app.CORPUS / name
    img = Image.open(d / "screen.png")
    cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
    ocr.game_rect = lambda title=None: (0, 0, img.width, img.height)
    ocr.cursor = lambda: (cx, cy)
    ocr.capture = lambda rect: img
    real_strftime = time.strftime
    time.strftime = lambda fmt, *a: stamp if fmt == "%Y%m%d-%H%M%S" else real_strftime(fmt, *a)
    try:
        return app.scan()
    finally:
        time.strftime = real_strftime


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what)


try:
    assert real != tmp and tmp.exists()
    app.CFG.update(captures="tooltip", keep_captures=3, keep_failed_screens=1)
    text, out = press(GOOD, "20990101-000001")
    check(f"읽힘: {text.splitlines()[0]}", "굴 룬" in text)
    check("성공하면 툴팁 조각·글자만 남는다", sorted(p.name for p in out.iterdir()) == ["cursor.txt", "ocr.txt", "tooltip.png"])
    text, out = press(BAD, "20990101-000002")
    check(f"못 읽음: {text.splitlines()[0]}", text.startswith(app.FAILS))
    check("못 읽으면 전체 화면도 남는다", (out / "screen.png").exists())
    press(BAD, "20990101-000003")
    check("전체 화면은 1장까지만", [d.name for d in sorted(tmp.iterdir()) if (d / "screen.png").exists()] == ["20990101-000003"])
    press(GOOD, "20990101-000004")
    press(GOOD, "20990101-000005")
    check("기록 폴더는 최근 3개만", [d.name for d in sorted(tmp.iterdir())] == ["20990101-000003", "20990101-000004", "20990101-000005"])
    (tmp / "남의폴더").mkdir()
    press(GOOD, "20990101-000006")
    check("이름이 날짜 형식이 아닌 폴더는 건드리지 않는다", (tmp / "남의폴더").exists())
    size = sum(f.stat().st_size for f in tmp.rglob("*") if f.is_file())
    print(f"  기록 3개 + 전체 화면 0~1장의 용량: {size / 1e6:.1f}MB")
    app.CFG.update(captures="off")
    before = sorted(p.name for p in tmp.iterdir())
    text, out = press(GOOD, "20990101-000007")
    check("off 면 아무것도 남기지 않는다", out is None and sorted(p.name for p in tmp.iterdir()) == before and "굴 룬" in text)
    app.CFG.update(captures="full", keep_captures=1)
    text, out = press(GOOD, "20990101-000008")
    check("full 이면 성공해도 전체 화면을 남기고, 오래된 기록은 keep_captures 개만 남기고 지운다",
          (out / "screen.png").exists() and [d.name for d in tmp.iterdir() if app.STAMP.match(d.name)] == [out.name]
          and (tmp / "남의폴더").exists())
    app.CFG.update(keep_captures=30)
    for n in range(9, 13):
        press(GOOD, f"20990101-0000{n:02d}")
    check("full 에서 keep_captures 가 크면 전체 화면이 그만큼 남는다 (keep_failed_screens 로 자르지 않음)",
          sum((d / "screen.png").exists() for d in tmp.iterdir() if app.STAMP.match(d.name)) == 5)
    app.CFG.update(keep_captures="abc", keep_failed_screens=None)  # 설정이 잘못돼도 판독은 계속된다
    text, out = press(GOOD, "20990101-000013")
    check("기록 개수 설정이 숫자가 아니어도 판독이 된다 (기본값으로)", "굴 룬" in text)
    check("실제 기록 폴더는 그대로", app.CAPTURES == tmp and real.exists())
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
