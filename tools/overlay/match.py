"""툴팁에서 읽은 글(OCR, 오타 있음) → 어떤 아이템인지 찾아 팝업에 보여 줄 글을 만든다.

보여 주는 것 (2026-12-09 사용자 결정: 대표 가격 하나를 정하지 않는다)
1. 4가지 분류: 싸고 잘 팔림 / 싸고 잘 안 팔림 / 비싸고 잘 팔림 / 비싸고 잘 안 팔림 (+ 거래 기록 없음)
   (글은 올라오는데 거의 안 팔리면 '잘 안 팔림'. '판단 보류'는 홈 수를 못 읽었거나 자료를 모으지 않는 종류일 때만)
2. 유니크·세트·룬워드: 툴팁의 옵션 줄을 게임 원본 범위표와 대조한 결과 (변동옵이 범위의 어디쯤인지)
3. 실제 낙찰 내역: 날짜 · 낙찰가 · 글 제목 그대로 (내 옵션과 비슷한 거래를 먼저)

자료: data/history.json (tools/history.py), data/item-stats.json (tools/dev/make_stats.py). 컴퓨터 안의 파일만 본다.
틀린 값을 확신 있게 보여 주는 것이 '못 읽었습니다'보다 훨씬 나쁘다 → 이름·옵션이 서로 안 맞으면 판정하지 않는다.
"""
import datetime
import difflib
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apppaths  # noqa: E402
import history as H  # noqa: E402
import magic_rare as MR  # noqa: E402
import prices as P  # noqa: E402
import rolls as R  # noqa: E402

HISTORY = P.DATA / "history.json"
FORMAT = H.FORMAT  # 이 버전이 읽는 거래 자료 형식 (같은 버전의 history.py 가 쓰는 번호)
NOT_HANGUL = re.compile(r"[^가-힣]")
RUNE_NUM = re.compile(r"[^가-힣\d]{0,3}(\d{1,2})\s*[\])〕}]\s*[가-힣]")  # (25) 굴 · [25] 굴 — 개인 모드의 룬 번호
# 흰템 이름 앞의 품질 낱말 (게임 원본 표기). 베이스 이름을 찾을 때는 뗀다
QUALITY_WORDS = re.compile(r"고급|질 ?낮은|파손된|손상된|조잡한")
# 툴팁의 필요 능력치·내구도 줄 (띄어쓰기 없앤 글. '필요 함 55'·'필힘:55'·'필요 빈집: 13' 처럼도 읽힌다)
REQ_STR = re.compile(r"필요?\W*[힘함]\W*(\d{2,3})(?!\d)")
REQ_DEX = re.compile(r"필요?\W*[민빈][첩합집칩]\W*(\d{2,3})(?!\d)")
DUR_LINE = re.compile(r"내구도\W*(\d{1,3})\W*/\W*(\d{1,3})(?!\d)")
BASE_ROWS = 6      # 베이스 이름은 이름 줄과 그 아래 이 줄 수 안에서만 찾는다 (모드 메모 줄 포함, 저장 캡처 최대 5)
SHOW_ROWS = 8      # 팝업에 보여 줄 낙찰 내역 줄 수
SIMILAR = 0.2      # 변동옵 차이가 범위 폭의 이만큼 안이면 '비슷한 옵션'
STALE_H, OLD_H = 3, 24  # 자료가 이 시간보다 오래되면 경고 / 분류를 '오래된 자료'로 표시
CLASS_VARIANT = ["아마", "소서", "네크", "팔라", "바바", "드루", "어쌔", "악술"]  # 직업 순서 = 게임 원본 charstats
NO_NAME = "아이템 이름을 읽지 못했습니다. 마우스를 살짝 옮겨 다시 눌러 보세요."
REF_MARK = "──── 참고 ────"  # 팝업(app.Popup)이 이 줄 아래를 '자세히'로 접는다. 지금은 쓰지 않는다 (내역을 바로 보여 준다)

# 베이스 종류(사전의 labelKo) → 매직·레어 거래 분류
BUCKET_OF_LABEL = {"주얼": "주얼", "작은 부적": "스몰참", "거대 부적": "스킬참", "목걸이": "목걸이", "반지": "반지",
                   "써클릿": "써클릿", "글러브": "장갑", "부츠": "부츠"}
BUCKET_WORD = {"주얼": "주얼", "스몰참": "작은부적", "스킬참": "스킬참", "목걸이": "목걸이", "반지": "반지",
               "써클릿": "써클릿", "장갑": "장갑", "부츠": "부츠"}
# 게임 툴팁의 스킬 계열 문구(띄어쓰기 없앤 것) → magic_rare.TABS 에 있는 은어
TAB_KO = {"투창과창기술": "자벨", "지속효과와마법기술": "지속", "활과쇠뇌기술": "활", "방어오라": "방오",
          "공격오라": "공오", "전투기술": "전투", "독과뼈기술": "독뼈", "저주": "저주", "함성": "함성",
          "숙련": "숙련", "냉기기술": "냉기", "번개기술": "번개", "화염기술": "화염", "소환기술": "소환",
          "변신기술": "변신", "원소기술": "엘리", "덫": "덫", "그림자단련": "그림자", "무술": "무술",
          "악마기술": "악마", "기괴기술": "기괴", "혼돈기술": "혼돈"}
CLASS_KO = {"아마존": "아마", "성기사": "팔라", "강령술사": "네크", "원소술사": "소서", "야만용사": "바바",
            "드루이드": "드루", "암살자": "어쌔", "악마술사": "악술"}
TAB_RE = "|".join(sorted(TAB_KO, key=len, reverse=True))
CLASS_RE = "|".join(CLASS_KO)
NUM = r"\D{0,2}(\d+)"
AFFIXES = [  # (옵션 줄 정규식, 거래 글 은어) — 줄은 띄어쓰기를 없앤 상태
    (rf"^모든저항{NUM}", "{}올레"),
    (rf"^시전속도{NUM}", "{}패캐"),
    (rf"^생명력{NUM}\D{{0,2}}$", "{}피"),
    (r"^적중당생명력", "라흡"),
    (r"^적중당마나", "마흡"),
    (rf"^달리기/?걷기속도{NUM}", "{}달려"),
    (rf"^번개저항{NUM}", "{}라레"),
    (rf"^화염저항{NUM}", "{}파레"),
    (rf"^냉기저항{NUM}", "{}콜레"),
    (rf"^독저항{NUM}", "{}포레"),
    (r"^마법아이템발견확률(\d+)", "{}매찬"),
    (rf"^공격속도{NUM}", "{}공속"),
    (rf"^최대피해{NUM}", "{}맥뎀"),  # 작은 부적은 '맥' (affix_word 에서 바꾼다 — magic_rare 의 스몰참 낱말과 맞춤)
    (rf"^명중률{NUM}", "{}어레"),
    (rf"^피해{NUM}%?증가", "{}증뎀"),
    (r"^홈있음\D{0,2}(\d)", "{}솟"),
]

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
_jamo_cache = {}


