"""판매 목록 → 카큐 판매글 txt.

단축키는 settings.json 의 hotkeys (기본 Alt+A · Alt+S · Alt+D)
담기: 커서 아래 아이템을 판매 목록에 담는다 (툴팁 판독 결과를 data/sell_list.json 에 저장)
빼기: 방금 담은 것 빼기
글 만들기: 카큐 최신 거래를 받고, 바탕화면에 판매글 txt 를 만든다

값은 프로그램이 정하지 않는다 (2026-12-09 사용자 결정: 래더 시즌 초반과 중후반의 시세 차이가 커서
'보통 가격' 하나를 정할 수 없다). 글의 가격 칸은 비워 두고(____cp) 사용자가 채운다.
옆의 '_참고.txt' 파일에 아이템마다 분류(싸고 잘 팔림 등)와 최근 낙찰 몇 건(날짜 · 낙찰가 · 글 제목)을 그대로 적는다
(판매글 파일은 통째로 붙여 넣을 수 있게 [제목]·[본문]만).
"""
import contextlib
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apppaths  # noqa: E402

ROOT = apppaths.HOME
_K = apppaths.hotkeys()  # 안내 글에 실제 설정된 단축키 이름을 쓴다
K_PRICE, K_ADD, K_UNDO, K_WRITE = (_K[k][2] for k in ("price", "sell_add", "sell_undo", "sell_write"))
LIST = ROOT / "data" / "sell_list.json"
HISTORY = ROOT / "data" / "sell_history"
TIMING = ROOT / "data" / "sell_timing.json"  # 지난번 판매글 만드는 데 걸린 초 (다음 예상 시간용)
FRESH_MIN = 60   # 거래 자료가 이보다 새것이면 판매글을 쓸 때 카큐에서 다시 받지 않는다 (프로그램이 스스로 받아 두므로)
REFRESH = [  # 거래 자료 갱신 순서
    # 한 번에 최대 300쪽(밀린 구간은 3초 간격이라 약 15분). 더 밀린 구간은 남겨 두었다가 다음 번에 이어 받는다(collect 의 gap 표식).
    ["collect", "--pages", "300"],
    ["history"],
]
QUICK_REFRESH = [["collect", "--pages", "60"], ["history"]]  # 판매글 만들 때: 약 2분 몫만
QUICK_TIMEOUT = {"collect": 300, "history": 300}
STEP_TIMEOUT = {"collect": 1800, "history": 900}  # 단계마다 이 초가 지나도 안 끝나면 멈춘다 (멈춘 채 갱신이 영영 막히지 않게)
STEP_WORD = {"collect": "카오스큐브에서 받기", "history": "거래 자료 계산"}  # 사용자에게 보이는 단계 이름


def fail_reason(step, err):
    """하위 작업이 실패한 까닭을 사용자 말로 (팝업·아이콘 설명에 나간다. 원문은 로그에만)."""
    err = err or ""
    if "HTTP Error 429" in err or "HTTP Error 403" in err or "HTTP Error 401" in err:
        return "카오스큐브가 요청을 잠시 막음"
    if "응답의 모양이 달라졌습니다" in err:
        return "카오스큐브 응답 모양이 바뀜 (새 버전이 필요할 수 있음)"
    if "URLError" in err or "timed out" in err or "getaddrinfo" in err or "TimeoutError" in err:
        return "인터넷 연결 문제"
    return f"{STEP_WORD.get(step, step)} 실패"
CAT_WORDS = {"cheap_good": "싸고 잘 팔림", "cheap_bad": "싸고 잘 안 팔림", "rich_good": "비싸고 잘 팔림",
             "rich_bad": "비싸고 잘 안 팔림", "none": "거래 기록 없음", "hold": "판단 보류"}  # tools/history.py 와 같다
FIELDS = ("title", "short", "kind", "opts", "cat", "rows", "old")
_refreshing = threading.Lock()  # 자동 갱신과 판매글 만들기가 동시에 수집하지 않게
_stop = threading.Event()       # 끄기·'시세 자동 받기' 끄기: 돌고 있는 갱신을 멈춘다
_proc = None                    # 지금 돌고 있는 수집·계산 프로세스

# ---------- 툴팁 줄 → 카큐 은어 ----------
TABS = {"변신기술": "변신", "혼돈기술": "혼돈", "악마기술": "악마", "기괴기술": "기괴", "원소기술": "엘리",
        "소환기술": "소환", "화염기술": "화염", "냉기기술": "냉기", "번개기술": "번개", "독과뼈기술": "독뼈",
        "저주": "저주", "전투기술": "전투", "함성": "함성", "숙련": "숙련", "방어오라": "방오", "공격오라": "공오",
        "투창과창기술": "자벨", "활과쇠뇌기술": "활", "지속효과와마법기술": "지속", "덫": "덫",
        "그림자단련": "그림자", "무술": "무술"}
