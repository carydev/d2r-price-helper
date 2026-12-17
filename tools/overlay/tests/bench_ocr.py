"""글자 판독 측정: 저장 캡처(data/corpus)의 이름 줄을 읽는 방식별로 정답 이름을 맞히는지·얼마나 걸리는지 잰다.

사용:  python tools/overlay/tests/bench_ocr.py [배율] [--engine winocr|rapid] [--limit N]
       배율 0.75 = 1920x1080 흉내 · 1 = 저장 화면 그대로(2560x1440)

하는 일
1. 캡처마다 지금 판독(app.analyze)을 그대로 돌리며, 이름이 있을 위쪽 줄(맨 위 4줄)을 다시 읽는 자리를 기록한다.
   이때 판독 호출 수·걸린 시간도 잰다 (Alt+Q 한 번에 드는 비용).
2. 기록한 줄마다 읽는 방식(문턱값 × 확대 배율, 배경 지우기)을 하나씩 따로 돌려, 그 방식만으로
   정답 이름이 읽히는지(띄어쓰기·기호 빼고 글자열이 들어 있는지) 센다.
3. 방식별 맞힌 수·한 번 읽는 시간, 그리고 '지금 방식 전부'가 맞히는 것을 가장 적은 방식으로 덮는 순서를 찍는다.

정답 이름: expected.json 의 글에서 앞의 [등급]·뒤의 (홈 수) 를 뗀 것. '툴팁을 찾지 못했습니다'처럼 아이템이 아닌 정답은 뺀다.
저장 자료는 바꾸지 않는다(out=None).
"""
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cv2  # noqa: E402
from PIL import Image  # noqa: E402

import app  # noqa: E402
import legacy  # noqa: E402
import ocr  # noqa: E402
import tooltip  # noqa: E402

legacy.install()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
args = [a for a in sys.argv[1:] if not a.startswith("--")]
scale = float(args[0]) if args else 1.0
limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 0
engine = sys.argv[sys.argv.index("--engine") + 1] if "--engine" in sys.argv else "winocr"
NOT_HANGUL = re.compile(r"[^가-힣]")

# ---- 읽는 방식 (tooltip.line_reads · tophat_reads 와 같은 계산) ----
THRESH = [(t, s) for s in (2, 3, 4) for t in (50, 70, 90, 110, 130)]
TOPHAT = [(17, False), (23, True), (23, False)]
NOW = {f"bw{t}x{s}" for t, s in ((70, 2), (90, 2), (110, 2), (70, 3))} | {"th17", "th23o", "th23"}  # tooltip.py 와 맞춘다


def read_engine():
    if engine == "winocr":
        return ocr.read
    from rapid import read  # 비교용 엔진 (tests/rapid.py, 따로 설치해야 한다)
    return read


READ = read_engine()


def bw_read(crop, top, bottom, left, right, t, s):
    y0, y1 = max(top - 5, 0), min(bottom + 5, crop.height)
    x0, x1 = max(left, 0), min(right or crop.width, crop.width)
    if y1 - y0 < 6 or x1 - x0 < 6:
        return ""
    m = np.asarray(crop.crop((x0, y0, x1, y1)).convert("RGB")).max(axis=2)
    im = Image.fromarray(np.where(m > t, 0, 255).astype(np.uint8))
    im = im.resize((im.width * s, im.height * s), Image.BICUBIC)
    pad = Image.new("L", (im.width + 80, im.height + 60), 255)
    pad.paste(im, (40, 30))
    return " ".join(l[0] for l in READ(pad))


