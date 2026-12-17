"""화면 모양을 한 곳에서 정한다: 색·글자 크기·간격, 직접 그린 아이콘, 단추·글쇠 모양.

시세 창·안내 창(overlay/app.py)과 설치 창(installer/setup_main.py)이 같이 쓴다.
tkinter 와 표준 라이브러리만 쓴다 (설치 파일에는 그림 라이브러리가 들어가지 않는다).

정해 둔 것 (모양을 바꿀 때는 여기만 고친다)
- 색은 역할로 나눈다: 바탕(BG) · 한 단 올린 면(RAISED) · 선(LINE) · 글자 3단(INK > INK2 > INK3) · 강조(GOLD) · 상태 4색.
  상태색(GOOD·WARN·BAD·INFO)은 판정 한 줄과 그 표식에만 쓴다. 문단 전체를 칠하지 않는다.
  금색은 '그 창에서 가장 중요한 단추', '켜진 상태', 구역 제목에만 쓴다.
  글자색은 모두 바탕 위에서 명암비 4.5:1 을 넘는다 (가장 흐린 INK3 이 5.3:1).
- 글자는 맑은 고딕 한 가지. 크기는 9 · 10 · 11 · 13 · 16 다섯 단만 쓴다.
- 아이콘은 이모지·특수문자로 흉내 내지 않고 직접 그린다 (화면 배율에 맞춘 크기로, 가장자리를 매끈하게).
- 길이는 포인트로 적고 px() 로 화면 배율에 맞춘다.
"""
import base64
import math
import struct
import tkinter as tk
import tkinter.font as tkfont
import zlib

BG, RAISED, RAISED_HI = "#161412", "#24201b", "#302c26"
LINE, EDGE = "#3b362d", "#4d4536"
INK, INK2, INK3 = "#ebe4d4", "#b9b09d", "#908878"
GOLD, GOLD_HI, GOLD_DIM = "#d4af55", "#e8cb7b", "#7a6737"
GOOD, WARN, BAD, INFO = "#73d885", "#f1af57", "#fb7668", "#92c3f2"
# 아이템 등급 딱지 색: 게임에서 쓰는 등급 색을 어두운 바탕에서 읽히게 조금 밝힌 것
QUALITY = {"유니크": "#cab584", "세트": "#73d885", "매직": "#95a4f6", "레어": "#eada78", "크래프트": "#f6a14f",
           "룬워드": GOLD}
FAMILY = "맑은 고딕"
META, SMALL, BODY, NAME, BIG = 9, 10, 11, 13, 16


def font(size, bold=False):
    return (FAMILY, size, "bold" if bold else "normal")


def px(widget, pt):
    """포인트 → 지금 화면 배율의 픽셀."""
    return int(round(widget.winfo_fpixels(f"{pt}p")))


def metrics(widget, f):
    """(줄 높이, 글자 밑으로 내려가는 높이) 픽셀. 크기가 다른 글자를 한 줄에 놓을 때 밑선을 맞추는 데 쓴다."""
    obj = tkfont.Font(root=widget, font=f)
    return obj.metrics("linespace"), obj.metrics("descent")


def measure(widget, f, text):
    """그 글자 모양으로 썼을 때의 글 너비(픽셀)."""
    return tkfont.Font(root=widget, font=f).measure(text)


def label(parent, text, size=BODY, color=INK, bold=False, wrap=0, bg=BG, **kw):
    """글 한 덩이. 여백 없는 맨 글자 (간격은 놓는 쪽에서 정한다)."""
    return tk.Label(parent, text=text, bg=bg, fg=color, font=font(size, bold), justify="left", anchor="w",
                    wraplength=wrap, bd=0, padx=0, pady=0, highlightthickness=0, **kw)


# ---------- 아이콘 ----------
def _turn(pts, deg, scale=1.0, cx=8.0, cy=8.0):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(cx + ((x - cx) * c - (y - cy) * s) * scale, cy + ((x - cx) * s + (y - cy) * c) * scale) for x, y in pts]


_PIN_BODY = [(6.2, 2.2), (5.9, 7.0), (3.3, 9.4), (12.7, 9.4), (10.1, 7.0), (9.8, 2.2)]


def _pin(filled):
    """압정. 비스듬히 꽂힌 모양 (채운 것 = 고정된 상태)."""
    def t(pts):
        return _turn(pts, 40, 0.92)
    lines = [("line", t([(4.9, 2.2), (11.1, 2.2)]), 1.5), ("line", t(_PIN_BODY), 1.5),
             ("line", t([(8.0, 9.4), (8.0, 15.2)]), 1.5)]
    return ([("fill", t(_PIN_BODY))] if filled else []) + lines


# 16칸 격자 위에 그린다: 선(점들, 굵기) · 면(점들) · 점(가운데, 반지름)
ICONS = {
    "diamond": [("fill", [(8, 1.2), (14.8, 8), (8, 14.8), (1.2, 8)])],
    "check": [("line", [(2.8, 8.6), (6.4, 12.2), (13.2, 4.2)], 2.0)],
    "cross": [("line", [(3.8, 3.8), (12.2, 12.2)], 2.0), ("line", [(12.2, 3.8), (3.8, 12.2)], 2.0)],
    "dash": [("line", [(3.5, 8), (12.5, 8)], 2.0)],
    "dot": [("dot", (8, 8), 2.6)],
    "down": [("line", [(3.2, 5.8), (8, 10.6), (12.8, 5.8)], 1.8)],
    "up": [("line", [(3.2, 10.4), (8, 5.6), (12.8, 10.4)], 1.8)],
    "pin": _pin(False),
    "pin_on": _pin(True),
}


