"""Alt+Q 한 번(app.analyze)에 드는 시간: 저장 캡처(정답표가 있는 것)를 판독하며 평균·가장 느린 것·맞은 수를 잰다.

사용:  python tools/overlay/tests/time_scan.py [배율]
       D2R_REC=0 을 주면 PP-OCR 줄 읽기 없이 (Windows OCR 만) 잰다.
첫 캡처는 모델을 불러오는 시간이 들어가므로 따로 찍고 평균에서 뺀다. 저장 자료는 바꾸지 않는다(out=None).
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from PIL import Image  # noqa: E402

import app  # noqa: E402
import legacy  # noqa: E402
import ocr  # noqa: E402
import rec  # noqa: E402

legacy.install()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
scale = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
expect = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
spent = {"ocr": 0.0, "rec": 0.0}
real_read, real_probs = ocr.read, rec.Rec.probs


def t_read(img):
    t0 = time.perf_counter()
    try:
        return real_read(img)
    finally:
        spent["ocr"] += time.perf_counter() - t0


def t_probs(self, imgs):
    t0 = time.perf_counter()
    try:
        return real_probs(self, imgs)
    finally:
        spent["rec"] += time.perf_counter() - t0


ocr.read, rec.Rec.probs = t_read, t_probs
rows, ok, first = [], 0, None
for d in sorted(p for p in app.CORPUS.iterdir() if p.is_dir()):
    want = expect.get(d.name)
    if not want or not (d / "screen.png").exists():
        continue
    if (d / "cursor.txt").exists():
        cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
    else:
        cx, cy = map(int, (d / "ocr.txt").read_text(encoding="utf-8").split()[1].split(","))
    img = Image.open(d / "screen.png").convert("RGB")
    if scale != 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    spent.update(ocr=0.0, rec=0.0)
    t0 = time.perf_counter()
    res = app.analyze(img, round(cx * scale), round(cy * scale), None)
    took = time.perf_counter() - t0
    ok += want.replace(" ", "") in res.replace(" ", "") and not legacy.refused(res)
    if first is None:
        first = took
        continue
    rows.append((took, spent["ocr"], spent["rec"]))
n = len(rows)
print(f"배율 {scale} · PP-OCR {'켬' if app.USE_REC else '끔'} · 맞음 {ok}/{n + 1} · 첫 판독(불러오기 포함) {first:.2f}초")
print(f"Alt+Q 평균 {sum(r[0] for r in rows) / n:.2f}초 (Windows OCR {sum(r[1] for r in rows) / n:.2f}초 · "
      f"PP-OCR {sum(r[2] for r in rows) / n:.2f}초) · 가장 느린 것 {max(r[0] for r in rows):.2f}초")