TAB_RE = "|".join(sorted(TABS, key=len, reverse=True))
N = r"\D{0,2}(\d+)"
SLANG = [  # (띄어쓰기 없앤 줄에 맞출 정규식, 만들 말) — 위에서부터 한 줄에 하나만
    (rf"^모든기술{N}", "{}스킬"),
    (rf"^[가-힣]+기술레벨{N}", "{}스킬"),
    (rf"^({TAB_RE}){N}", "tab"),
    (rf"^장착시{N}레벨명상", "{}메디"),
    (rf"^모든저항{N}", "{}올레"),
    (rf"^시전속도{N}", "{}패캐"),
    (rf"^공격속도{N}", "{}공속"),
    (rf"^달리기/?걷기속도{N}", "{}달려"),
    (rf"^피해{N}%?증가", "{}증뎀"),
    (rf"^방어력{N}%증가", "{}%방"),
    (rf"^명중률보너스{N}", "{}명보"),
    (rf"^강타확률{N}", "{}강타"),
    (rf"^{N}치명타", "{}치타"),
    (rf"^치명적공격{N}", "{}치명"),
    (r"^대상의방어력무시", "방무"),
    (rf"^적중당생명력{N}", "{}라흡"),
    (rf"^적중당마나{N}", "{}마흡"),
    (r"^생명력\+?(\d+)$", "{}피"),
    (r"^마나\+?(\d+)$", "마나{}"),
    (rf"^모든능력치{N}", "올스탯{}"),
    (r"^힘\+?(\d+)$", "힘{}"),
    (r"^민첩\+?(\d+)$", "민첩{}"),
    (rf"^마법아이템발견확률{N}", "{}매찬"),
    (rf"^괴물에게서얻는금화{N}", "{}삥"),
    (rf"^번개저항{N}", "{}라레"),
    (rf"^화염저항{N}", "{}파레"),
    (rf"^냉기저항{N}", "{}콜레"),
    (rf"^독저항{N}", "{}포레"),
    (rf"^타격회복속도{N}", "{}타회"),
    (rf"^(번개|화염|냉기|독)기술피해{N}", "elem"),  # 화염 기술 피해 +15% → 15화피
    (rf"^경험치획득량{N}", "경험치{}"),
    (rf"^마법흡수{N}", "마법흡수{}"),
    (rf"^{N}([가-힣]+)[\(\[]([가-힣]+)전용[\)\]]?$", "skill"),  # +3 화염벽(원소술사 전용)
]
OCR_FIX = [("피매", "피해"), ("시집에", "시전"), ("시집", "시전"), ("발어력", "방어력"), ("학률", "확률"),
           ("뽝률", "확률"), ("팔력", "활력"), ("기숱", "기술"), ("레빨", "레벨")]  # 게임 폰트 판독에서 자주 나는 오타
ELEM = {"번개": "번피", "화염": "화피", "냉기": "냉피", "독": "독피"}
NICK = {  # 카큐에서 흔히 쓰는 줄임 이름
    "콜로서스 볼즈": "콜불", "크리스탈 소드": "크소", "브로드 소드": "브로드", "롱 소드": "롱소",
    "더스크 슈라우드": "더스크", "메이지 플레이트": "메이지", "아콘 플레이트": "아콘", "다이어뎀": "다이어뎀",
    "모너크": "모너크", "세이크리드 타아지": "세이크리드 타아지", "피닉스": "피닉스",
}



def fix_digits(s):
    s = re.sub(r"(?<=[\d+])[Il|]|[Il|](?=\d)", "1", s)
    return re.sub(r"(?<=[\d+])[OoØ]|[OoØ](?=\d)", "0", s)


def norm(raw):
    s = fix_digits(raw).replace(" ", "")
    for a, b in OCR_FIX:
        s = s.replace(a, b)
    return s


def slang_text(s, charm=False):
    """띄어쓰기 없앤 한 줄 → 은어 (못 만들면 None)."""
    for pat, fmt in SLANG:
        m = re.search(pat, s)
        if not m:
            continue
        if fmt == "tab":
            tab, n = TABS[m.group(1)], m.group(2)
            return f"{tab}스킬" if charm and n == "1" else f"{n}{tab}"
        if fmt == "skill":
            return f"{m.group(1)}{m.group(2)}"
        if fmt == "elem":
            return f"{m.group(2)}{ELEM[m.group(1)]}" if int(m.group(2)) >= 5 else None  # 1% 는 오독
        return fmt.format(*m.groups())
    return None


