"""캡처 이미지에서 아이템 툴팁 상자를 찾고, OCR이 잘 읽게 다듬는다."""
import re

import cv2
import numpy as np
from PIL import Image

import rec


def find_box(img, cx, cy):
    """툴팁은 커서 근처의 거의 검은 사각형. (x0, y0, x1, y1) 또는 None.
    cx, cy 는 img 안에서의 커서 좌표."""
    a = np.asarray(img.convert("RGB"))
    dark = (a.max(axis=2) < 30).astype(np.uint8) * 255
    # 글자 때문에 구멍 난 부분을 메워 한 덩어리로
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(dark)
    best, best_d = None, None
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w < 120 or h < 30 or area < w * h * 0.6:
            continue
        if w > a.shape[1] * 0.9 and h > a.shape[0] * 0.9:
            continue  # 화면 전체(배경)
        # 커서와의 거리: 상자 안이면 0
        dx = max(x - cx, 0, cx - (x + w))
        dy = max(y - cy, 0, cy - (y + h))
        d = dx * 3 + dy  # 툴팁은 보통 커서 바로 위·아래, 가로로 어긋나는 일은 드묾
        if best_d is None or d < best_d:
            best, best_d = (int(x), int(y), int(x + w), int(y + h)), d
    return best


# '클릭'은 '클력'·'크릭'으로도 읽힌다 → '왼쪽'·'오른쪽'도 본다 ('왼쪽 클릭' 줄에서 베이스 '크리스'를 찾았다 — 2차 적대 리뷰 #8)
HINTS = ("SHIFT", "CTRL", "클릭", "클력", "왼쪽", "오른쪽", "길게", "길계", "눌러", "늘러", "비교", "현재 장착", "떨어뜨리기")


def is_hint(text):
    """조작 안내 줄(Shift + 왼쪽 클릭으로 착용 …)인가."""
    u = text.upper()
    return any(h in u for h in HINTS)