def _covered(shapes, x, y):
    for shape in shapes:
        if shape[0] == "line":
            pts, half = shape[1], shape[2] / 2
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                dx, dy = bx - ax, by - ay
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1.0)))
                if math.hypot(x - ax - t * dx, y - ay - t * dy) <= half:
                    return True
        elif shape[0] == "fill":
            pts, inside = shape[1], False
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                    inside = not inside
            if inside:
                return True
        elif math.hypot(x - shape[1][0], y - shape[1][1]) <= shape[2]:
            return True
    return False


def _png(size, shapes, fg, bg, fine=4):
    """아이콘을 그 크기의 그림(PNG)으로. 한 칸을 fine×fine 으로 잘게 나눠 덮인 만큼 색을 섞는다 (가장자리가 매끈해진다)."""
    front = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    back = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    unit, raw = 16.0 / size, bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            hit = sum(_covered(shapes, (x + (i + 0.5) / fine) * unit, (y + (j + 0.5) / fine) * unit)
                      for j in range(fine) for i in range(fine)) / (fine * fine)
            raw += bytes(round(b + (f - b) * hit) for f, b in zip(front, back))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def icon(widget, name, pt, color, bg=BG):
    """직접 그린 아이콘 그림. pt: 한 변(포인트). 한 번 그린 것은 그 창 뿌리에 붙여 두고 다시 쓴다
    (Tk 는 붙들고 있지 않은 그림을 지워 버린다)."""
    root = widget._root()
    cache = root.__dict__.setdefault("_uistyle_icons", {})
    key = (name, max(px(widget, pt), 6), color, bg)
    if key not in cache:
        cache[key] = tk.PhotoImage(master=root, data=base64.b64encode(_png(key[1], ICONS[name], color, bg)))
    return cache[key]


def icon_label(parent, name, pt, color, bg=BG, **kw):
    return tk.Label(parent, image=icon(parent, name, pt, color, bg), bg=bg, bd=0, padx=0, pady=0,
                    highlightthickness=0, **kw)


# ---------- 부품 ----------
def button(parent, text, command, primary=False):
    """단추. primary: 그 창에서 가장 중요한 한 개(금색). 마우스를 올리면 밝아진다."""
    base, hover, fg = (GOLD, GOLD_HI, BG) if primary else (RAISED, RAISED_HI, INK)
    b = tk.Button(parent, text=text, command=command, bg=base, fg=fg, activebackground=hover, activeforeground=fg,
                  disabledforeground=INK3, relief="flat", bd=0, padx=px(parent, 16), pady=px(parent, 4),
                  font=font(SMALL, primary), cursor="hand2", highlightthickness=0)
    b.colors = (base, hover)
    b.bind("<Enter>", lambda _e: str(b["state"]) != "disabled" and b.config(bg=hover))
    b.bind("<Leave>", lambda _e: str(b["state"]) != "disabled" and b.config(bg=base))
    return b


def enable(b, on):
    """단추를 켜고 끈다. 꺼진 단추는 색을 빼서 누를 수 없음을 보여 준다."""
    b.config(state="normal" if on else "disabled", bg=b.colors[0] if on else RAISED, cursor="hand2" if on else "arrow")


def keycaps(parent, combo, bg=BG):
    """'Alt+Q' → 글쇠 모양(Alt, Q)과 그 사이의 +."""
    row = tk.Frame(parent, bg=bg)
    for i, part in enumerate(p for p in combo.split("+") if p):
        if i:
            label(row, "+", META, INK3, bg=bg).pack(side="left", padx=px(row, 2))
        cap = tk.Frame(row, bg=LINE)  # 1픽셀 테두리
        tk.Label(cap, text=part, bg=RAISED, fg=INK, font=font(META, True), bd=0, padx=px(row, 5),
                 pady=px(row, 1)).pack(padx=1, pady=1)
        cap.pack(side="left")
    return row


def mark_row(parent, text, name=None, color=INK3, wrap=0, fg=INK, sub=None, size=SMALL, bg=BG):
    """앞에 작은 표식(체크·점 등)을 그리고 글을 붙인 한 줄. 글이 여러 줄로 넘어가도 표식 옆으로 가지런히 내려온다.
    sub: 그 아래에 덧붙이는 흐린 설명."""
    row = tk.Frame(parent, bg=bg)
    gutter = px(row, 15)
    row.grid_columnconfigure(0, minsize=gutter)
    if name:
        top = (metrics(row, font(size))[0] - px(row, 8)) // 2  # 첫 줄 글자 높이의 가운데에 오게
        icon_label(row, name, 8, color, bg).grid(row=0, column=0, sticky="nw", pady=(max(top, 0), 0))
    label(row, text, size, fg, wrap=max(wrap - gutter, 0), bg=bg).grid(row=0, column=1, sticky="w")
    if sub:
        label(row, sub, META, INK2, wrap=max(wrap - gutter, 0), bg=bg).grid(row=1, column=1, sticky="w",
                                                                           pady=(px(row, 1), 0))
    return row


class Bar:
    """가는 막대 (0~1). 시세 창의 '닫히기까지 남은 시간'과 설치 진행에 쓴다. track 을 놓는 것은 쓰는 쪽에서."""

    def __init__(self, parent, color=GOLD, back=LINE, height=2):
        self.height = height
        self.track = tk.Frame(parent, bg=back, height=height)
        self.fill = tk.Frame(self.track, bg=color, height=height)

    def set(self, part, color=None):
        if color:
            self.fill.config(bg=color)
        if part <= 0:
            self.fill.place_forget()
        else:
            self.fill.place(x=0, y=0, relwidth=min(part, 1.0), height=self.height)