def slang_one(cands, charm=False):
    """한 줄의 판독 후보들 → 은어 하나 (못 만들면 None). 첫 판독이 숫자를 놓쳐도 다른 후보로 채운다."""
    for raw in cands:
        s = norm(raw)
        if "~" in s:  # 모드가 이름 아래 붙인 옵션 범위 메모(시전속도 25~35%)는 내 옵션이 아니다
            return None
        w = slang_text(s, charm)
        if w:
            return w
    return None


def kind_of(w):
    return re.sub(r"\d+", "#", w)


def memo_ranges(texts):
    """모드 메모 줄('시전속도 25~35%', '마나 89~112/마흡 +3~8') → {은어 종류: (최소, 최대)}.
    읽은 수치가 이 범위를 벗어나면 잘못 읽은 것이다 (시전속도 +31% → '+1%')."""
    out = {}
    for raw in texts:
        s = norm(raw)
        if "~" not in s:
            continue
        for seg in s.split("/"):
            m = re.search(r"(\d+)~(\d+)", seg)
            if not m:
                continue
            lo_txt = seg[:m.start()] + m.group(1) + seg[m.end():]
            w = slang_text(lo_txt)
            if w:
                out[kind_of(w)] = (int(m.group(1)), int(m.group(2)))
    return out


def checked_words(read, texts, alts):
    """유니크·세트·룬워드: 시세 창이 게임 범위와 대조해 정한 수치(matcher.last['read'])로 만든 은어 → {줄 번호: (은어, 변동옵인가)}.
    첫 판독 글을 그대로 쓰면 시세 창은 맞는데 판매글만 틀린다 ('모든 저항 12' → '2올레', '공격 속도 80%' → '8공속').
    수치가 범위 밖이거나 못 읽은 줄은 은어가 None 이다 — 틀린 숫자를 적느니 뺀다."""
    out = {}
    for x in read or []:
        r = x["row"]
        out[r] = (None, False)
        if not x["ok"] or r >= len(texts):
            continue
        nums = {abs(v) for v in x["vals"]}
        for raw in [x["text"], texts[r]] + list(alts[r]):  # 게임 문구로 못 만들면 읽은 글로 — 단, 수치가 같을 때만
            w = slang_text(norm(raw))
            n = re.search(r"\d+", w or "")
            if w and (not n or int(n.group()) in nums):
                out[r] = (w, x["var"])
                break
    return out


def slang(texts, alts=None, charm=False, checked=None, limit=None):
    """툴팁 줄들 → 은어 목록 (위에서부터). checked: checked_words 의 결과 — 있는 줄은 그 값을 쓴다.
    limit: 이보다 많으면 고정 옵션부터 뺀다 (변동옵이 값을 가른다)."""
    alts = alts or [[] for _ in texts]
    checked = checked or {}
    ranges = memo_ranges(list(texts) + [a for al in alts for a in al])
    out = []  # (줄 번호, 은어, 중요도: 0 대조한 변동옵 · 1 대조한 고정 옵션 · 2 읽은 그대로)
    for r, (t, a) in enumerate(zip(texts, alts)):
        if r in checked:
            w, var = checked[r]
            if w:
                out.append((r, w, 0 if var else 1))
            continue
        w = slang_one([t] + list(a), charm)
        if not w:
            continue
        k, num = kind_of(w), re.search(r"\d+", w)
        if k in ranges and num and not ranges[k][0] <= int(num.group()) <= ranges[k][1]:
            continue  # 범위 밖 = 오독
        out.append((r, w, 2))
    seen, keep = set(), []  # 같은 종류(패캐·스킬…)가 두 번 나오면 대조한 것, 그다음 첫 것만
    for x in sorted(out, key=lambda x: (x[2] == 2, x[0])):
        if kind_of(x[1]) not in seen:
            seen.add(kind_of(x[1]))
            keep.append(x)
    if limit and len(keep) > limit:
        keep = sorted(keep, key=lambda x: (x[2], x[0]))[:limit]
    return [w for _, w, _ in sorted(keep)]


def vote(pattern, texts):
    """여러 판독 글에서 pattern 의 첫 그룹을 다수결."""
    found = [m.group(1) for t in texts for m in [re.search(pattern, fix_digits(t).replace(" ", ""))] if m]
    return max(set(found), key=found.count) if found else None


def money(v):
    if v >= 10000:
        return f"{v / 10000:.1f}".rstrip("0").rstrip(".") + "만"
    if v >= 1000:
        return f"{v / 1000:.1f}".rstrip("0").rstrip(".") + "천"
    return str(int(v))