def th_read(crop, top, bottom, k, otsu):
    lh = 36
    y0, y1 = max(top - lh, 0), min(bottom + lh, crop.height)
    m = np.asarray(crop.crop((0, y0, crop.width, y1)).convert("RGB")).max(axis=2)
    big = cv2.resize(m, (m.shape[1] * 3, m.shape[0] * 3), interpolation=cv2.INTER_CUBIC)
    mid = ((top + bottom) / 2 - y0) * 3 + 30
    th = cv2.morphologyEx(big, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    if otsu:
        _, bw = cv2.threshold(th, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    else:
        bw = 255 - np.clip(th.astype(np.float32) * 3, 0, 255).astype(np.uint8)
    pad = cv2.copyMakeBorder(bw, 30, 30, 40, 40, cv2.BORDER_CONSTANT, value=255)
    return " ".join(text for text, x, y, w, h in READ(Image.fromarray(pad)) if y - 12 <= mid <= y + h + 12)


def want_key(want):
    name = re.sub(r"^\[[^\]]*\]\s*", "", want)
    name = re.sub(r"\s*\([^)]*\)$", "", name)
    return NOT_HANGUL.sub("", name)


def hit(text, key):
    return key in NOT_HANGUL.sub("", legacy.TAG.sub("", text))


expect = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
caps = []
for d in sorted(p for p in app.CORPUS.iterdir() if p.is_dir()):
    want = expect.get(d.name)
    if not want or want.startswith("툴팁을") or not (d / "screen.png").exists():
        continue
    caps.append((d, want))
if limit:
    caps = caps[:limit]

# 1. 지금 판독 그대로 + 이름 줄 자리 기록
real_lr, real_read = tooltip.line_reads, ocr.read
spots, calls = [], {"n": 0, "t": 0.0}


def rec_lr(crop, top, bottom, read, left=0, right=None, tophat=False):
    if tophat:  # 맨 위 4줄 (이름이 있을 자리)
        spots[-1].append((crop, top, bottom, left, right))
    return real_lr(crop, top, bottom, read, left, right, tophat)


def count_read(img):
    t0 = time.perf_counter()
    try:
        return real_read(img)
    finally:
        calls["n"] += 1
        calls["t"] += time.perf_counter() - t0


tooltip.line_reads, ocr.read = rec_lr, count_read
ok, per = 0, []
began = time.time()
for d, want in caps:
    if (d / "cursor.txt").exists():
        cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
    else:
        cx, cy = map(int, (d / "ocr.txt").read_text(encoding="utf-8").split()[1].split(","))
    img = Image.open(d / "screen.png").convert("RGB")
    if scale != 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    spots.append([])
    calls.update(n=0, t=0.0)
    t0 = time.perf_counter()
    res = app.analyze(img, round(cx * scale), round(cy * scale), None)
    took = time.perf_counter() - t0
    good = want.replace(" ", "") in res.replace(" ", "") and not legacy.refused(res)
    ok += good
    per.append((d.name, want, good, took, calls["n"], calls["t"]))
tooltip.line_reads, ocr.read = real_lr, real_read
print(f"배율 {scale} · 엔진 {engine} · 캡처 {len(caps)}장")
print(f"지금 판독: {ok}/{len(caps)} 맞음 · Alt+Q 한 번 평균 {np.mean([p[3] for p in per]):.2f}초 "
      f"(판독 호출 평균 {np.mean([p[4] for p in per]):.0f}번, 판독 시간 {np.mean([p[5] for p in per]):.2f}초) · "
      f"가장 느린 것 {max(p[3] for p in per):.2f}초")

# 2. 방식별로 이름 줄 다시 읽기
methods = [(f"bw{t}x{s}", ("bw", t, s)) for t, s in THRESH] + [(f"th{k}{'o' if o else ''}", ("th", k, o)) for k, o in TOPHAT]
hits = {m: set() for m, _ in methods}
spent = {m: [] for m, _ in methods}
for idx, ((d, want), lines) in enumerate(zip(caps, spots)):
    key = want_key(want)
    if not key:
        continue
    seen = set()
    for crop, top, bottom, left, right in lines:
        if (top, bottom) in seen:
            continue
        seen.add((top, bottom))
        for m, spec in methods:
            if idx in hits[m]:
                continue
            t0 = time.perf_counter()
            text = bw_read(crop, top, bottom, left, right, spec[1], spec[2]) if spec[0] == "bw" else \
                th_read(crop, top, bottom, spec[1], spec[2])
            spent[m].append(time.perf_counter() - t0)
            if hit(text, key):
                hits[m].add(idx)
print("\n방식별 (이름을 맞힌 캡처 수 · 한 번 읽는 평균 시간)  * = 지금 쓰는 방식")
for m, _ in methods:
    print(f"  {'*' if m in NOW else ' '} {m:8s} {len(hits[m]):3d}/{len(caps)} · {np.mean(spent[m]) * 1000:5.0f}ms")
now_union = set().union(*(hits[m] for m in NOW))
all_union = set().union(*hits.values())
print(f"\n지금 방식 전부로 맞히는 것: {len(now_union)}/{len(caps)} · 위 방식 전부: {len(all_union)}/{len(caps)}")
# 3. 지금 방식 전부가 맞히는 것을 가장 적은 방식으로 덮는 순서 (욕심쟁이)
left_ = set(now_union)
order = []
while left_:
    m = max(hits, key=lambda k: (len(hits[k] & left_), -np.mean(spent[k])))
    if not hits[m] & left_:
        break
    order.append((m, len(hits[m] & left_)))
    left_ -= hits[m]
print("가장 적은 방식으로 덮는 순서: " + " → ".join(f"{m}(+{n})" for m, n in order))
miss = [caps[i][1] for i in range(len(caps)) if i not in all_union]
print(f"어느 방식으로도 이름 줄에서 못 읽은 것 {len(miss)}개: {miss[:20]}")
wrong = [(p[0], p[1]) for p in per if not p[2]]
print(f"지금 판독이 틀린 것 {len(wrong)}개: {wrong[:20]}")
print(f"({time.time() - began:.0f}초)")