def locate(lines, cx, cy):
    """OCR 줄들 중 커서의 툴팁에 속한 줄만 고른다. 못 찾으면 [].
    툴팁 줄은 모두 가로 가운데 정렬(중심 x가 같음)이고 위아래로 촘촘히 붙어 있다.

    저장된 캡처에서 확인한 함정들:
    - 인벤토리 그림을 높이 100~200짜리 잡글자 줄로 읽는다 → 보통 줄 높이의 2.6배가 넘으면 버린다.
    - 룬·보석 툴팁은 중간에 빈 줄이 있다 → 줄 간격을 한 줄 건너뛴 만큼까지 허용한다.
    - 안내 줄·골드 숫자가 커서에 더 가깝다 → 가까운 덩어리가 아니라 '아이템 정보 줄이 많은' 덩어리를 고른다.
    - 툴팁이 안 떴는데 한 줄짜리 잡글자를 집는다 → 정보 줄이 2줄 미만이면 못 찾은 것으로 한다."""
    def mid(l):
        return l[1] + l[3] / 2
    if not lines:
        return []
    # 기준 줄 높이: 화면엔 작은 UI 글자도 많아 중앙값이 아니라 위쪽 1/4 지점(툴팁 글자 크기)을 쓴다
    ref = sorted(l[4] for l in lines)[len(lines) * 3 // 4]
    # 2배 남짓한 줄은 툴팁의 두 줄이 한 줄로 붙어 읽힌 것이라 남긴다(빼면 툴팁이 둘로 쪼개진다)
    lines = [l for l in lines if l[4] <= ref * 2.6]
    cover = [l for l in lines if l[1] - 20 <= cx <= l[1] + l[3] + 20]
    best, best_score = [], None
    for seed in cover:
        g = _grow(lines, seed, mid)
        info = []
        for l in g:  # 안내 줄 앞까지만 아이템 정보
            if is_hint(l[0]):
                break
            info.append(l)
        if len(info) < 2:
            continue
        dist = min(abs(l[2] + l[4] / 2 - cy) for l in info)
        score = len(info) - dist / 150
        if best_score is None or score > best_score:
            best, best_score = info, score
    return best


def _grow(lines, seed, mid):
    centered = [l for l in lines if abs(mid(l) - mid(seed)) < 45]
    # 아이콘이 낀 줄(작은 부적 Ⅲ U · 모드 메모)은 OCR이 조각내 중심이 어긋난다.
    # (예전에 붙이던 '(시세확인)' 딱지는 2026-12-09 걷어냈지만 개인 모드의 아이콘·메모는 남아 있다)
    # 가운데 줄들의 가로 범위 안에 들어가는 보통 높이 줄이면 같은 칸으로 본다.
    x0 = min(l[1] for l in centered) - 30
    x1 = max(l[1] + l[3] for l in centered) + 30
    h = sorted(l[4] for l in centered)[len(centered) // 2]
    col = [l for l in lines if l in centered or
           (x0 <= l[1] and l[1] + l[3] <= x1 and l[4] >= h * 0.8)]
    col.sort(key=lambda l: l[2])
    i = col.index(seed)
    group = [seed]
    for step in (-1, 1):  # 씨앗에서 위·아래로 줄 간격이 벌어지기 전까지
        j, prev = i + step, seed
        while 0 <= j < len(col):
            l = col[j]
            gap = (prev[2] - (l[2] + l[4])) if step < 0 else (l[2] - (prev[2] + prev[4]))
            if gap > h * 1.9:  # 빈 줄 하나(약 1.4줄)까지는 같은 툴팁
                break
            group.append(l)
            prev, j = l, j + step
    group.sort(key=lambda l: l[2])
    return group


def top_edge(img, group):
    """툴팁 상자의 위쪽 경계 y (img 좌표). 못 찾으면 None (그때는 아무것도 자르지 않는다).
    보관함 룬·보석 탭은 툴팁 바로 위에 칸 이름표(말·이스트·굴·벡스)가 있어서, 그 줄이 툴팁 줄에 섞여
    이름으로 읽혔다(굴 룬 → 이스트 룬).

    툴팁 안은 반투명 검정 바탕에 밝은 글자뿐이라 '중간 밝기' 픽셀이 거의 없다(실측 2~7%).
    바깥의 보관함 칸·돌 장식·아이템 그림은 중간 밝기가 많다(27~67%).
    그래서 툴팁 안이 확실한 가운데 줄에서 위로 훑어, '검은 빈 띠(이름 위 여백) 바로 위 한 줄 높이가
    중간 밝기투성이인 곳'을 경계로 본다. 저장된 캡처에서 확인한 함정:
    - 어두운 픽셀 비율만 보면, 색칠된 아이콘이 낀 이름 줄(건틀릿 [15E22] Ⅲ R U) 아래를 경계로 착각한다.
    - 툴팁이 반투명이라 밝은 돌 장식 위에서는 안쪽 바탕도 밝기 40을 넘는다 → '어둡다'는 60 미만으로 잡는다.
    - 짧은 이름(【영혼】·폴액스)은 그 줄도 가로로 보면 거의 검정이라 빈 띠처럼 보인다 → 바로 윗줄이 검지 않은 곳만 경계다."""
    if len(group) < 3:
        return None
    g = sorted(group, key=lambda l: l[2])
    body = g[1:]  # 맨 윗줄은 딸려 온 화면 글자일 수 있어 가로 범위에서 뺀다
    x0 = max(min(l[1] for l in body), 0)
    x1 = min(max(l[1] + l[3] for l in body), img.width)
    seed = g[len(g) // 2]
    lh = max(sorted(l[4] for l in g)[len(g) // 2], 12)
    y_from = seed[2] + seed[4] // 2
    y_to = max(g[0][2] - lh * 3, 0)
    if x1 - x0 < 60 or y_from - y_to < lh + 5:
        return None
    a = np.asarray(img.crop((x0, y_to, x1, y_from)).convert("RGB")).max(axis=2)
    dark = (a < 60).mean(axis=1)
    mid = ((a >= 60) & (a < 100)).mean(axis=1)
    win = 5
    for y in range(len(dark) - win, lh - 1, -1):
        if (dark[y:y + win].mean() >= 0.9          # 바로 아래: 툴팁의 검은 여백
                and dark[y - 3:y].mean() < 0.75    # 바로 위: 검지 않다 (칼같이 바뀌는 곳만)
                and mid[y - lh:y].mean() >= 0.2 and dark[y - lh:y].mean() < 0.75):  # 그 위 한 줄 높이: 바깥 그림
            return y_to + y
    return None


FIX = str.maketrans({"*": "+", "疊": "+", "田": "+", "弥": "+", "Ⅰ": "1", "Ø": "0", "⊘": "0",
                     "〔": "[", "〕": "]", "′": ""})


def rows(lines, img=None):
    """같은 높이에 있는 OCR 조각을 한 줄로 합치고(방어력: + 249) 흔한 오인식을 고친다.
    img 를 주면 [(글, 색)] 을, 아니면 [글] 을 돌려준다. 색은 그 줄 가장 왼쪽 조각의 글자색."""
    out = []
    for t, x, y, w, h in sorted(lines, key=lambda l: l[2]):
        if out and abs((y + h / 2) - out[-1][0]) < h / 2:
            out[-1][1].append((x, t, (x, y, w, h)))
        else:
            out.append([y + h / 2, [(x, t, (x, y, w, h))]])
    res = []
    for _, parts in out:
        parts.sort(key=lambda p: p[0])
        text = " ".join(p[1] for p in parts).translate(FIX).strip(" -")
        if img is None:
            res.append(text)
            continue
        x, y, w, h = parts[0][2]
        # 왼쪽 글자만 본다: 이름 뒤에 붙는 다른 색 글자(모드 메모, 예전의 '(시세확인)')와 섞이면 매직 파랑을 못 알아본다
        color = line_color(img, (x, y, max(h, w // 3), h))
        top = min(p[2][1] for p in parts)
        bottom = max(p[2][1] + p[2][3] for p in parts)
        left = min(p[2][0] for p in parts)
        right = max(p[2][0] + p[2][2] for p in parts)
        res.append((text, color, (top, bottom, left, right)))
    return res


# 줄 다시 읽기에 쓰는 Windows OCR 방식: (밝기 문턱, 확대 배율) 흑백 · (top-hat 크기, Otsu 흑백 여부)
# 2026-12-10 PP-OCR 줄 읽기(rec_reads)를 더하면서 (110, 2)·(70, 3)·(23, Otsu 없음)을 뺐다: 저장 캡처 전체
# (2560x1440 222장 + 1080p·4K 크기 흉내 98장씩)의 판독 결과가 7벌일 때와 한 글자도 다르지 않았고 Alt+Q 가 빨라졌다.
# (PP-OCR 없이 (23, Otsu 없음)만 뺐을 때는 4K 크기에서 '폴액스'를 놓쳤었다 — PP-OCR 이 없으면 7벌로 돌린다)
LINE_BW = ((70, 2), (90, 2))
TOPHAT = ((17, False), (23, True))
LINE_BW_FULL = ((70, 2), (90, 2), (110, 2), (70, 3))
TOPHAT_FULL = ((17, False), (23, True), (23, False))


def line_reads(crop, top, bottom, read, left=0, right=None, tophat=False):
    """툴팁 한 줄(원본 좌표 top~bottom, left~right)만 잘라 흑백으로 바꿔 다시 읽는다.
    게임 글꼴의 회색 이름·괄호 속 숫자는 통째 판독에서 자주 깨지는데(폴액스→포OH, (2)→(기)),
    줄 단위 + 흑백 + 확대가 가장 잘 읽혔다. 가로도 글자 근처로 좁혀야 한다:
    줄 전체 폭으로 자르면 보관함 격자·닫기 버튼이 섞여 짧은 이름을 못 읽는다(롱소드)."""
    y0, y1 = max(top - 5, 0), min(bottom + 5, crop.height)
    x0, x1 = max(left, 0), min(right or crop.width, crop.width)
    if y1 - y0 < 6 or x1 - x0 < 6:
        return []
    m = np.asarray(crop.crop((x0, y0, x1, y1)).convert("RGB")).max(axis=2)
    out = []
    for t, scale in (LINE_BW if rec.engines() else LINE_BW_FULL):
        im = Image.fromarray(np.where(m > t, 0, 255).astype(np.uint8))
        im = im.resize((im.width * scale, im.height * scale), Image.BICUBIC)
        pad = Image.new("L", (im.width + 80, im.height + 60), 255)
        pad.paste(im, (40, 30))
        text = " ".join(l[0] for l in read(pad)).translate(FIX).strip(" -")
        if text:
            out.append(text)
    if tophat:
        out += tophat_reads(crop, top, bottom, read)
    return out


HANJA = re.compile(r"[㐀-䶿一-鿿豈-﫿]")


def rec_reads(crop, top, bottom, left=0, right=None):
    """같은 줄을 PP-OCR 한국어 모델(rec.py)로 읽은 후보. 모델이 없으면 [].
    저장 캡처 이름 줄 측정(tests/bench_rec.py, 2026-12-10, 2560x1440 96장): 글자 그대로 맞힌 수가
    Windows 7벌 합쳐 61, v4 한 번 84, v5 한 번 78. 서로 맞히는 것이 달라 셋을 모두 후보로 둔다.
    v4 는 흑백(문턱 90)·위아래 여유 줄 높이의 35%, v5 는 원본 색·위아래 5픽셀·글자 범위로 좁힌 것이 가장 잘 읽혔다."""
    engs = rec.engines()
    if not engs:
        return []
    a = np.asarray(crop.convert("RGB"))
    x0, x1 = max(left, 0), min(right or a.shape[1], a.shape[1])
    h = bottom - top
    out = []
    m = max(int(h * 0.35), 2)
    line = a[max(top - m, 0):min(bottom + m, a.shape[0]), x0:x1]
    if line.size and "v4" in engs:
        out.append(engs["v4"].read([rec.to_bgr(np.where(line.max(axis=2) > 90, 0, 255).astype(np.uint8))])[0][0])
    line = a[max(top - 5, 0):min(bottom + 5, a.shape[0]), x0:x1]
    cols = np.where((line.max(axis=2) > 90).sum(axis=0) >= 2)[0] if line.size else []
    if len(cols) and "v5" in engs:
        pad = line.shape[0] // 2
        out.append(engs["v5"].read([rec.to_bgr(line[:, max(cols[0] - pad, 0):cols[-1] + pad + 1])])[0][0])
    # 한국어 모델 글자표엔 한자도 있어 아이콘·테두리를 '水·李·道'로 읽는다. 게임 툴팁엔 한자가 없으니 지운다
    # ('水방어력:441' 이 베이스 줄 거르기(rolls.BASE_ROW)를 빠져나가 옵션 '방어력 +17' 자리를 차지했다)
    out = [HANJA.sub("", t).translate(FIX).strip(" -") for t in out]
    return [t for t in out if t]


def tophat_reads(crop, top, bottom, read):
    """배경 지우기: 글자는 획이 가늘고(2~3픽셀) 배경 무늬(보관함 격자·돌 장식·아이템 그림)는 굵다.
    '주변보다 밝은 가는 선'만 남기는 top-hat 필터를 쓰면 배경이 거의 사라진다.
    밝기 기준 흑백으로는 끝내 못 읽던 장식 테두리 위의 회색 '폴액스'가 이걸로 읽혔다.

    첫 판독이 글자 일부만 잡아 줄 높이를 반쯤으로 준 경우가 있어서(top~bottom 이 글자를 자름),
    위아래로 한 줄씩 넉넉히 잘라 읽고 그중 이 줄 높이에 걸친 것만 고른다. 가로는 전체 폭."""
    lh = 36
    y0, y1 = max(top - lh, 0), min(bottom + lh, crop.height)
    m = np.asarray(crop.crop((0, y0, crop.width, y1)).convert("RGB")).max(axis=2)
    big = cv2.resize(m, (m.shape[1] * 3, m.shape[0] * 3), interpolation=cv2.INTER_CUBIC)
    mid = ((top + bottom) / 2 - y0) * 3 + 30  # 확대·여백 뒤 이 줄의 세로 중심
    out = []
    for k, otsu in (TOPHAT if rec.engines() else TOPHAT_FULL):
        th = cv2.morphologyEx(big, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        if otsu:
            _, bw = cv2.threshold(th, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        else:
            bw = 255 - np.clip(th.astype(np.float32) * 3, 0, 255).astype(np.uint8)
        pad = cv2.copyMakeBorder(bw, 30, 30, 40, 40, cv2.BORDER_CONSTANT, value=255)
        for text, x, y, w, h in read(Image.fromarray(pad)):
            if y - 12 <= mid <= y + h + 12:
                text = text.translate(FIX).strip(" -=")
                if text:
                    out.append(text)
    return out


def bbox(group, pad=12):
    return (min(l[1] for l in group) - pad, min(l[2] for l in group) - pad,
            max(l[1] + l[3] for l in group) + pad, max(l[2] + l[4] for l in group) + pad)


def variants(crop):
    """OCR 입력 후보들: (이름, 이미지)."""
    big = crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS)
    a = np.asarray(big.convert("RGB"))
    m = a.max(axis=2)
    bw = np.where(m > 90, 0, 255).astype(np.uint8)  # 글자=검정, 배경=흰색
    return [("raw2x", big), ("bw2x", Image.fromarray(bw))]


def line_color(crop, box):
    """줄 영역에서 밝은 픽셀(글자)의 평균 색 (r, g, b)."""
    x, y, w, h = box
    a = np.asarray(crop.convert("RGB"))[max(y, 0):y + h, max(x, 0):x + w].reshape(-1, 3)
    if not len(a):
        return None
    bright = a[a.max(axis=1) > 90]
    if not len(bright):
        return None
    return tuple(int(v) for v in bright.mean(axis=0))