# ---------- 판독 결과 → 판매 항목 ----------
def item_from(info, scan):
    """팝업을 만들 때 정리해 둔 결과(matcher.last)와 담을 때 읽은 툴팁(scan) → 판매 항목 dict.
    info 가 없으면(이름을 못 읽었거나 판정을 거절함) None."""
    if not info:
        return None
    texts = scan["texts"]
    alts = scan.get("alts") or [[] for _ in texts]
    every = list(texts) + [a for al in alts for a in al] + list(scan.get("extra") or [])
    kind, ko, eth = info.get("kind") or "", info["ko"], bool(info.get("eth"))
    charm = "부적" in ko
    named = checked_words(info.get("read"), texts, alts)
    opts = slang(texts[1:], alts[1:], charm=charm, checked={r - 1: v for r, v in named.items() if r}, limit=7)
    short = ko
    if kind == "룬워드":
        base = info.get("base") or ""
        base = NICK.get(base, base)
        title = f"{'에테 ' if eth else ''}{base} {ko}".strip()
    elif kind == "흰템":
        want = info.get("variant") or ""
        sk = re.search(r"(\d)솟", want)
        sock = sk.group(1) if sk and sk.group(1) != "0" else None
        hole = f"{sock}솟 " if sock else "노솟 " if sk else ""  # 홈 수를 못 읽었으면 적지 않는다
        sup = "고급 " if "고급" in want else ""
        title = f"{'에테' if eth else '노에테'} {hole}{sup}{ko}"
        deff = vote(r"^방어력:(\d{1,4})$", every)
        if deff:
            title += f" {deff}방"
        opts = [o for o in opts if not o.endswith("솟")]
        short = NICK.get(ko, ko)
    elif kind in ("매직", "레어", "크래프트", "매직/레어"):
        words = info.get("words") or ""
        if words:
            opts = words.split()
        title = f"{kind} {ko}"
        if charm and "거대" in ko:
            tab = next((o for o in opts if o.endswith("스킬참")), None)  # '혼돈스킬참' → 제목 '혼돈스킬 27피참'
            life = next((o for o in opts if re.fullmatch(r"\d+피", o)), None)
            if tab:
                title = f"{tab[:-1]} {life}참" if life else tab
                opts = [o for o in opts if o not in (tab, life)]
        short = title
    else:  # 유니크·세트·재료
        title = ko
        if info.get("en") == "Hellfire Torch" and info.get("variant") not in (None, "미확", "묻지마"):
            title = f"{info['variant']} {ko}"
        if kind in ("유니크", "세트") and eth:
            title = "에테 " + title
    return {"title": title, "short": short, "kind": kind, "opts": opts[:7], "cat": info.get("cat") or "hold",
            "rows": [list(r[:4]) for r in (info.get("rows") or [])[:5]],
            "old": [list(r[:4]) for r in (info.get("old") or [])[:3]]}  # 30일 지났지만 드물어서 남긴 비싼 낙찰


def load():
    if LIST.exists():
        try:
            return json.loads(LIST.read_text(encoding="utf-8"))
        except ValueError:  # 깨진 파일이면 빈 목록으로 (옆에 남겨 둔다)
            LIST.replace(LIST.with_name("sell_list.broken.json"))
    return []


def save(items):
    LIST.parent.mkdir(parents=True, exist_ok=True)
    apppaths.write_text(LIST, json.dumps(items, ensure_ascii=False, indent=1))  # 쓰는 도중 꺼져도 목록이 깨지지 않게


KEYS_ADD = f"{K_UNDO} 방금 담은 것 빼기 · {K_WRITE} 판매글 만들기"
KEYS_UNDO = f"{K_ADD} 담기 · {K_WRITE} 판매글 만들기"


def names(items):
    """판매 목록을 이름만 한 줄로."""
    return " · ".join(it["title"] for it in items) if items else "(비어 있음)"


def fail(reason, items=None):
    """담지 못했을 때 팝업 글."""
    items = load() if items is None else items
    return ("판매 목록에 담지 못했습니다\n▶ 아이템을 읽지 못했어요\n"
            f"   {reason} · 아이템 위에 마우스를 올린 채로 다시 {K_ADD}\n"
            f"지금 판매 목록 {len(items)}개 (그대로)\n{names(items)}\n ")


