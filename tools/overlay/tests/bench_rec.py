"""줄 하나 읽기 엔진 비교: 저장 캡처(data/corpus)의 이름 줄(맨 위 4줄)을 Windows OCR 방식들과
PP-OCR 한국어 모델(rec.py)로 각각 읽어, 정답 이름이 글자 그대로 나오는지 센다.

사용:  python tools/overlay/tests/bench_rec.py [배율] [--fresh] [--show]
       배율 0.75 = 1920x1080 흉내 · 1 = 저장 화면 그대로 · 1.5 = 4K 흉내
       --fresh  줄 자리를 다시 기록한다 (처음엔 지금 판독(app.analyze)을 한 번 돌려 %TEMP% 에 저장해 두고 다시 쓴다)
       --show   PP-OCRv5 가 틀린 줄을 찍는다
       --only a,b  이름이 a 나 b 로 시작하는 방식만 (예: --only v4:bw90,v5:raw:m5)

맞음 기준은 bench_ocr.py 와 같다: 읽은 글에서 한글만 남겨 정답 이름(한글만)이 들어 있으면 맞음.
저장 자료는 바꾸지 않는다(out=None).
"""
import json
import pickle
import re
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from PIL import Image  # noqa: E402

import app  # noqa: E402
import legacy  # noqa: E402
import ocr  # noqa: E402
import rec  # noqa: E402
import tooltip  # noqa: E402

legacy.install()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and sys.argv[i - 1] != "--only"]
scale = float(args[0]) if args else 1.0
NOT_HANGUL = re.compile(r"[^가-힣]")
CACHE = Path(tempfile.gettempdir()) / f"d2r_bench_spots_{scale}.pkl"


def want_key(want):
    name = re.sub(r"^\[[^\]]*\]\s*", "", want)
    name = re.sub(r"\s*\([^)]*\)$", "", name)
    return NOT_HANGUL.sub("", name)


def hit(text, key):
    return bool(key) and key in NOT_HANGUL.sub("", legacy.TAG.sub("", text))


# ---- 1. 이름 줄 자리 기록 (캐시) ----
def record():
    expect = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    caps = []
    for d in sorted(p for p in app.CORPUS.iterdir() if p.is_dir()):
        want = expect.get(d.name)
        if want and not want.startswith("툴팁을") and (d / "screen.png").exists():
            caps.append((d, want))
    real_lr = tooltip.line_reads
    spots = []

    def rec_lr(crop, top, bottom, read, left=0, right=None, tophat=False):
        if tophat:
            spots[-1][2].append((np.asarray(crop.convert("RGB")).copy(), top, bottom, left, right))
        return real_lr(crop, top, bottom, read, left, right, tophat)

    tooltip.line_reads = rec_lr
    try:
        for d, want in caps:
            if (d / "cursor.txt").exists():
                cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
            else:
                cx, cy = map(int, (d / "ocr.txt").read_text(encoding="utf-8").split()[1].split(","))
            img = Image.open(d / "screen.png").convert("RGB")
            if scale != 1:
                img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
            spots.append((d.name, want, []))
            app.analyze(img, round(cx * scale), round(cy * scale), None)
    finally:
        tooltip.line_reads = real_lr
    CACHE.write_bytes(pickle.dumps(spots))
    return spots


began = time.time()
spots = pickle.loads(CACHE.read_bytes()) if CACHE.exists() and "--fresh" not in sys.argv else record()
print(f"배율 {scale} · 캡처 {len(spots)}장 · 줄 자리 {'캐시' if CACHE.exists() else '새로'} ({time.time() - began:.0f}초)")


# ---- 2. 줄 그림 만들기 ----
def cut(a, top, bottom, left, right, margin):
    h = bottom - top
    m = margin if margin >= 1 else max(int(h * margin), 2)
    y0, y1 = max(top - m, 0), min(bottom + m, a.shape[0])
    x0, x1 = max(left, 0), min(right or a.shape[1], a.shape[1])
    return a[y0:y1, x0:x1]


