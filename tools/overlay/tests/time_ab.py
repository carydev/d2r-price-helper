"""Alt+Q 시간 A/B: 같은 프로세스에서 캡처마다 'PP-OCR 켬(줄인 Windows 조합)'과 '끔(예전 Windows 7벌)'을 번갈아 돌려 잰다.
PC 에 다른 무거운 작업이 돌아도 두 쪽이 같은 부하를 나눠 받게 하려는 것. 판독 호출 횟수(부하와 무관)도 센다.

사용:  python tools/overlay/tests/time_ab.py [배율]
저장 자료는 바꾸지 않는다(out=None).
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
ON = rec.engines()
assert ON, "PP-OCR 엔진을 불러오지 못했다"
cnt = {"ocr": 0, "rec": 0}
real_read, real_probs = ocr.read, rec.Rec.probs


def c_read(img):
    cnt["ocr"] += 1
    return real_read(img)


def c_probs(self, imgs):
    cnt["rec"] += 1
    return real_probs(self, imgs)


ocr.read, rec.Rec.probs = c_read, c_probs


def run(mode, img, cx, cy):
    rec._engines = ON if mode == "on" else {}
    app.USE_REC = mode == "on"
    cnt.update(ocr=0, rec=0)
    t0 = time.perf_counter()
    res = app.analyze(img, cx, cy, None)
    return res, time.perf_counter() - t0, cnt["ocr"], cnt["rec"]


stat = {m: {"t": [], "ocr": [], "rec": [], "ok": 0} for m in ("on", "off")}
caps = [d for d in sorted(p for p in app.CORPUS.iterdir() if p.is_dir())
        if expect.get(d.name) and (d / "screen.png").exists()]
for k, d in enumerate(caps):
    want = expect[d.name]
    if (d / "cursor.txt").exists():
        cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
    else:
        cx, cy = map(int, (d / "ocr.txt").read_text(encoding="utf-8").split()[1].split(","))
    img = Image.open(d / "screen.png").convert("RGB")
    if scale != 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    for mode in (("on", "off") if k % 2 else ("off", "on")):  # 순서도 번갈아
        res, took, n_ocr, n_rec = run(mode, img, round(cx * scale), round(cy * scale))
        s = stat[mode]
        s["t"].append(took)
        s["ocr"].append(n_ocr)
        s["rec"].append(n_rec)
        s["ok"] += want.replace(" ", "") in res.replace(" ", "") and not legacy.refused(res)
n = len(caps)
for mode, label in (("off", "예전 (Windows 7벌)"), ("on", "새 (PP-OCR + Windows 4벌)")):
    s = stat[mode]
    print(f"{label}: 맞음 {s['ok']}/{n} · Alt+Q 평균 {sum(s['t']) / n:.2f}초 · 가장 느린 것 {max(s['t']):.2f}초 · "
          f"Windows 판독 평균 {sum(s['ocr']) / n:.1f}번 · PP-OCR 평균 {sum(s['rec']) / n:.1f}번")