def add(scan_data, result, matcher):
    """scan_data: {'texts','colors','extra','alts','capture','box'} → (담겼나, 팝업 글). 이미 담긴 것이면 담겼나 = None.
    result 는 방금 그 툴팁으로 만든 팝업 글, matcher.last 는 그때 정리해 둔 결과다."""
    it = item_from(getattr(matcher, "last", None), scan_data)
    items = load()
    if not it:
        return False, fail(result.split("\n")[0], items)
    box = scan_data.get("box")
    for old in items:
        # 이름도 툴팁 자리도 같으면 같은 아이템이다 (F1 을 또 누른 것 — 워트의 의족이 두 번 담겼다).
        # 툴팁은 커서가 아니라 아이템 칸에 붙어 뜨므로, 긴 아이템 위에서 커서를 옮겨도 자리가 같다.
        ob = old["scan"].get("box")
        if box and ob and old["title"] == it["title"] and all(abs(x - y) <= 8 for x, y in zip(box, ob)):
            return None, (f"이미 담은 아이템입니다 (다시 담지 않았습니다)\n▶ {it['title']}\n"
                          f"   같은 아이템에서 또 눌렀습니다 · 잘못 담았으면 {K_UNDO} 로 빼세요\n"
                          f"지금 판매 목록 {len(items)}개 (그대로)\n{names(items)}\n{KEYS_ADD}")
    # table: 담을 때 거래 자료가 언제 것인지. 판매글을 쓸 때 자료가 그대로면 다시 읽지 않는다
    items.append({"scan": scan_data, **it, "added": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "table": list(getattr(matcher, "mtime", None) or ())})
    save(items)
    opts = f" · {' / '.join(it['opts'])}" if it["opts"] else ""
    return True, (f"판매 목록에 담았습니다 ({len(items)}개째)\n▶ + {it['title']}\n"
                  f"   {CAT_WORDS.get(it['cat'], '판단 보류')}{opts} · 가격은 판매글에서 직접 적어요\n"
                  f"지금 판매 목록 {len(items)}개\n{names(items)}\n{KEYS_ADD}")


def undo():
    """→ (뺐나, 팝업 글)."""
    items = load()
    if not items:
        return False, ("뺄 것이 없습니다\n▶ 판매 목록이 비어 있습니다\n"
                       f"   팔 아이템에 마우스를 올리고 {K_ADD} 로 담아 주세요\n ")
    gone = items.pop()
    save(items)
    return True, (f"판매 목록에서 뺐습니다\n▶ − {gone['title']}\n   남은 판매 목록 {len(items)}개\n"
                  f"{names(items)}\n{KEYS_UNDO}")


def duration(sec):
    sec = int(sec)
    return f"{sec // 60}분 {sec % 60}초".replace(" 0초", "") if sec >= 60 else f"{sec}초"


def eta():
    """거래 자료를 다시 받고 판매글을 만드는 데 걸릴 초 (지난번 걸린 시간, 없으면 3분 30초)."""
    try:
        return max(int(json.loads(TIMING.read_text(encoding="utf-8"))["sec"]), 30)
    except Exception:
        return 210


def will_fetch():
    """판매글을 쓰기 전에 거래 자료부터 다시 받나: 자료가 낡았고(FRESH_MIN 분 이상) 지금 받고 있지 않을 때만."""
    return data_age_min() >= FRESH_MIN and not busy()