def jamo(s):
    """한글을 자모로 푼다 (롱 → ㄹㅗㅇ)."""
    if s not in _jamo_cache:
        out = []
        for ch in s:
            c = ord(ch) - 0xAC00
            if 0 <= c < 11172:
                out += [CHO[c // 588], JUNG[c % 588 // 28], JONG[c % 28]]
            else:
                out.append(ch)
        _jamo_cache[s] = "".join(out).replace(" ", "")
    return _jamo_cache[s]


def sim(a, b):
    """글자 단위와 자모 단위 유사도의 평균.
    OCR은 글자를 통째로 틀리기보다 획 일부를 틀린다(롱→류, 뼈→버). 글자 단위만 보면
    '류소드'가 롱소드·숏소드와 똑같이 닮았지만, 자모로 보면 롱소드가 더 가깝다."""
    if a == b:
        return 1.0
    return (difflib.SequenceMatcher(None, a, b).ratio()
            + difflib.SequenceMatcher(None, jamo(a), jamo(b)).ratio()) / 2


def money(v):
    if round(v / 1000, 1) >= 10:  # 9,950~9,999 가 '10천'으로 보이지 않게 반올림한 값으로 단위를 고른다
        return f"{v / 10000:.1f}".rstrip("0").rstrip(".") + "만"
    if v >= 1000:
        return f"{v / 1000:.1f}".rstrip("0").rstrip(".") + "천"
    return str(int(v))


def when(s):
    """'2026-12-08T21:55' → '12/08 21:55'."""
    return f"{s[5:7]}/{s[8:10]} {s[11:16]}"


def fix_digits(s):
    """숫자 옆의 I l | → 1, O o Ø → 0 (게임 폰트 오인식)."""
    s = re.sub(r"(?<=[\d+])[Il|]|[Il|](?=\d)", "1", s)
    return re.sub(r"(?<=[\d+])[OoØ]|[OoØ](?=\d)", "0", s)


def quality_of(color):
    """이름 줄 글자색 → 품질. 밝기(모니터·감마·HDR·투명도)가 달라도 같게 나오도록 고정 RGB 값이 아니라
    색끼리의 비율로 가른다 (1차 리뷰 F8 — 저장 캡처 색을 ±7~12% 밝기로 흔들어도 같은 품질: t_colors.py)."""
    if not color:
        return None
    r, g, b = (float(v) for v in color)
    top = max(r, g, b)
    if top < 60:  # 너무 어둡다 (글자가 아니다)
        return None
    if g > 120 and g > 1.5 * max(r, b):
        return "set"
    if b > 140 and b > 1.35 * max(r, g):
        return "magic"
    if top - min(r, g, b) < max(20.0, 0.12 * top):
        return "white"  # 흰색(일반) · 회색(무형·홈 있음)
    if r > 140 and r >= g >= b:
        gr, br = g / r, b / r
        if gr >= 0.96 and br <= 0.65:
            return "rare"     # 노랑 (255, 255, 100)
        if br < 0.25 and 0.55 < gr < 0.88:
            return "craft"    # 주황 (255, 168, 0)
    if r > g > b and r - b > 0.18 * r:
        return "unique"       # 금색 (199, 179, 119)
    return None


def game_name(raw):
    """모드 원본 이름 문자열 → 화면에 보이는 순수 이름 (여러 줄이면 맨 아래 줄 = 화면 맨 위)."""
    lines = [l for l in P.clean_text(raw).split("\n") if re.search("[가-힣]", l)]
    if not lines:
        return None
    m = re.search(r"[가-힣][가-힣 ]*", lines[-1])
    return m.group(0).strip() if m else None


def josa_ro(word):
    """'로/으로': 받침이 없거나 ㄹ 받침이면 '로', 그 밖의 받침이면 '으로' ('꿈'으로, '샤코'로, '굴'로)."""
    c = word.rstrip()[-1:] or "가"
    if not "가" <= c <= "힣":
        return "로"
    jong = (ord(c) - 0xAC00) % 28
    return "로" if jong in (0, 8) else "으로"


def age_hours(data_to):
    """가장 최근 낙찰 시각(카큐 시간대 포함 문자열)이 몇 시간 전인지. 모르면 None."""
    try:
        t = datetime.datetime.fromisoformat(str(data_to))
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=9)))
        return (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


class Matcher:
    def __init__(self):
        self.catalog, _ = P.build_catalog()
        labels = {it["en"]: it.get("labelKo") for it in P.load_json(P.DICT / "dict-fast-item-list.json")["rval"]["data"]}
        # 게임 화면에 보이는 이름: 게임 원본 이름 + 개인 모드가 바꿔 놓은 이름. 게임·모드 폴더는 읽지 않는다
        strings = {(e["f"], e["k"]): [e["ko"]] + e.get("alt", [])
                   for e in P.load_json(P.DICT / "game-names.json")["names"]}
        # 이름 색인: (한글만 남긴 이름, 영문명). 게임 표기와 사이트 표기를 둘 다 넣는다.
        self.names, self.bases = [], []
        self.short_bases, self.short_runewords = {}, {}  # 이름이 한 글자인 것(빌·창·캡 / 꿈·부·용·돌·뼈·비)은 따로 다룬다
        for en, it in self.catalog.items():
            if it["kind"] == "other":
                continue
            forms = {it["ko"]}
            if it["string"]:
                forms |= {g for g in map(game_name, strings.get(tuple(it["string"]), [])) if g}
            for f in forms:
                key = NOT_HANGUL.sub("", f)
                if len(key) >= 2:
                    (self.bases if it["kind"] == "base" else self.names).append((key, en))
                elif key and it["kind"] == "base":
                    self.short_bases[key] = en
                elif key and it["kind"] == "runeword":
                    self.short_runewords[key] = en
            it["label"] = labels.get(en)
        # 거래 사전(fast-item-list)에 없는 베이스도 이름은 알아봐야 한다 (악마술사 고서류 등)
        for b in P.load_json(P.DICT / "dict-base-items.json")["rval"]:
            en, ko = b["baseItemName"]["en"], b["baseItemName"]["ko"]
            if en and ko and en not in self.catalog:
                self.catalog[en] = {"en": en, "ko": ko, "kind": "base", "string": None,
                                    "label": b["labelName"]["ko"]}
                self.bases.append((NOT_HANGUL.sub("", ko), en))
        # 카큐 사전에 든 테스트용 항목(test·testitem = '테스트')은 아이템이 아니다. 잡글자가 여기에 붙었다.
        self.bases = [(k, en) for k, en in self.bases if not en.lower().startswith("test")]
        self.bases.sort(key=lambda x: -len(x[0]))
        # 룬 번호 → (영문명, 룬 이름들에서 '룬'을 뗀 것). 개인 모드는 룬 이름 앞에 번호를 붙여 둔다: (25) 굴 룬
        self.runes = {}
        for en, it in self.catalog.items():
            st = it.get("string")
            if st and st[0] == "item-runes.json" and re.fullmatch(r"r\d\d", st[1]):
                forms = {it["ko"]} | {g for g in map(game_name, strings.get(tuple(st), [])) if g}
                self.runes[int(st[1][1:])] = (en, {re.sub("룬$", "", NOT_HANGUL.sub("", f)) for f in forms})
        self.rune_ens = {en for en, _ in self.runes.values()}
        # 미확인 유니크·세트: 이름 줄에 베이스 이름만 보인다 → (종류, 베이스 한글 이름) → 그 베이스로 나오는 아이템들
        ko_en = {(it["kind"], it["ko"]): en for en, it in self.catalog.items() if it["kind"] in ("unique", "set")}
        self.by_base = {}
        for ko, ds in R.stats().items():
            for d in ds:
                en = ko_en.get((d["kind"], ko))
                if en and d.get("base_ko"):
                    lst = self.by_base.setdefault((d["kind"], d["base_ko"]), [])
                    if en not in lst:
                        lst.append(en)
        self.rune_conflict = None
        # 룬 글자 줄('랄티르탈솔') → 룬워드: 이름을 못 읽어도 룬 조합으로 알아보고, 이름과 엇갈리면 판정하지 않는다
        self.rune_short = {}
        for n, (_, forms) in self.runes.items():
            for f in forms:
                if f:
                    self.rune_short[f] = n
        self.by_runes = {}
        ko_rw = {it["ko"]: en for en, it in self.catalog.items() if it["kind"] == "runeword"}
        for ko, ds in R.stats().items():
            for d in ds:
                if d["kind"] == "runeword" and ko in ko_rw:
                    seq = tuple(int(r[1:]) for r in d.get("runes", []) if re.fullmatch(r"r\d\d", r))
                    if seq:
                        self.by_runes[seq] = ko_rw[ko]
        grade = {"NORMAL": "1", "EXCEPTIONAL": "2", "ELITE": "3"}
        self.tier = {b["baseItemName"]["en"]: grade.get(b.get("itemGradeType"))
                     for b in P.load_json(P.DICT / "dict-base-items.json")["rval"]}
        self.mtime = None
        self.last = None
        self.reload()

    def reload(self):
        m = (HISTORY.stat().st_mtime if HISTORY.exists() else 0,)
        if m != self.mtime:
            empty = {"items": {}, "magic": {}, "data_to": None, "judge_days": 14}
            try:
                self.hist = json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else empty
            except (OSError, ValueError) as ex:  # 깨진 파일: 누를 때마다 오류 대신 '거래 자료 없음'으로 (다음 갱신이 새로 쓴다)
                apppaths.log(f"거래 자료(history.json)를 읽지 못함: {type(ex).__name__}: {ex}")
                self.hist = empty
            if self.hist.get("format", 1) != FORMAT:  # 다른 버전이 쓴 형식(낮은 버전으로 덮어 설치 등) → 잘못 읽지 않고 다음 갱신을 기다린다
                apppaths.log(f"거래 자료 형식 {self.hist.get('format', 1)} ≠ 이 버전 {FORMAT} → 다음 시세 받기까지 쓰지 않음")
                self.hist = empty
            self.mtime = m

    # ---------- 찾기 ----------
    def find_named(self, rows, loose=False, exact=False):
        """유니크·세트·룬·룬워드·잡템 이름. (점수, 영문명) 또는 None.
        loose: 이름 줄 색이 유니크·세트라 확실할 때. 3글자 이름 한 글자 오타(뼈살점→버살점)도 받는다."""
        best = None
        runner = {}  # 영문명 → 가장 높은 점수 (1·2등 점수 차를 본다)
        floor = 0.6 if loose else 0.7
        keys = []
        for text in dict.fromkeys(rows):
            keys.append(NOT_HANGUL.sub("", text))
            # 개인 모드가 세트·유니크 이름 뒤에 '[헬름] 101~154 힘20 마피감10' 같은 메모를 붙여 둔다 → 앞부분만
            keys.append(NOT_HANGUL.sub("", re.split(r"[\[\]】(\d~]", text.lstrip("【 "))[0]))
        for key in dict.fromkeys(keys):
            if len(key) < 2:
                continue
            for name, en in self.names:
                if loose and name != key and self.catalog[en]["kind"] not in ("unique", "set"):
                    continue
                if name == key:
                    s = 1.0
                elif en in self.rune_ens:
                    # 룬 이름은 자모 하나 차이가 많다(말·팔·탈·랄, 솔·돌) — 흐리게 읽힌 것으로 룬을 정하지 않는다.
                    # 단, '룬'만 빠지고 이름은 글자 그대로 읽힌 것('아이드')은 그 룬이다
                    if re.sub("[룬문]$", "", key) != name[:-1] or len(key) < 2:
                        continue
                    s = 0.95
                else:
                    sm = difflib.SequenceMatcher(None, name, key)
                    if sm.real_quick_ratio() < floor - 0.15 or sm.quick_ratio() < floor - 0.15:
                        continue
                    s = sim(name, key)
                if s > runner.get(en, 0):
                    runner[en] = s
                if best is None or s > best[0] or (s == best[0] and len(name) > len(best[2])):
                    best = (s, en, name)
        need = 0.8 if best and len(best[2]) >= 4 else 0.88
        if loose:
            need = 0.66
        if exact:
            need = 1.0
        if best and best[0] >= need:
            second = max((s for e, s in runner.items() if e != best[1]
                          and self.catalog[e]["ko"] != self.catalog[best[1]]["ko"]), default=0)
            if best[0] < 1.0 and self.catalog[best[1]]["kind"] == "misc" and best[0] - second < 0.05:
                # 흐리게 읽은 잡템 이름이 두 이름에 거의 똑같이 닮았다 (상급 루비 / 최상급 루비) → 정하지 않는다.
                # 유니크·세트·룬워드는 옵션 대조로 가른다(show_named 의 rivals) — 1차 F-17
                return None
            return best[0], best[1]
        if loose:  # 색은 유니크인데 이름이 안 맞으면 일반 기준으로 한 번 더
            return self.find_named(rows)
        return None

    def find_rune(self, cands, joined):
        """룬이면 영문명, 아니면 None.
        게임 글꼴의 '굴 룬'은 '굴' 한 글자로만 읽혀서 이름 비교(두 글자 이상)에 걸리지 않는다.
        그래서 세 가지 단서 — 이름 앞 번호 (25), 이름, 조합식 줄 (x2+루비=벡스 → 벡스 바로 아래 룬) —
        중 둘 이상이 같은 룬을 가리키면 그 룬으로 본다. 둘 이상의 룬으로 갈리면 판정하지 않는다."""
        self.rune_conflict = None
        if "삽입" not in joined:  # 홈이 있는 아이템에 삽입 가능
            return None
        short = {name: n for n, (_, names) in self.runes.items() for name in names}
        num, name, nxt = [], [], []
        for j, text in cands:
            if j > 3:
                continue
            text = text.strip()
            flat = text.replace(" ", "")
            if re.match(r"\W*[xX×][23]", flat):  # 조합식 줄: 맨 끝 이름이 한 등급 위 룬
                tail = NOT_HANGUL.sub("", flat)
                hit = max((k for k in short if tail.endswith(k)), key=len, default=None)
                if hit and short[hit] > 1:
                    nxt.append(short[hit] - 1)
                continue
            m = RUNE_NUM.match(text)
            if m and int(m.group(1)) in self.runes:
                num.append(int(m.group(1)))
            key = re.sub("[룬문]$", "", NOT_HANGUL.sub("", text))
            if key in short:
                name.append(short[key])
        votes = {}
        for sig in (num, name, nxt):
            if sig:
                n = max(set(sig), key=sig.count)
                votes[n] = votes.get(n, 0) + 1
        top = sorted(votes.items(), key=lambda kv: -kv[1])
        if top and top[0][1] >= 2 and not (len(top) > 1 and top[1][1] == top[0][1]):
            return self.runes[top[0][0]][0]
        # 모드 없는 게임: 번호도 조합식 줄도 없고 이름('굴 룬')뿐이다. 삽입 가능 아이템의 이름 줄을 여러 번 읽은 것 중
        # 둘 이상이 같은 룬 이름이고 다른 룬 이름으로 읽힌 적이 없으면 그 룬이다. (보석·주얼 이름은 룬 이름과 겹치지 않는다)
        if name and not num and not nxt and len(set(name)) == 1 and len(name) >= 2:
            return self.runes[name[0]][0]
        # 이름 줄을 여러 번 읽은 것이 서로 다른 룬을 가리킨다(말/팔, 이름표 '이스트' + '굴') → 어느 쪽으로도 정하지 않는다
        if len(set(name)) > 1:
            self.rune_conflict = sorted({self.catalog[self.runes[n][0]]["ko"] for n in set(name)})
        return None

    def rune_letters(self, cands, below):
        """룬워드 툴팁의 룬 글자 줄('랄티르탈솔')을 룬 번호 목록으로. 없으면 None.
        below: 베이스 이름 줄 번호 (룬 글자 줄은 그 바로 아래 한두 줄에 있다)."""
        for j, text in cands:
            if below is not None and not below < j <= below + 2:
                continue
            key = NOT_HANGUL.sub("", text)
            if len(key) < 3:
                continue
            seq = self._segment(key)
            if seq and len(seq) >= 2:
                return seq
        return None

    def _rune_like(self, text):
        """룬 글자 줄 같은가: 그대로, 또는 한 글자를 빼거나 바꾸면 룬 이름 둘 이상으로 남김없이 나뉜다
        ('탈주을오르트앰' = 탈·주울·오르트·앰 의 '울'을 '을'로 읽음)."""
        key = NOT_HANGUL.sub("", text)
        if len(key) < 3 or len(key) > 16:
            return False
        chars = sorted(set("".join(self.rune_short)))
        tries = [key] + [key[:k] + key[k + 1:] for k in range(len(key))]
        tries += [key[:k] + c + key[k + 1:] for k in range(len(key)) for c in chars if c != key[k]]
        return any(len(self._segment(t) or []) >= 2 for t in tries if len(t) >= 2)

    def _segment(self, s):
        """'랄티르탈솔' → [8, 3, 7, 12] (룬 이름으로 남김없이 나뉠 때만)."""
        best = {0: []}
        for i in range(len(s)):
            if i not in best:
                continue
            for name, n in self.rune_short.items():
                if s.startswith(name, i) and i + len(name) not in best:
                    best[i + len(name)] = best[i] + [n]
        return best.get(len(s))

    def find_short_runeword(self, cands, joined, base_row):
        """이름이 한 글자인 룬워드(꿈·부·용·돌·뼈·비)이면 영문명, 아니면 None. 이름 비교는 두 글자부터라 따로 본다.
        한 글자는 잡글자로도 쉽게 나오므로 조건을 좁힌다: 삽입 가능 아이템(룬·보석)이 아니고, 베이스 이름 줄보다 위에 있는
        맨 위 세 줄 가운데 한 줄을 여러 번 읽은 것 중 둘 이상이 정확히 그 한 글자여야 한다."""
        if "삽입" in joined or not self.short_runewords:
            return None
        hits = {}
        for j, text in cands:
            if j > 2 or j >= base_row:
                continue
            key = NOT_HANGUL.sub("", re.split(r"[\[\]】(\d~]", text.lstrip("【 "))[0])
            if key in self.short_runewords:
                hits[(j, key)] = hits.get((j, key), 0) + 1
        best = max(hits, key=hits.get, default=None)
        return self.short_runewords[best[1]] if best and hits[best] >= 2 else None

    def find_base(self, cands, plain=()):
        """cands: [(줄 번호, 글)] — 한 줄에 여러 판독 후보가 있을 수 있다.
        → (영문명, 줄 번호) 또는 None.
        한국어 매직 이름은 '욕심의 반지'처럼 베이스가 맨 끝에 온다. 그래서 끝이 일치하면 높은 점수,
        중간에만 들어있으면(크리스탈소듸 속 '크리스') 낮은 점수를 줘서 짧은 이름에 잘못 붙지 않게 한다."""
        best = None  # (점수, 이름 길이, 영문명, 줄 번호)
        self.base_cands = {}  # 영문명 → (점수, 줄 번호): 0.6 이상으로 닮은 베이스들 (숫자로 다시 고를 때 쓴다)
        cands = list(dict.fromkeys(cands))
        # 개인 모드가 베이스 이름 뒤에 붙인 등급 표식(¹ 노멀 ² 익셉 ³ 엘리트). 줄마다 읽힌 것끼리 다수결.
        tiers = {}
        for i, text in cands:
            m = re.search(r"[가-힣][^가-힣\d\[(]{0,4}?([123Il|'’])(?![\d가-힣])", text)
            if m:
                tiers.setdefault(i, []).append(m.group(1) if m.group(1) in "123" else "1")
        tiers = {i: max(set(v), key=v.count) for i, v in tiers.items()}
        # 이름 뒤에 붙은 괄호·대괄호 메모('크리스탈 소드 (시세확인)', '서클릿 [30~45]')는 떼고도 한 번 더 본다
        heads = [(i, re.split(r"[\[\]【】(]", t)[0]) for i, t in cands]
        cands = list(dict.fromkeys(cands + [(i, h) for i, h in heads if len(NOT_HANGUL.sub("", h)) >= 2]))
        for i, text in cands:
            key = NOT_HANGUL.sub("", QUALITY_WORDS.sub("", text))
            if len(key) == 1 and i <= 2 and key in self.short_bases:
                # 이름이 한 글자인 베이스(빌·창·캡). 한 글자는 잡글자로도 나오므로 이름 줄에서 정확히 같을 때만 받는다
                cand = (1.0, 1, self.short_bases[key], i)
                if best is None or cand[:2] > best[:2]:
                    best = cand
                continue
            if len(key) < 2:
                continue
            if key.endswith("부적"):  # 부적: '작은'이 '는'으로 읽히는 등 앞 글자가 잘 깨진다
                head = key[-4:-2]  # '작은'·'큰'·'거대' 자리 ('큰'은 '는'·'근'으로도 읽힌다)
                en = ("Grand Charm" if ("거" in head or "대" in head) else
                      "Small Charm" if ("작" in head or head.endswith("은")) else "Large Charm")
                # 크기 낱말이 깨져 '는·근·은' 한 글자만 남았으면(작은 → 은, 큰 → 는) 크기를 짐작한 것 → '이름 추정' 표시 (1차 F-17)
                sure = any(c in head for c in "거대작큰")
                cand = (0.95 if sure else 0.75, 4, en, i)
                best = max(best, cand) if best else cand
                continue
            if re.search(r"주[얼일열엄]$", key) and "Jewel" in self.catalog:  # '주얼'은 '주일'로 잘 읽힌다
                cand = (0.95, 2, "Jewel", i)
                best = max(best, cand) if best else cand
                continue
            for name, en in self.bases:
                if key == name:
                    s = 1.0
                elif key.endswith(name):
                    if i in plain:
                        # 흰색·회색 이름엔 매직 접두어가 없다. 앞에 글자가 남으면 더 긴 이름의 일부가
                        # 깨진 것이다 ('豸록 블레이드' = 발록 블레이드이지 블레이드가 아니다).
                        s = 0.7 + 0.1 * len(name) / len(key)
                    else:
                        s = 0.9 + 0.1 * len(name) / len(key)
                elif len(name) >= 3:
                    if name in key:
                        s = len(name) / len(key)
                    elif not (set(name) & set(key)):
                        continue  # 겹치는 글자가 하나도 없으면 볼 것 없다
                    else:
                        s = max(sim(name, key[-len(name):]), sim(name, key))
                else:
                    continue
                if s < 1.0 and i in tiers and self.tier.get(en):
                    # 이름이 흐릿하게 읽혔을 때만: 롱소드¹ 와 룬 소드² 처럼 글자로는 못 가르는 것을 가른다
                    s += 0.04 if self.tier[en] == tiers[i] else -0.04
                cand = (round(s, 4), len(name), en, i)
                if s >= 0.6 and s > self.base_cands.get(en, (0,))[0]:
                    self.base_cands[en] = (s, i)
                if best is None or cand[:2] > best[:2]:
                    best = cand
        self.base_score = best[0] if best else 0
        if best and best[0] >= 0.66:
            return best[2], best[3]
        return None

    @staticmethod
    def tooltip_numbers(cands):
        """툴팁의 필요 힘·필요 민첩·최대 내구도·한손/양손. 한 줄을 여러 번 읽은 값끼리 다수결.
        → {"str": 55, "dex": 39, "dur": 44, "hands": {1}} (읽은 것만)"""
        votes = {"str": [], "dex": [], "dur": []}
        hands = set()
        for _, t in cands:
            f = t.replace(" ", "")
            for k, rx in (("str", REQ_STR), ("dex", REQ_DEX)):
                m = rx.search(f)
                if m:
                    votes[k].append(int(m.group(1)))
            m = DUR_LINE.search(f)
            if m:
                votes["dur"].append(int(m.group(2)))
            if "한손" in f:
                hands.add(1)
            if "양손" in f:
                hands.add(2)
        out = {k: max(sorted(set(v)), key=v.count) for k, v in votes.items() if v}
        if hands:
            out["hands"] = hands
        return out

    def base_fit(self, en, nums, eth=False):
        """툴팁 숫자가 이 베이스의 게임 원본 값과 맞는가 → True(맞음) / False(어긋남) / None(볼 것 없음).
        필요 힘·민첩은 무형이면 10 낮고, '요구 조건 -X%' 옵션(개인 모드에서는 흰템에도 보인다)이면 둘이 같은 비율로 낮다.
        최대 내구도는 무형이면 절반+1, 고급·옵션이면 늘 수 있다 → 그런 쪽으로 다른 것은 '모름'으로 둔다."""
        st = R.bases().get(self.catalog.get(en, {}).get("ko", "").replace(" ", ""))
        if not st or not nums:
            return None
        seen = []
        lower = {}
        for k in ("str", "dex"):
            if k not in nums:
                continue
            want, got = st[k], nums[k]
            if want == 0:
                seen.append(False)
                continue
            rs = [(got + a) / want for a in ((0, 10) if eth else (0,))]  # 무형은 감소한 뒤 10 을 더 뺀다
            if 1.0 in rs:
                seen.append(True)
            elif all(r > 1 for r in rs) or max(rs) < 0.65:  # 요구 조건 감소는 35% 를 넘지 않는다
                seen.append(False)
            else:
                lower[k] = [r for r in rs if 0.65 <= r < 1]
        if len(lower) == 2:  # 힘·민첩이 둘 다 낮다 → 같은 비율(반올림 감안)이면 '요구 조건 감소', 아니면 다른 베이스
            tol = max(1.5 / st["str"], 0.03)
            seen.append(any(abs(a - b) <= tol for a in lower["str"] for b in lower["dex"]))
        if "hands" in nums and "h1" in st:
            if (2 in nums["hands"] and not st["h2"]) or (1 in nums["hands"] and not st["h1"]):
                seen.append(False)
        if "dur" in nums and st.get("dur"):
            d, got = st["dur"], nums["dur"]
            if got == d or (eth and got == d // 2 + 1):
                seen.append(True)
            elif got > d * 1.6 + 2:
                seen.append(False)
        if False in seen:
            return False
        return True if True in seen else None

    def check_base(self, en, i, nums, eth=False):
        """이름이 일부만 읽혔을 때 숫자로 베이스를 다시 고른다 (폴액스 → '액스', 롱소드 → '워 소드' — 2차 적대 리뷰 #5).
        → (영문명, 표시) — 표시: None(볼 숫자 없음) / "맞음" / "추정"(숫자가 안 맞는데 대신할 것도 없음) / "숫자"(숫자로 바꿈) / "거절" """
        fit = self.base_fit(en, nums, eth)
        if fit is not False:
            return en, ("맞음" if fit else None)
        ko = self.catalog[en]["ko"].replace(" ", "")
        alts = {e for e, (s, j) in self.base_cands.items() if j == i and e != en}
        alts |= {e for k, e in self.bases if len(k) > len(ko) and k.endswith(ko)}  # 앞 글자를 놓친 긴 이름
        good = sorted({e for e in alts if self.base_fit(e, nums, eth)})
        if len(good) == 1:
            return good[0], "숫자"
        if good:
            return en, "거절"
        # 대신할 베이스도 없다: 숫자를 잘못 읽었을 수 있다 → 이름을 글자 그대로 읽었으면 그대로, 흐리게 읽었으면 추정 표시
        return en, (None if self.base_score >= 0.9 else "추정")

    # ---------- 보여 주기 ----------
    def describe(self, rows, colors, extra=(), alts=None):
        """rows: 툴팁 줄 글(위→아래), colors: 같은 길이의 글자색.
        extra: 다른 방식으로 읽은 같은 툴팁의 글들(무형·홈 수처럼 한 방식이 놓치기 쉬운 것 확인용).
        alts: 줄마다 따로 다시 읽은 후보 글 목록 (rows 와 같은 길이). 이름·홈 수 찾을 때 함께 본다.
        → 팝업에 보여 줄 글. 판매 목록용 정리 결과는 self.last 에 남긴다."""
        self.reload()
        self.last = None
        if getattr(apppaths, "update_required", False):
            where = getattr(apppaths, "update_page", "") or getattr(apppaths, "RELEASES", "") or "프로그램을 받은 곳"
            note = getattr(apppaths, "update_message", "")
            return (f"새 버전을 받아 주세요\n▶ 이 버전은 더 이상 맞는 정보를 보여 주지 못합니다\n"
                    f"   새 버전 받는 곳: {where}" + (f"\n{note}" if note else "") + "\n ")
        alts = alts or [[] for _ in rows]
        rows = [fix_digits(r) for r in rows]
        body = list(rows)
        flat = [r.replace(" ", "") for r in body]
        cands = [(j, t) for j in range(len(rows)) for t in [rows[j]] + [fix_digits(a) for a in alts[j]]]
        row_cands = [[t.replace(" ", "") for jj, t in cands if jj == j] for j in range(len(rows))]
        every = flat + [fix_digits(t).replace(" ", "") for t in list(extra) + [t for _, t in cands]]
        joined = "".join(every)
        eth_text = joined.replace("무형의날붙이", "")  # 유니크 '무형의 날붙이'는 이름에 '무형'이 든다 (무형 여부가 아니다)
        state = {
            "eth": "무형" in eth_text or "수리불가" in joined,
            "sup": "고급" in joined,
            "unid": "미확인" in joined,
            "sockets": socket_vote(every),
            "socket_line": bool(SOCK_LINE.search(joined)),
            "rows": row_cands,
        }
        # 이름 줄(맨 위, 상점의 '판매 가격' 줄 제외) 색이 유니크·세트면 오타가 심해도 이름을 더 너그럽게 찾는다
        top = next((i for i, r in enumerate(rows) if "판매가격" not in r.replace(" ", "")), 0)
        top_q = quality_of(colors[top]) if top < len(colors) else None
        # 매직·레어 색이면 고유 이름이 아니다. 레어의 무작위 이름(용의 목소리)이
        # 비슷한 유니크·룬워드(이성의 목소리)로 잡히지 않게, 이때는 글자가 완전히 같을 때만 받는다.
        # (주황색은 제외: 개인 모드는 애니·선혈 기수 같은 인기 유니크 이름을 크래프트와 같은 주황으로 칠한다)
        # 미확인 유니크·세트는 이름 줄에 베이스 이름만 보인다 → 비슷한 다른 유니크 이름으로 짐작하지 않는다
        # (금색 '마울'이 유니크 '망울'로 잡혔다 — 2026-12-13 적대 리뷰). 미확인은 아래 베이스 길로 찾는다
        named = self.find_named([t for j, t in cands if j < 6], loose=top_q in ("unique", "set") and not state["unid"],
                                exact=top_q in ("magic", "rare") or state["unid"])
        rune = self.find_rune(cands, joined)
        if rune:
            named = (1.0, rune)
        elif self.rune_conflict:
            return self.refuse("룬 이름이 " + "·".join(f"'{n}'" for n in self.rune_conflict) + "으로 서로 다르게 읽혔습니다", body)
        elif named and named[0] < 1.0 and named[1] in self.rune_ens and "삽입" in joined:
            # '룬' 없이 맨 이름('이스트')만 읽혔는데 툴팁('삽입 가능')이 있다 → 툴팁의 'X 룬' 줄은 못 읽고
            # 보관함 룬 칸 이름표를 읽었을 수 있다. 맨 이름은 툴팁 없이 아이콘 글자만 읽힌 경우에만 받는다
            named = None
        plain = {j for j in range(len(rows)) if j < len(colors) and quality_of(colors[j]) == "white"}
        # 베이스 이름은 이름 줄 근처에서만 찾는다. 아래쪽 옵션·안내 줄의 조각('시아 +5' → 패시아, '왼쪽 클릭' → 크리스)이
        # 베이스로 잡히지 않게 (2차 적대 리뷰 #8)
        base = self.find_base([(j, t) for j, t in cands if top <= j <= top + BASE_ROWS], plain)
        if named and named[0] < 1.0 and base and self.base_score >= 1.0:
            # 베이스 이름이 글자 그대로 맞았고, 흐리게 맞은 고유 이름이 그 베이스 이름의 일부다
            # ('다이아몬드 보우'를 정확히 읽었는데 보석 '다이아몬드'(0.84)로 나왔다) → 베이스가 맞다
            nk = self.catalog[named[1]]["ko"].replace(" ", "")
            bk = self.catalog[base[0]]["ko"].replace(" ", "")
            if nk != bk and nk in bk:
                named = None
        if not named and base:
            short = self.find_short_runeword(cands, joined, base[1])
            if short:
                named = (1.0, short)
        # 룬 글자 줄: 이름보다 확실한 단서다
        letters = self.rune_letters(cands, base[1] if base else None) if base else None
        by_letters = self.by_runes.get(tuple(letters)) if letters else None
        if letters and by_letters:
            if named and self.catalog[named[1]]["kind"] == "runeword" and named[1] != by_letters:
                return self.refuse("룬워드 이름과 룬 조합이 서로 다른 룬워드를 가리킵니다", body)
            if not named or self.catalog[named[1]]["kind"] in ("base", "runeword"):
                named = (1.0, by_letters)
        if named and self.catalog[named[1]]["kind"] != "base":
            return self.show_named(named[1], body, base, state, top_q, score=named[0])
        if base and "삽입" in joined and base[0] != "Jewel":
            # '삽입 가능' 줄은 룬·보석·주얼에만 있다 → 흰템·매직 베이스로 읽혔다면 이름을 잘못 읽은 것
            return self.refuse("룬·보석 같은데 이름을 읽지 못했습니다", body)
        if base:
            en, i = base
            q = quality_of(colors[i]) if i < len(colors) else None
            if q in ("unique", "set") and top_q in ("unique", "set"):
                kind = "유니크" if q == "unique" else "세트"
                if state["unid"] and i == top:
                    # 미확인: 이름 줄에 베이스 이름만 금색·초록으로 보인다. 그 베이스로 나오는 아이템이 하나뿐이면 그것이다
                    found = self.by_base.get((q, self.catalog[en]["ko"]), [])
                    if len(found) == 1:
                        return self.show_named(found[0], body, base, state, top_q)
                    if found:
                        return self.show_unid(kind, en, found)
                # 베이스 줄까지 유니크·세트 색인데 고유 이름을 못 읽었다 → 흰템 내역으로 잘못 보여 주지 않는다
                return self.refuse(f"{kind} 아이템인데 이름을 읽지 못했습니다", body)
            if i > top and top_q in ("unique", "set", "craft") and q in ("white", None):
                # 금색 이름 줄 아래에 회색 베이스 줄 = 룬워드·유니크인데 이름을 못 읽었다 (흰템이 아니다).
                # 주황 이름 줄도 같다: 개인 모드는 인기 유니크 이름을 주황으로 칠하고, 진짜 크래프트는 베이스 줄도 주황이다
                return self.refuse("룬워드나 유니크 같은데 이름을 읽지 못했습니다", body)
            if q in ("unique", "set"):
                # 베이스 줄이 금색·초록인데 이름 줄 색은 다르게 읽혔다(주황으로 칠한 유니크 이름, 색 오독) → 흰템·매직이 아니다
                return self.refuse("유니크·세트 같은데 이름을 읽지 못했습니다", body)
            if letters:
                return self.refuse("룬워드 같은데 이름·룬 조합을 알아보지 못했습니다", body)
            # 이름이 일부만 읽혔으면 툴팁의 필요 힘·민첩·내구도·한손/양손으로 베이스를 다시 고른다
            en, how = self.check_base(en, i, self.tooltip_numbers([(j, t) for j, t in cands if j > i]), state["eth"])
            if how == "거절":
                return self.refuse("베이스 이름이 일부만 읽혔고 필요 능력치로도 하나로 정하지 못했습니다", body)
            label = self.catalog[en].get("label")
            if q in ("magic", "rare", "craft") or (q is None and BUCKET_OF_LABEL.get(label)):
                # 이름 모양으로 한 번 더 확인: 매직은 이름 한 줄(접두어 + 베이스 + 접미어), 레어·크래프트는
                # 무작위 이름 줄 아래에 베이스 이름 줄이 따로 있다. 글자색과 모양이 엇갈리면 판정하지 않는다
                shape = "magic" if i == top else "rarelike" if i == top + 1 else None
                if q == "magic" and shape == "rarelike":
                    return self.refuse("매직(파란색)인데 이름이 레어처럼 두 줄입니다", body)
                if q == "magic" and shape is None:
                    # 매직 이름은 맨 위 한 줄이다. 그보다 아래 파란 옵션 줄에서 베이스 이름 조각을 찾은 것 (이름 줄을 못 읽음)
                    return self.refuse("매직(파란색) 같은데 이름 줄을 읽지 못했습니다", body)
                if q in ("rare", "craft") and shape == "magic":
                    return self.refuse("레어·크래프트 색인데 이름이 매직처럼 한 줄입니다", body)
                if q is None and shape:
                    q = shape  # 글자색을 못 읽었으면 이름 모양으로
                res = self.show_magic(en, q, row_cands)
            else:
                # 흰템은 베이스 이름이 툴팁 맨 위 줄이다. 그 위에 못 알아본 한글 줄이 있으면 유니크·룬워드 이름을
                # 못 읽은 것일 수 있다 (영혼 이름을 '(영은)'으로 읽어 '[흰템] 모너크 (4솟)'이 됐다 — 2026-12-13 적대 리뷰)
                if any(len(NOT_HANGUL.sub("", r)) >= 2 for r in rows[top:i]):
                    return self.refuse("흰템 이름 줄 위에 알아보지 못한 줄이 있습니다 (유니크·룬워드 이름일 수 있음)", body)
                # 베이스 바로 아래 금색 줄이 룬 글자 줄 같다(따옴표, 또는 한 글자만 빼면 룬 이름으로 나뉨) → 이름 줄을 통째로
                # 못 읽은 룬워드다 ('탈주을오르트앰' 처럼 룬 글자를 한 자 틀리면 룬 조합으로도 못 찾아 흰템이 됐다)
                near = [t for j, t in cands if i < j <= i + 2 and j < len(colors) and quality_of(colors[j]) == "unique"]
                if any(re.match(r"^\W*['‘`].+['’`]\W*$", t.strip()) or self._rune_like(t) for t in near):
                    return self.refuse("룬워드 같은데 이름·룬 조합을 알아보지 못했습니다", body)
                res = self.show_base(en, state)
            if how == "숫자":
                res = res.replace("\n", "  ※ 이름이 일부만 읽혀 필요 능력치로 고름\n", 1)
            elif how == "추정" or (self.base_score <= 0.8 and how != "맞음"):
                # 이름이 흐리게 읽혀 비슷한 이름으로 짐작했고 툴팁 숫자로도 확인하지 못한 경우
                res = res.replace("\n", "  ※ 이름 추정 (흐리게 읽힘)\n", 1)
            return res
        return NO_NAME + "\n(배경이 복잡한 곳의 짧은 회색 이름을 잘 못 읽습니다)\n읽은 글: " + " / ".join(body[:2])

    def refuse(self, why, body):
        return f"{why}. 마우스를 살짝 옮겨 다시 눌러 보세요.\n(틀린 정보를 보여 주지 않으려고 판정하지 않았습니다)\n" \
               "읽은 글: " + " / ".join(body[:2])

    # ---------- 공통 조각 ----------
    def footer(self):
        h = self.hist
        to = str(h.get("data_to") or "")
        stamp = f"{to[5:7]}/{to[8:10]} {to[11:16]}" if len(to) >= 16 else "?"
        return [f"카오스큐브 래더 소프트코어 경매 낙찰 · {stamp}까지 받은 자료"]

    def stale_line(self):
        """자료가 오래됐으면 분류 바로 아래에 보일 경고 한 줄 (목록)."""
        age = age_hours(self.hist.get("data_to"))
        if age is None or age < STALE_H:
            return []
        return [f"   ※ 가장 최근 낙찰이 {age:.0f}시간 전입니다 · 시세 받기가 멈췄을 수 있어요 (아이콘 메뉴 맨 윗줄에서 받은 시각 확인)"]

    def stale(self):
        age = age_hours(self.hist.get("data_to"))
        return age is not None and age >= OLD_H

    def verdict_lines(self, cat, info, basis="", subject="이 상태로"):
        days = int(self.hist.get("judge_days") or 14)
        if cat == "hold":  # 옛 거래 내역 파일(낙찰 3건 미만을 보류로 적던 때) — 다음 시세 받기 뒤에는 안 나온다
            return ["▶ 판단 보류", "   거래 자료가 옛 형식입니다 · 다음 시세 받기 뒤에 다시 눌러 보세요"]
        if cat == "none":
            if not self.hist.get("data_to"):  # 거래 자료 자체가 없다 (첫 받기 전·파일 깨짐) ≠ 거래가 없다
                return ["▶ 판단 보류", "   거래 자료가 아직 없습니다 · 시세를 받은 뒤 다시 눌러 보세요",
                        "   (시세 자동 받기를 꺼 두었다면 아이콘 메뉴에서 켜세요)"]
            # 제목으로 아이템을 알아보지 못한 글은 셈에 없다 → '없다'고 단정하지 않는다
            return ["▶ " + H.CAT_WORDS["none"],
                    f"   최근 {days}일 동안 {subject} 올라온 판매 글을 찾지 못했습니다 (제목으로 알아본 글만 셉니다)"] \
                + self.stale_line()
        word = H.CAT_WORDS[cat] + (" (오래된 자료 기준)" if self.stale() else "")
        n, listed = info["n"], info["listed"]
        if n == 0:
            why = [f"   최근 {days}일 판매 글 {listed}건이 올라왔지만 하나도 안 팔림{basis}"]
            if info.get("ask"):
                why.append(f"   싼지 비싼지는 안 팔린 글의 시작가로 봄 (가운데 값이 {H.CHEAP} CP 이하면 싸다)")
        elif n < H.HOLD_MIN:
            why = [f"   최근 {days}일 판매 글 {listed}건 중 {n}건만 팔림{basis} · 건수가 적어 참고만"]
        else:
            why = [f"   최근 {days}일 낙찰 {n}건 · 올라온 판매 글 {listed}건 중 {info['rate']:.0%} 팔림{basis}"]
        if n:
            # 무엇과 비교한 분류인지 (2차 적대 리뷰 안내 #3). 가격 하나를 정하지 않으므로 숫자는 기준만 적는다
            note = (" · 두 낙찰가가 10배 넘게 엇갈림" if info.get("spread") else
                    f" · 동떨어진 낙찰 {info['outliers']}건은 빼고 봄" if info.get("outliers") else "")
            why.append(f"   싸다 = 최근 낙찰가의 가운데 값이 {H.CHEAP} CP 이하{note}")
        return [f"▶ {word}"] + why + self.stale_line()

    def unsold_block(self, v):
        """팔린 게 거의 없을 때: 올라왔지만 안 팔린 글 (날짜 · 시작가 · 글 제목)."""
        if not v or v.get("n", 0) >= H.HOLD_MIN or not v.get("unsold"):
            return []
        out = ["안 팔린 글 (날짜 · 시작가 · 글 제목)"]
        for r in v["unsold"][:4]:
            price = f"{money(r[1])} CP" if r[3] <= 1 else f"개당 {money(r[1])} CP ({r[3]}개 묶음)"
            out.append(f"   {when(r[0])} · {price} · {r[2][:30]}")
        return out

    def old_block(self, v):
        """30일이 지났지만 남겨 둔 낙찰: 드물게 나오는데 비싸게 팔린 것 (history.py 의 RARE_* · 2026-12-16 사용자 결정).
        최근 거래가 거의 없을 때 값의 근거가 된다. 날짜는 연도까지 (오래된 것이라)."""
        old = (v or {}).get("old") or []
        if not old:
            return []
        out = [f"예전 낙찰 ({self.hist.get('days') or 30}일 넘음 · 드물게 나와서 남겨 둔 비싼 거래)"]
        for r in old[:3]:
            price = f"{money(r[1])} CP" if r[3] <= 1 else f"개당 {money(r[1])} CP ({r[3]}개 묶음)"
            out.append(f"   {r[0][:10]} · {price} · {r[2][:30]}")
        return out

    def rows_block(self, rows, d=None, mine=None, title="최근 낙찰"):
        """낙찰 내역 줄들. 내 변동옵과 비슷한 거래를 먼저(≈ 표시), 나머지는 최근 것부터."""
        title = title.replace("최근", f"최근 {self.hist.get('days') or 30}일", 1)  # 분류(14일)와 목록 기간이 달라서 적어 둔다
        if not rows:
            # 거래 자료 자체가 없으면 '기록 없음'이라고 하지 않는다 (위의 '판단 보류 · 거래 자료가 아직 없습니다'로 충분)
            return [f"{title}: 기록 없음"] if self.hist.get("data_to") else []
        sim_rows, rest = [], []
        for r in rows:
            vals = R.vals_by_index(d, r[5]) if d else {}
            dist = R.distance(d, mine, vals) if d and mine and vals else None
            (sim_rows if dist is not None and dist <= SIMILAR else rest).append(r)
        pick = sim_rows[:5]
        pick += rest[:SHOW_ROWS - len(pick)]  # 비슷한 것 먼저, 그 안에서는 최근 것부터 (내역이 이미 최근순이다)
        head = f"{title} (날짜 · 낙찰가 · 글 제목)" + (" · ≈ 내 옵션과 비슷" if sim_rows else "")
        out = [head]
        for r in pick:
            mark = " ≈ " if r in sim_rows else "   "  # 앞을 띄워 둔다: 팝업이 '무엇: 어떻다' 표로 나누지 않게
            price = f"{money(r[1])} CP" if r[3] <= 1 else f"개당 {money(r[1])} CP ({r[3]}개 묶음)"
            out.append(f"{mark}{when(r[0])} · {price} · {r[2][:30]}")
        return out

    def similar_verdict(self, v, d, mine):
        """내 변동옵과 비슷한 거래만으로 분류할 수 있으면 (분류, 숫자). 근거가 모자라면 None."""
        if not (d and mine):
            return None
        since = self._judge_since()
        sold, asks, listed = [], [], 0
        for r in v.get("rows", []) + v.get("unsold", []):
            if r[0] < since or not r[5]:
                continue
            dist = R.distance(d, mine, R.vals_by_index(d, r[5]))
            if dist is None or dist > SIMILAR:
                continue
            listed += 1
            (sold if r[4] else asks).append(r[1])
        # 비슷한 옵션 거래가 3건 이상 팔렸거나, 5건 이상 올라왔으면(안 팔린 것도 근거다) 그것만으로 판단
        if len(sold) < H.HOLD_MIN and listed < H.GOOD_MIN:
            return None
        return H.classify(sold, listed, asks)

    def _judge_since(self):
        days = float(self.hist.get("judge_days") or 14)
        return apppaths.kst_stamp(time.time() - days * 86400, "%Y-%m-%dT%H:%M")  # 글 시각이 한국 시간 (1차 T1)

    # ---------- 유니크·세트·룬워드·잡템 ----------
    def show_named(self, en, body, base, state, top_q, score=1.0):
        it = self.catalog[en]
        kind = it["kind"]
        kinds = {"unique": "유니크", "set": "세트", "misc": "", "runeword": "룬워드"}
        entry = self.hist["items"].get(en, {"variants": {}})
        vs = entry["variants"]
        bname = self.catalog[base[0]]["ko"] if base else None
        d = res = None
        if kind in ("unique", "set", "runeword") and not state["unid"]:
            ds = R.defs(it["ko"], en, kind)
            if ds:
                d, res = R.pick(ds, state["rows"])
                ok, why = R.verdict(res)
                if not ok:
                    return self.refuse(f"이름은 '{it['ko']}'{josa_ro(it['ko'])} 읽혔지만 {why}", body)
        mine = {}
        cls = None
        if res:
            for x in res["lines"]:
                if x["pct"] is not None:
                    mine[x["i"]] = x["vals"][R.var_slot(x["line"])]
                if x["line"]["k"] == "randclass" and x["alt"] is not None:
                    cls = CLASS_VARIANT[x["alt"]]
        # 어느 상태의 거래를 볼지
        note = ""
        if kind == "misc":
            want = ""
        elif kind == "runeword":
            carrier = self.catalog[base[0]]["ko"].replace(" ", "") if base else ""  # 거래 쪽(prices.parse)과 같이 이름 전체
            want = f"{'에테' if state['eth'] else ''}{carrier}"
            if want not in vs:
                if state["eth"] and "에테" in vs:
                    note = f"이 베이스({bname or '못 읽음'})의 에테 거래 기록이 없어 베이스를 안 적은 에테 거래를 봅니다"
                    want = "에테"
                elif state["eth"]:  # 무형인데 무형 아닌 거래를 보여 주지 않는다 (유니크와 같은 규칙)
                    note = "무형(에테) 상태로 거래된 기록이 없습니다"
                    want = "에테"
                else:
                    note = f"이 베이스({bname or '못 읽음'})로 거래된 기록이 없어 베이스를 안 적은 거래를 봅니다"
                    want = "일반"
        elif en == "Hellfire Torch":
            want = "미확" if state["unid"] else (cls or "묻지마")
            if not state["unid"] and not cls:
                note = "어느 직업 횃불인지 못 읽어 '묻지마' 거래를 봅니다"
        else:
            want = "미확" if state["unid"] else ("에테" if state["eth"] else "감정")
            if state["eth"] and "에테" not in vs:
                note = "무형 상태로 거래된 기록이 없습니다"
        head = f"[{kinds.get(kind, '')}] {it['ko']}".replace("[] ", "")
        if kind == "runeword":
            head = f"[룬워드] {it['ko']} · 베이스: {bname or '못 읽음'} · {'무형(에테)' if state['eth'] else '무형 아님'}"
        elif kind in ("unique", "set") and d:
            head += f" · {d.get('base_ko') or ''}".rstrip(" ·") + (" · 무형" if state["eth"] else "")
        if en == "Hellfire Torch" and cls:
            head += f" · {cls}"
        if state["unid"] and kind in ("unique", "set"):
            head += " · 미확인"
        rivals = self.rivals(en, kind, state["rows"], res) if score < 1.0 and res else []
        better = [ko for ko, b in rivals if b]
        if better:
            return self.refuse(f"이름은 '{it['ko']}'{josa_ro(it['ko'])} 흐리게 읽혔지만 옵션은 '{better[0]}'에 더 맞습니다", body)
        rivals = [ko for ko, _ in rivals]
        if score < 1.0 and (not res or res.get("seen", res["fixed"][0] + res["var"][0]) <= 1 or rivals):
            # 이름이 흐리게 읽혀 비슷한 이름으로 짐작했고, 옵션 대조로도 확인하지 못했다 — 대조한 줄이 하나뿐이거나,
            # 이름이 비슷한 다른 아이템도 옵션이 똑같이 맞는다 (잠복하는·새로워진 칠흑의 천공, 서리·돌 보호자 — 2차 적대 리뷰 #6)
            head += "  ※ 이름 추정 (흐리게 읽힘" + (f" · 비슷한 아이템: {'·'.join(rivals[:3])}" if rivals else "") + ")"
        v = vs.get(want)
        out = [head]
        sv = self.similar_verdict(v, d, mine) if v else None
        if v and sv:
            out += self.verdict_lines(sv[0], sv[1], " (내 옵션과 비슷한 거래 기준)")
        elif v:
            out += self.verdict_lines(v["cat"], v, " (이 아이템 전체 기준)" if mine else "")
        else:
            out += self.verdict_lines("none", {"n": 0, "listed": 0})
        if note:
            out.append(f"   {note}")
        if res:
            out += self.roll_lines(d, res)
        rows = v["rows"] if v else []
        out += self.rows_block(rows, d, mine)
        out += self.unsold_block(v)
        out += self.old_block(v)
        prime = vs.get("으뜸" + want) if want and not want.startswith("으뜸") else None
        if prime and prime["cat"] not in ("hold", "none"):
            out.append(f"참고: 으뜸이면 → {H.CAT_WORDS[prime['cat']]} (최근 낙찰 {prime['n']}건)")
        out += self.footer()
        self.last = {"kind": kinds.get(kind) or "재료", "ko": it["ko"], "en": en, "variant": want, "base": bname,
                     "eth": state["eth"], "cat": (sv[0] if sv else v["cat"]) if v else "none",
                     "rows": rows[:5], "old": (v or {}).get("old", [])[:3],
                     "mine": {d["lines"][i]["t"]: x for i, x in mine.items()} if d else {},
                     # 줄마다 게임 범위와 대조해 정한 수치 — 판매글이 같은 값을 쓴다 (2026-12-22: 팝업은 12, 판매글은 '2올레')
                     "read": [{"row": x["row"], "text": R.show_value(x["line"], x["vals"]), "vals": list(x["vals"]),
                               "ok": R.check_vals({**x["line"], "note": None}, x["vals"])[0], "var": x["pct"] is not None}
                              for x in res["lines"] if x["line"].get("v")] if res else []}
        return "\n".join(out)

    def rivals(self, en, kind, rows, res):
        """이름이 비슷하고(또는 이 이름을 품고) 툴팁 옵션도 이 아이템만큼 잘 맞는 같은 종류의 다른 아이템.
        → [(이름, 옵션이 더 잘 맞는가)]. 옵션 표가 같은 형제(잠복하는 칠흑의 천공 / 칠흑의 천공)는 옵션 대조로 가를 수 없다."""
        mine = NOT_HANGUL.sub("", self.catalog[en]["ko"])
        my_score = res["fixed"][0] + res["var"][0] - len(res["bad"]) * 0.5
        out, seen = [], set()
        for key, e2 in self.names:
            if e2 == en or self.catalog[e2]["kind"] != kind or self.catalog[e2]["ko"] in seen:
                continue
            if mine not in key and key not in mine and sim(key, mine) < 0.6:
                continue
            ds = R.defs(self.catalog[e2]["ko"], e2, kind)
            if not ds:
                continue
            d2, r2 = R.pick(ds, rows)
            if not r2 or not R.verdict(r2)[0]:
                continue
            s2 = r2["fixed"][0] + r2["var"][0] - len(r2["bad"]) * 0.5
            if s2 >= my_score:
                seen.add(self.catalog[e2]["ko"])
                out.append((self.catalog[e2]["ko"], s2 > my_score))
        return out

    def roll_lines(self, d, res):
        """옵션 대조 결과 줄들."""
        var = [x for x in res["lines"] if R.is_var(x["line"])]
        total = res["var"][1]
        if not total:
            return ["옵션: 변동옵 없음 (옵션 수치가 고정된 아이템)"]
        out = ["옵션 대조 (게임 원본 범위)"]
        pcts = []
        for x in var:
            ln = x["line"]
            vs = R.var_slot(ln)
            lo, hi = ln["v"][vs]
            rng = f"{lo}~{hi}" if lo >= 0 else f"{hi}~{lo}"
            if x["pct"] is None:
                why = "수치가 범위 밖 (잘못 읽었을 수 있음)" if not x["ok"] else "수치를 못 읽음"
                out.append(f"  {R.name_of(ln)} · 범위 {rng} · {why}")
                continue
            pcts.append(x["pct"])
            out.append(f"  {R.show_value(ln, x['vals'])} · 범위 {rng} · {x['pct']:.0%}")
        missing = [ln for i, ln in enumerate(d["lines"]) if R.is_var(ln) and i not in {x["i"] for x in var}]
        for ln in missing[:3]:
            lo, hi = ln["v"][R.var_slot(ln)]
            out.append(f"  ({R.name_of(ln)} 줄을 못 읽음 · 범위 {lo}~{hi})")
        if pcts:
            avg = sum(pcts) / len(pcts)
            out.append(f"  → 변동옵 {total}개 중 {len(pcts)}개 읽음 · 평균 {avg:.0%} ({R.grade_word(avg)})")
        return out

    def show_unid(self, kind, base_en, found):
        """미확인 유니크·세트인데 그 베이스로 나오는 아이템이 여럿: 후보마다 '미확' 거래 분류."""
        bko = self.catalog[base_en]["ko"]
        out = [f"[미확인 {kind}] {bko}", "▶ 판단 보류",
               f"   이 베이스로 나오는 {kind}가 {len(found)}종이라 감정 전에는 어느 것인지 모릅니다"]
        rest = []
        for en in found:
            v = self.hist["items"].get(en, {"variants": {}})["variants"].get("미확")
            if v and v["cat"] != "none":
                out.append(f"{self.catalog[en]['ko']} (미확 거래): {H.CAT_WORDS[v['cat']]} · 낙찰 {v['n']}건")
            else:
                rest.append(self.catalog[en]["ko"])
        if rest and not self.hist.get("data_to"):  # 거래 자료 자체가 없다 ≠ 거래가 없다
            out.append("   거래 자료가 아직 없습니다 · 시세를 받은 뒤 다시 눌러 보세요")
        elif rest:
            out.append(f"   미확 거래 기록 없음: {', '.join(rest[:8])}" + (" 외" if len(rest) > 8 else ""))
        self.last = {"kind": kind, "ko": f"미확인 {bko}", "en": base_en, "variant": "미확", "cat": "hold", "rows": [],
                     "eth": False, "mine": {}}
        return chr(10).join(out + self.footer())

    # ---------- 흰템 ----------
    def show_base(self, en, state):
        it = self.catalog[en]
        entry = self.hist["items"].get(en, {"variants": {}})
        vs = entry["variants"]
        sock = state["sockets"]
        if sock is None and not state["socket_line"]:
            sock = "0"  # 홈 줄이 아예 없다 = 홈 없는 아이템
        flags = f"{'에테' if state['eth'] else ''}{'고급' if state['sup'] else ''}"
        if sock is None:  # 홈 줄은 있는데 수를 못 읽었다 → 0솟으로 단정하지 않는다
            head = f"[흰템] {it['ko']} ({flags + ' · ' if flags else ''}홈 수 못 읽음)"
            rows = sorted((r for k, v in vs.items() if k.startswith(flags) for r in v["rows"]), key=lambda r: r[0],
                          reverse=True)
            out = [head, "▶ 판단 보류", "   홈 수를 읽지 못해 어느 거래와 비교할지 모릅니다 · 아래는 같은 베이스 전체"]
            out += self.stale_line()
            out += self.rows_block(rows)
            self.last = {"kind": "흰템", "ko": it["ko"], "en": en, "variant": None, "cat": "hold", "rows": rows[:5],
                         "eth": state["eth"], "mine": {}}
            return "\n".join(out + self.footer())
        want = f"{flags}{sock}솟"
        head = f"[흰템] {it['ko']} ({want})"
        v = vs.get(want)
        out = [head]
        out += self.verdict_lines(v["cat"], v) if v else self.verdict_lines("none", {"n": 0, "listed": 0})
        out += self.rows_block(v["rows"] if v else [])
        out += self.unsold_block(v)
        out += self.old_block(v)
        self.last = {"kind": "흰템", "ko": it["ko"], "en": en, "variant": want, "cat": v["cat"] if v else "none",
                     "rows": (v["rows"] if v else [])[:5], "old": (v or {}).get("old", [])[:3], "eth": state["eth"],
                     "mine": {}}
        return "\n".join(out + self.footer())

    # ---------- 매직·레어 ----------
    def jargon(self, bucket, rows):
        """옵션 줄 → 거래글 은어 제목. rows: 줄마다 판독 후보 목록(띄어쓰기 없앤 글)."""
        words = []
        for cands in rows:
            for f in cands:
                w = self.affix_word(bucket, re.sub(r"되(?=[\d(\[]|$)", "+1", f))  # '+1' 이 '되' 로 읽힌다
                if w:
                    words.append(w)
                    break
        if bucket != "스킬참":
            words.insert(0, BUCKET_WORD[bucket])
        return " ".join(dict.fromkeys(words))

    @staticmethod
    def tab_class(tab, f):
        """두 직업이 같이 쓰는 계열(전투: 성기사·야만용사, 소환: 강령술사·드루이드)이면 줄 꼬리 '(성기사 전용)'의 직업을
        '(팔라)'로 붙인다 — magic_rare 가 직업별로 나눠 센 거래와 맞춘다. 숫자 앞에 붙이면 '팔라 2' = +2 팔라 기술로 읽히므로 괄호."""
        if tab not in MR.SHARED_TABS:
            return ""
        m = re.search(CLASS_RE, f)
        cls = CLASS_KO[m.group(0)] if m else None
        return f"({cls})" if cls in MR.SHARED_TABS[tab] else ""

    def affix_word(self, bucket, f):
        if "~" in f:
            return None  # 개인 모드의 범위 메모 줄은 내 옵션이 아니다
        m = re.match(rf"^({CLASS_RE})(?:기술)?(?:레벨)?{NUM}(?!\d)", f)
        if m:
            return f"{m.group(2)}{CLASS_KO[m.group(1)]}"
        if bucket == "스킬참":  # 스킬참은 계열만 보면 되므로 수치를 못 읽어도 된다
            m = re.match(rf"^({TAB_RE})", f)
            if m and not re.match(r"^(냉기|화염|번개|독)저항", f):
                return f"{TAB_KO[m.group(1)]}스킬참{self.tab_class(TAB_KO[m.group(1)], f)}"
        m = re.match(rf"^({TAB_RE}){NUM}(?!\d)", f)  # 꼬리 '(원소술사 전용)' 허용
        if m:
            return f"{m.group(2)}{TAB_KO[m.group(1)]}{self.tab_class(TAB_KO[m.group(1)], f)}"
        for pat, fmt in AFFIXES:
            m = re.match(pat, f)
            if m:
                w = fmt.format(*m.groups())
                return w[:-1] if bucket == "스몰참" and w.endswith("맥뎀") else w
        return None

    def show_magic(self, en, q, rows):
        it = self.catalog[en]
        qname = {"magic": "매직", "rare": "레어", "craft": "크래프트", "rarelike": "레어/크래프트"}.get(q, "매직/레어")
        head = f"[{qname}] {it['ko']}"
        bucket = BUCKET_OF_LABEL.get(it.get("label"))
        if not bucket:
            self.last = {"kind": qname, "ko": it["ko"], "en": en, "variant": None, "cat": "hold", "rows": [],
                         "eth": False, "mine": {}}
            return "\n".join([head, "▶ 판단 보류", f"   이 종류({qname} {it['ko']})는 거래 자료를 따로 모으지 않습니다"]
                             + self.footer())
        title = self.jargon(bucket, rows)
        hit = MR.classify(title)
        if bucket == "스킬참" and not (hit and hit[0] == bucket):
            # 스킬참 시세는 계열(혼돈·번개…)로만 모은다. 계열을 못 읽었거나 직업 기술 줄로 읽혔으면
            # '거래 기록 없음'이라고 단정하지 않는다 (2026-12-13 재대조 F10)
            shared = re.search(rf"({'|'.join(MR.SHARED_TABS)})스킬참(?!\()", title)
            why = (f"'{shared.group(1)} 기술'은 두 직업에 있는데 어느 직업 전용인지 읽지 못했습니다" if shared
                   else "직업 기술 줄로 읽혀 계열별 스킬참 거래와 비교할 수 없습니다" if any(v in title for v in CLASS_KO.values())
                   else "스킬 계열을 읽지 못해 어느 스킬참인지 모릅니다")
            self.last = {"kind": qname, "ko": it["ko"], "en": en, "variant": None, "cat": "hold", "rows": [],
                         "eth": False, "mine": {}}
            return "\n".join([head, "▶ 판단 보류", f"   {why} · 마우스를 살짝 옮겨 다시 눌러 보세요"] + self.footer())
        table = self.hist.get("magic", {}).get(bucket, {})
        # 맨 앞 종류 낱말(주얼·반지…)만 뗀다. 스킬참은 종류 낱말이 없고 '혼돈스킬참' 자체가 옵션이다
        mine_words = " ".join(title.split()[1:]) if bucket != "스킬참" else title
        out = [head]
        exact = table.get(hit[1]) if hit and hit[0] == bucket else None
        if exact:
            out += self.verdict_lines(exact["cat"], exact, " (같은 옵션 조합 기준)", subject="이 옵션 조합으로")
        else:
            out += self.verdict_lines("none", {"n": 0, "listed": 0}, subject="이 옵션 조합으로")
        out.append(f"내 옵션 (거래 글 표기): {mine_words or '거래에 쓰이는 옵션 없음'}")
        rows_ = list(exact["rows"]) if exact else []
        out += self.rows_block(rows_, title="같은 조합 최근 낙찰")
        out += self.unsold_block(exact)
        out += self.old_block(exact)
        if not exact or exact["n"] < H.HOLD_MIN:
            mine = sig_tokens(hit[1]) if hit else {}
            similar = [(s, v) for s, v in table.items()
                       if v["n"] >= H.HOLD_MIN and s != (hit and hit[1]) and dominated(sig_tokens(s), mine)]
            if similar:
                s, v = max(similar, key=lambda sv: (len(sig_tokens(sv[0])), sv[1]["n"]))
                out.append(f"내 옵션에 들어 있는 조합 '{s}': {H.CAT_WORDS[v['cat']]} (최근 낙찰 {v['n']}건)")
                out += self.rows_block(v["rows"][:4], title=f"'{s}' 최근 낙찰")
            elif bucket == "주얼":
                out.append("쓸모 있는 옵션이 없는 주얼 = 잡주얼 (한 개로는 안 팔림, 크래프트 재료로 묶어서 팔림)")
        self.last = {"kind": qname, "ko": it["ko"], "en": en, "variant": hit[1] if hit else None,
                     "cat": exact["cat"] if exact else "none", "rows": rows_[:5], "old": (exact or {}).get("old", [])[:3],
                     "eth": False,
                     "mine": {}, "words": mine_words}
        return "\n".join(out + self.footer())


# 괄호 속 홈 수를 한국어 판독기가 한글로 읽는 경우 (캡처에서 확인한 것들)
SOCKET_HANGUL = {"기": "2", "회": "3", "시": "4", "되": "5", "의": "5", "와": "5"}


SOCK_LINE = re.compile(r"[홈흠]있[음옴읍]")  # '홈 있음'이 '흠 있옴'처럼 읽혀도 홈 줄로 본다 (못 보면 0솟으로 단정했다)


def socket_vote(texts):
    """'홈 있음 (N)' 의 N. 여러 판독 결과 중 숫자로 읽힌 것끼리 다수결, 없으면 한글 오독 표로.
    표가 갈리면(동점이거나 가장 많은 수가 3분의 2 미만) 못 읽은 것으로 본다 → None (팝업: '홈 수 못 읽음')."""
    digits, hangul = [], []
    for f in texts:
        m = re.search(SOCK_LINE.pattern + r"[(\[{〔]?(\S)(\S?)", f)
        if not m:
            continue
        c = m.group(1)
        if c == "1" and m.group(2) in tuple("23456"):  # '(4)'의 '('가 l 로 읽혀 '14)'가 됐다 — 홈은 6개까지라 14 는 없다
            c = m.group(2)
        if c in "123456":
            digits.append(c)
        elif c in SOCKET_HANGUL:
            hangul.append(SOCKET_HANGUL[c])
    pool = digits or hangul
    if not pool:
        return None
    top = max(sorted(set(pool)), key=pool.count)  # 같은 입력이면 늘 같은 답 (set 순서에 맡기면 실행마다 달랐다)
    if pool.count(top) * 3 < len(pool) * 2:
        return None
    return top


def sig_tokens(sig):
    """'2소서 10패캐' → {'소서': 2, '패캐': 10}, '패캐+듀얼링' → {'패캐': 1, '라흡': 1, '마흡': 1}."""
    out = {}
    for part in re.split(r"[ +]+", (sig or "").replace("링", "")):
        m = re.match(r"(\d*)(\D+)$", part)
        if not m:
            continue
        n, unit = int(m.group(1) or 1), m.group(2)
        if unit == "듀얼":
            out["라흡"] = out["마흡"] = 1
        else:
            out[unit] = n
    return out


def dominated(need, have):
    """need 의 모든 옵션을 have 가 같은 수치 이상으로 갖췄나."""
    return bool(need) and all(u in have and have[u] >= n for u, n in need.items())