def tighten(a):
    """밝은 글자 픽셀이 있는 가로 범위로 좁힌다 (양옆 반 줄 높이 여유)."""
    cols = np.where((a.max(axis=2) > 90).sum(axis=0) >= 2)[0]
    if not len(cols):
        return a
    pad = a.shape[0] // 2
    return a[:, max(cols[0] - pad, 0):cols[-1] + pad + 1]


def v_raw(a):
    return rec.to_bgr(a)


def v_gray(a):
    return rec.to_bgr(a.max(axis=2))


def v_inv(a):
    return rec.to_bgr(255 - a.max(axis=2))


def v_bw90(a):
    return rec.to_bgr(np.where(a.max(axis=2) > 90, 0, 255).astype(np.uint8))


def v_tophat(a, k=7):
    m = a.max(axis=2)
    th = cv2.morphologyEx(m, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    return rec.to_bgr(np.clip(th.astype(np.float32) * 2, 0, 255).astype(np.uint8))


def v_pad(a):  # 검은 테두리를 둘러 글자가 가장자리에 붙지 않게
    return cv2.copyMakeBorder(rec.to_bgr(a), 4, 4, 8, 8, cv2.BORDER_CONSTANT, value=0)


VARIANTS = {"raw": v_raw, "gray": v_gray, "inv": v_inv, "bw90": v_bw90, "tophat": v_tophat, "pad": v_pad}
MARGINS = {"m5": 5, "m35": 0.35}

# ---- 3. Windows OCR (지금 방식: tooltip.line_reads 의 7벌) ----
methods = {}


def add(name, fn):
    methods[name] = fn


def win_now(a, top, bottom, left, right):
    return " ".join(tooltip.line_reads(Image.fromarray(a), top, bottom, ocr.read, left, right, tophat=True))


add("win: 지금 7벌 합침", win_now)


def w_bw(a, top, bottom, left, right, t, s):
    m = cut(a, top, bottom, left, right, 5).max(axis=2)
    if m.shape[0] < 6 or m.shape[1] < 6:
        return ""
    im = Image.fromarray(np.where(m > t, 0, 255).astype(np.uint8))
    im = im.resize((im.width * s, im.height * s), Image.BICUBIC)
    pad = Image.new("L", (im.width + 80, im.height + 60), 255)
    pad.paste(im, (40, 30))
    return " ".join(l[0] for l in ocr.read(pad))


def w_th(a, top, bottom, left, right, k, otsu):
    return " ".join(_th_one(a, top, bottom, k, otsu))


def _th_one(a, top, bottom, k, otsu):
    lh = 36
    y0, y1 = max(top - lh, 0), min(bottom + lh, a.shape[0])
    m = a[y0:y1].max(axis=2)
    big = cv2.resize(m, (m.shape[1] * 3, m.shape[0] * 3), interpolation=cv2.INTER_CUBIC)
    mid = ((top + bottom) / 2 - y0) * 3 + 30
    th = cv2.morphologyEx(big, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    if otsu:
        _, bw = cv2.threshold(th, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    else:
        bw = 255 - np.clip(th.astype(np.float32) * 3, 0, 255).astype(np.uint8)
    pad = cv2.copyMakeBorder(bw, 30, 30, 40, 40, cv2.BORDER_CONSTANT, value=255)
    return [t for t, x, y, w, h in ocr.read(Image.fromarray(pad)) if y - 12 <= mid <= y + h + 12]


for t, s in ((70, 2), (90, 2), (110, 2), (70, 3)):
    add(f"w:bw{t}x{s}", lambda a, top, bottom, left, right, t=t, s=s: w_bw(a, top, bottom, left, right, t, s))
for k, o in ((17, False), (23, True), (23, False)):
    add(f"w:th{k}{'o' if o else ''}", lambda a, top, bottom, left, right, k=k, o=o: w_th(a, top, bottom, left, right, k, o))
engines = {"v5": rec.Rec(rec.MODELS / "korean_PP-OCRv5_rec_mobile.onnx"),
           "v4": rec.Rec(rec.MODELS / "korean_PP-OCRv4_rec_mobile.onnx")}
for en, eng in engines.items():
    for mn, m in MARGINS.items():
        for tn in ("pad", "tight"):
            for vn, vf in VARIANTS.items():
                def fn(a, top, bottom, left, right, eng=eng, m=m, tn=tn, vf=vf):
                    img = cut(a, top, bottom, left, right, m)
                    if tn == "tight":
                        img = tighten(img)
                    return eng.read([vf(img)])[0][0]
                add(f"{en}:{vn}:{mn}:{tn}", fn)

if "--only" in sys.argv:
    want_p = sys.argv[sys.argv.index("--only") + 1].split(",")
    methods = {k: f for k, f in methods.items() if k.startswith(("win", "w:")) or any(k.startswith(w) for w in want_p)}
hits = {m: set() for m in methods}
spent = {m: [] for m in methods}
wrong = {m: {} for m in methods}
for idx, (name, want, lines) in enumerate(spots):
    key = want_key(want)
    if not key:
        continue
    seen = set()
    for a, top, bottom, left, right in lines:
        if (top, bottom) in seen:
            continue
        seen.add((top, bottom))
        for m, fn in methods.items():
            if idx in hits[m]:
                continue
            t0 = time.perf_counter()
            text = fn(a, top, bottom, left, right)
            spent[m].append(time.perf_counter() - t0)
            if hit(text, key):
                hits[m].add(idx)
                wrong[m].pop(idx, None)
            elif idx not in wrong[m]:
                wrong[m][idx] = text  # 첫 줄(보통 이름 줄)의 판독을 남긴다
n = len(spots)
print("\n방식별 (이름을 맞힌 캡처 수 · 줄 하나 평균 시간)")
for m in sorted(methods, key=lambda k: -len(hits[k])):
    print(f"  {m:28s} {len(hits[m]):3d}/{n} · {np.mean(spent[m]) * 1000:5.0f}ms")
win = hits["win: 지금 7벌 합침"]
for en in engines:
    best = max((m for m in methods if m.startswith(en + ":")), key=lambda k: len(hits[k]))
    union = set().union(*(hits[m] for m in methods if m.startswith(en + ":")))
    print(f"\n{en}: 가장 좋은 것 {best} {len(hits[best])}/{n} · {en} 방식 전부 {len(union)}/{n} · "
          f"Windows 7벌 + {best} = {len(win | hits[best])}/{n}")
    print(f"   Windows 만 맞힘 {len(win - hits[best])}: {[spots[i][1] for i in sorted(win - hits[best])][:12]}")
    print(f"   {best} 만 맞힘 {len(hits[best] - win)}: {[spots[i][1] for i in sorted(hits[best] - win)][:12]}")
    if "--show" in sys.argv and en == "v5":
        for i, t in sorted(wrong[best].items()):
            print(f"     X {spots[i][1]}  ←  {t}")
bests = [max((m for m in methods if m.startswith(en + ":")), key=lambda k: len(hits[k])) for en in engines]
mix = win.union(*(hits[b] for b in bests))
print()
print(f"Windows 7벌 + {' + '.join(bests)} = {len(mix)}/{n} · 못 읽은 것 {[spots[i][1] for i in range(n) if i not in mix]}")
# 새 엔진 가장 좋은 것들에서 시작해, Windows 방식 하나씩이 더 맞히는 것 (욕심쟁이 순서)
have = set().union(*(hits[b] for b in bests))
order = []
pool = [m for m in methods if m.startswith("w:")]
while pool:
    m = max(pool, key=lambda k: (len(hits[k] - have), -np.mean(spent[k])))
    if not hits[m] - have:
        break
    order.append(f"{m}(+{len(hits[m] - have)}: {[spots[i][1] for i in sorted(hits[m] - have)]})")
    have |= hits[m]
    pool.remove(m)
print(f"{' + '.join(bests)} = {len(set().union(*(hits[b] for b in bests)))}/{n} → " + " → ".join(order) + f" = {len(have)}/{n}")
print(f"({time.time() - began:.0f}초)")