def started(n, sec, fetch=True):
    """판매글 단축키를 눌렀을 때 팝업 글. sec: 예상 초. fetch: 자료를 다시 받고 쓰나 (will_fetch)."""
    if not fetch:
        return (f"판매글 만들기를 시작했습니다 ({n}개)\n▶ 만드는 중 · 몇 초면 됩니다\n"
                "   받아 둔 거래 자료로 바로 씁니다\n"
                "다 되면 다시 띄워서 알려 드릴게요.\n ")
    rounded = -(-sec // 30) * 30  # 30초 단위로 올림
    done_at = time.strftime("%H:%M", time.localtime(time.time() + rounded))
    return (f"판매글 만들기를 시작했습니다 ({n}개)\n▶ 만드는 중 · 약 {duration(rounded)} 걸립니다\n"
            f"   {done_at}쯤 끝납니다 · 카오스큐브 최신 거래를 받는 중\n"
            "이 창은 곧 닫힙니다. 다 되면 다시 띄워서 알려 드릴게요. 그동안 게임 하셔도 됩니다.\n"
            f"({K_WRITE} 를 다시 누르면 남은 시간이 나옵니다)")


def running(elapsed, sec, what="판매글 만드는 중입니다"):
    """만드는 도중에 단축키를 눌렀을 때 팝업 글."""
    left = sec - elapsed
    word = f"약 {duration(-(-left // 10) * 10)} 남았습니다" if left >= 15 else "거의 다 됐습니다"
    return (f"{what}\n▶ 만드는 중 · {word}\n   시작한 지 {duration(elapsed)} · 다 되면 다시 띄워서 알려 드릴게요\n"
            "(만드는 동안에는 판매 목록에 담거나 뺄 수 없습니다)")


def data_age_min():
    """거래 자료(history.json)가 만들어진 지 몇 분 됐나 (없으면 아주 큰 값)."""
    f = apppaths.DATA / "history.json"
    if not f.exists():
        return 1e9
    age = (time.time() - f.stat().st_mtime) / 60
    return age if age >= 0 else 1e9  # 시계가 되감겼으면(파일 시각이 미래) 낡은 것으로 본다 — 갱신이 멈추지 않게


def busy():
    """지금 거래 자료를 받거나 계산하는 중인가."""
    return _refreshing.locked()


def backlog():
    """오래 꺼져 있어 아직 못 받은 구간 (표식 묶음). 없으면 빈 묶음."""
    try:
        import collect
        return collect.backlog()
    except Exception:
        return ()


def stop():
    """돌고 있는 거래 받기·계산을 멈춘다. 수집은 어디서 끊겨도 다음에 그 자리부터 이어 받고,
    거래 자료 파일은 다 쓴 뒤에 바꿔 끼우므로 반쯤 쓰인 파일이 남지 않는다."""
    _stop.set()
    p = _proc
    if p is not None and p.poll() is None:
        try:
            p.terminate()
        except OSError:
            pass


def old_format():
    """거래 자료(history.json)가 다른 버전의 형식으로 쓰여 있나 (형식을 바꾼 새 버전으로 덮어 설치한 직후).
    그대로 두면 다음 시세 받기(최대 30분, 자동 받기를 끄면 계속)까지 팝업이 '거래 자료 없음'이다 (2차 적대 리뷰 I9)."""
    import history as H
    got = apppaths.json_format(apppaths.DATA / "history.json")
    return got is not None and got != H.FORMAT


RECALC_HOURS = 3  # 새 거래가 없어도 이만큼 지나면 다시 계산한다 ('최근 14일' 같은 기간은 시간이 가면 저절로 바뀐다)


def nothing_new(out):
    """수집 출력의 마지막 '완료: 신규 N, 갱신 M' 이 둘 다 0 인가."""
    m = re.search(r"완료: 신규 (\d+), 갱신 (\d+)", out or "")
    return bool(m) and m.group(1) == "0" and m.group(2) == "0"


def recent_enough():
    """거래 자료가 이 버전 형식이고, 계산한 지 RECALC_HOURS 안인가 (그러면 새 거래가 없을 때 다시 계산하지 않아도 된다)."""
    f = apppaths.DATA / "history.json"
    if old_format() or not f.exists():
        return False
    try:
        with open(f, encoding="utf-8") as fh:
            m = re.search(r'"generated"\s*:\s*"([\d-]+ [\d:]+)"', fh.read(300))
        made = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M"))
    except (OSError, ValueError, AttributeError):
        return False
    return 0 <= time.time() - made < RECALC_HOURS * 3600


def refresh(progress, quick=False, local=False):
    """카큐 최신 거래 받기 + 거래 자료 다시 만들기. 실패해도 쌓인 데이터로 글은 쓴다 → (성공 여부, 안내).
    quick: 판매글을 만들며 받을 때 — 사용자가 기다리고 있으니 짧게 받는다 (밀린 구간은 자동 갱신이 이어 받는다).
    local: 받지 않고 이미 받아 둔 거래로 거래 자료만 다시 계산한다 (자료 형식이 바뀐 새 버전의 첫 실행)."""
    global _proc
    if not _refreshing.acquire(blocking=False):
        return False, "지금 시세를 받는 중이라 가지고 있는 데이터로 작성"
    _stop.clear()
    try:
        env = dict(os.environ, PYTHONUTF8="1")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        steps = [["history"]] if local else QUICK_REFRESH if quick else REFRESH
        for i, step in enumerate(steps, 1):
            if _stop.is_set():
                break
            progress(f"({i}/{len(steps)}) {step[0]}")
            # 우선순위를 낮춰 돌린다: 게임 중에 계산이 돌아도 게임이 먼저다
            _proc = subprocess.Popen(apppaths.tool_cmd(*step), cwd=apppaths.HOME, env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                     errors="replace", creationflags=flags)
            limit = (QUICK_TIMEOUT if quick else STEP_TIMEOUT).get(step[0], 900)
            try:
                out, err = _proc.communicate(timeout=limit)
            except subprocess.TimeoutExpired:
                _proc.kill()
                _proc.communicate()
                apppaths.log(f"{step[0]} 시간 초과({limit}초) → 멈춤")
                return False, f"{STEP_WORD.get(step[0], step[0])} 시간 초과 → 이미 쌓인 데이터로 작성"
            if _stop.is_set():
                break
            if _proc.returncode != 0:
                apppaths.log(f"{step[0]} 실패(종료코드 {_proc.returncode}): {(err or '').strip()[-400:]}")
                return False, f"{fail_reason(step[0], err)} → 이미 쌓인 데이터로 작성"
            if step[0] == "collect" and nothing_new(out) and recent_enough():
                # 새로 받은 글도 바뀐 글도 없다 → 다시 계산해도 같은 결과다. 계산(수십 초)을 건너뛰고 '방금 확인함'만 남긴다 (1차 S8)
                try:
                    os.utime(apppaths.DATA / "history.json", None)
                    apppaths.log("새로 받은 거래가 없어 거래 자료 계산을 건너뜀")
                    break
                except OSError:  # 시각을 못 바꾸면 그냥 계산한다 (안 그러면 1분마다 다시 받는다)
                    pass
        if _stop.is_set():
            return False, "시세 받기를 멈춤 → 이미 쌓인 데이터로 작성"
        return True, "받아 둔 거래로 거래 자료를 다시 계산" if local else "카오스큐브 최신 거래까지 반영"
    finally:
        _proc = None
        _refreshing.release()


def desktop():
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return Path.home() / "Desktop"


def opt_text(it):
    return f" ({' / '.join(it['opts'])})" if it.get("opts") else ""


def compose(items):
    """판매 항목들 → (제목, 본문, 줄 묶음). 같은 이름·옵션은 한 줄로 묶어 'x2'. 가격 칸은 비워 둔다."""
    merged = []
    for it in items:
        key = (it["title"], tuple(it.get("opts") or ()))
        for m in merged:
            if m["key"] == key:
                m["n"] += 1
                break
        else:
            merged.append({"key": key, "it": it, "n": 1})
    names_ = list(dict.fromkeys(m["it"].get("short") or m["it"]["title"] for m in merged))
    more = len(names_) - min(len(names_), 5)
    title = f"[개별] {' '.join(names_[:5])}" + (f" 외 {more}종" if more > 0 else "") + " 팝니다"
    # 본문은 '무엇 → 얼마' 줄만 (2026-12-16 사용자 결정: '쪽지 주시면…'·'여러 개 사시면 깎아드려요' 같은 말은 빼기
    # — 디아에서 여러 개를 한꺼번에 사는 경우는 드물고, 사용자 대신 약속하는 말이 된다)
    body = []
    for m in merged:
        it = m["it"]
        cnt = f" x{m['n']} (개당)" if m["n"] > 1 else ""
        body.append(f"· {it['title']}{opt_text(it)}{cnt} → ____cp")
    return title, "\n".join(body), merged


def reference(merged, hist):
    """파일 맨 아래 참고 칸: 아이템마다 분류와 최근 낙찰 몇 건을 그대로."""
    out = ["", "", "──── 참고 (글에 넣지 마세요): 최근 낙찰 내역 ────",
           "가격 칸(____)은 직접 채워 주세요. 프로그램은 값을 정하지 않습니다 (시즌 초반과 중후반 시세 차이가 커서)."]
    for m in merged:
        it = m["it"]
        out.append(f"- {it['title']}{opt_text(it)}: {CAT_WORDS.get(it.get('cat'), '판단 보류')}")
        rows = it.get("rows") or []
        for r in rows:
            when = f"{r[0][5:7]}/{r[0][8:10]} {r[0][11:16]}"
            each = f"개당 {money(r[1])} CP ({r[3]}개 묶음)" if len(r) > 3 and r[3] > 1 else f"{money(r[1])} CP"
            out.append(f"    {when} · {each} · {r[2][:40]}")
        if not rows:
            out.append("    최근 30일 낙찰 기록 없음")
        for r in it.get("old") or []:  # 드물게 나오는 것: 30일 넘은 비싼 낙찰도 값의 근거로
            each = f"개당 {money(r[1])} CP ({r[3]}개 묶음)" if len(r) > 3 and r[3] > 1 else f"{money(r[1])} CP"
            out.append(f"    예전 {r[0][:10]} · {each} · {r[2][:40]}")
    to = str((hist or {}).get("data_to") or "")
    stamp = f"{to[5:7]}/{to[8:10]} {to[11:16]}" if len(to) >= 16 else "?"
    out.append(f"(카오스큐브 래더 소프트코어 경매 낙찰 · {stamp}까지 받은 자료)")
    return out


EMPTY = ("판매글을 만들 수 없습니다\n▶ 판매 목록이 비어 있습니다\n"
         f"   팔 아이템에 마우스를 올리고 {K_ADD} 로 먼저 담아 주세요\n ")


def write(matcher, progress=lambda m: None, lock=None):
    """바탕화면에 판매글 txt. → (잘 됐나, 팝업 글).
    거래 자료가 새것이면(FRESH_MIN 분 안) 받아 둔 것으로 바로 쓰고, 낡았을 때만 카큐에서 먼저 받는다.
    lock: 판독기(matcher)를 시세 확인 팝업과 같이 쓰므로 다시 읽는 동안 잡는다."""
    began = time.time()
    items = load()
    if not items:
        return False, EMPTY
    age = data_age_min()
    fetched = age >= FRESH_MIN
    if fetched:
        ok, note = refresh(progress, quick=True)
    else:
        ok, note = True, ("방금" if age < 1 else f"{int(age)}분 전에") + " 받은 시세로 작성"
    progress("판매글 작성")
    fresh = []
    for it in items:
        s = it["scan"]
        try:
            with (lock or contextlib.nullcontext()):
                matcher.reload()
                # 담을 때와 같은 거래 자료면 결과도 같다: 다시 읽지 않는다 (아이템 하나를 다시 읽는 데 0.3초쯤 든다)
                same = bool(it.get("table")) and it["table"] == list(matcher.mtime)
                new = it
                if not same:
                    matcher.describe(s["texts"], [tuple(c) if c else None for c in s["colors"]], s["extra"], s["alts"])
                    new = item_from(matcher.last, s) or it
        except Exception:  # 다시 읽다 실패하면 담을 때 것 그대로
            new = it
        fresh.append({**it, **{k: new.get(k) for k in FIELDS}})
    title, body, merged = compose(fresh)
    stamp = time.strftime("%Y%m%d-%H%M%S")  # 초까지: 1분 안에 두 번 만들어도 앞의 글을 덮어쓰지 않는다
    # 판매글 파일에는 붙여 넣을 [제목]·[본문]만, 최근 낙찰 내역(참고)은 옆 파일로 (참고까지 같이 붙여 넣는 일이 없게 — T21)
    text = "[제목]\n" + title + "\n\n[본문]\n" + body + "\n"
    detail = reference(merged, getattr(matcher, "hist", None))
    ref = "\n".join(detail[2:] + [f"({note})"]) + "\n"  # 앞의 빈 줄 두 개는 한 파일에 이어 쓰던 때의 띄움
    path = desktop() / f"판매글_{stamp}.txt"
    where = "바탕화면"
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as ex:  # 바탕화면 쓰기가 막힌 PC(제어된 폴더 액세스·OneDrive 등) → 프로그램 자료 폴더에
        apppaths.log(f"바탕화면에 판매글을 쓰지 못해 자료 폴더에 씀: {ex!r}")
        path = apppaths.DATA / "판매글" / f"판매글_{stamp}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        where = str(path.parent)
    try:
        path.with_name(f"판매글_{stamp}_참고.txt").write_text(ref, encoding="utf-8")
    except OSError as ex:  # 참고는 없어도 판매글은 쓸 수 있다
        apppaths.log(f"참고 파일을 쓰지 못함: {ex!r}")
    HISTORY.mkdir(parents=True, exist_ok=True)
    (HISTORY / f"{stamp}.json").write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")
    # 이번 글에 들어간 것만 목록에서 뺀다: 만드는 동안 새로 담은 것까지 지우지 않게 (2차 리뷰 실행 #9)
    used = {(it.get("added"), it.get("title")) for it in items}
    rest = [x for x in load() if (x.get("added"), x.get("title")) not in used]
    save(rest)
    took = time.time() - began
    if fetched and ok:  # 다음 번 예상 시간: 자료를 받고 쓴 경우만 기억한다
        TIMING.write_text(json.dumps({"sec": round(took)}), encoding="utf-8")
    how = f"{duration(took)} 걸림" if took >= 1 else "바로 만들었습니다"
    left = f"만드는 동안 담은 {len(rest)}개는 판매 목록에 남김" if rest else "판매 목록은 비웠습니다"
    return ok, (f"판매글이 완성됐습니다 ({len(items)}개)\n▶ {where} {path.name}\n"
                f"   {sum(m['n'] for m in merged)}개 · 가격 칸(____)은 직접 채워 주세요 · {how}\n"
                f"{note} · {left} (아이콘 메뉴의 '기록 폴더 열기' 안 data/sell_history 에 남겨 둠)\n"
                f"(최근 낙찰 내역은 옆의 '{path.stem}_참고.txt' 에 따로 있습니다. 판매글 파일은 통째로 붙여 넣어도 됩니다)")
