"""팝업 흐름 테스트: 단축키 대신 이벤트를 직접 넣고, 단계마다 팝업 자리를 찍어 둔다.
게임·실제 판매 목록·바탕화면·카큐는 건드리지 않는다 (전부 임시 폴더, 갱신은 가짜).

사용:  python tools/overlay/tests/t_ui.py <아이템 툴팁이 가운데 있는 화면 그림 4장>
결과:  %TEMP%/d2r_ui_test/ 에 단계별 그림과 팝업 글(log.txt)
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageGrab  # noqa: E402
import app  # noqa: E402
import ocr  # noqa: E402
import sell  # noqa: E402

if len(sys.argv) < 5:
    sys.exit(__doc__)
OUT = Path(tempfile.gettempdir()) / "d2r_ui_test"
OUT.mkdir(exist_ok=True)
for f in OUT.glob("*"):
    if f.is_file():
        f.unlink()
sell.LIST = OUT / "sell_list.json"
sell.HISTORY = OUT / "history"
sell.TIMING = OUT / "timing.json"
sell.desktop = lambda: OUT


def fake_refresh(progress, **kw):
    time.sleep(16)
    return True, "카오스큐브 최신 거래까지 반영"


sell.refresh = fake_refresh
sell.data_age_min = lambda: 999  # 자료가 새것이어도 '받는 중' 흐름을 보려고 늘 (가짜로) 받는다 — 그동안 담기가 막히는지
app.hotkey_thread = lambda: None  # 켜져 있는 오버레이가 단축키를 쥐고 있다
picks = sys.argv[1:5]
log = open(OUT / "log.txt", "w", encoding="utf-8")


def region():
    r = ocr.game_rect() or (0, 0, 0, 0)
    return (r[0], r[1] + 240, r[0] + 760, r[1] + 760)


def snap(name):
    ImageGrab.grab(bbox=region(), all_screens=True).save(OUT / f"{name}.png")


def fake_scan(before=None, after=None):
    f = picks.pop(0)
    img = Image.open(f).convert("RGB")
    if before:
        before()
    snap(f"hidden_{len(picks)}")       # 찍는 순간: 팝업이 없어야 한다
    if after:
        after()
    time.sleep(0.25)
    snap(f"reading_{len(picks)}")      # 읽는 동안: '담는 중' 이 보여야 한다
    out = OUT / "cap"
    out.mkdir(exist_ok=True)
    return app.analyze(img, img.width // 2, img.height // 2, out), out


app.scan = fake_scan
orig_show = app.Popup.show


def show(self, text, color=None, sec=app.SHOW_SEC):
    log.write(f"--- {time.strftime('%H:%M:%S')} color={color} sec={sec}\n{text}\n")
    log.flush()
    return orig_show(self, text, color, sec)


app.Popup.show = show


def drive():
    def step(kind, name, wait=1.2):
        app.events.put((kind, None))
        time.sleep(wait)
        snap(name)
    time.sleep(6)                              # 색인 읽기
    step("sell_undo", "1_undo_empty")
    step("sell_write", "2_write_empty")
    step("sell_add", "3_add1", 9)
    step("sell_add", "4_add2", 9)
    step("sell_add", "5_add3", 9)
    step("sell_undo", "6_undo")
    step("sell_add", "7_add4", 9)
    step("sell_write", "8_started")
    time.sleep(8.5)
    snap("9_closed")                           # 안내 뒤 스스로 닫혔어야 한다
    step("sell_write", "10_remaining")
    step("sell_add", "11_blocked")
    time.sleep(9)
    snap("12_done")
    time.sleep(0.5)
    log.close()
    os._exit(0)


threading.Thread(target=drive, daemon=True).start()
app.main()
