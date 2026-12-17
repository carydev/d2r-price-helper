"""유니크·세트·룬워드의 옵션 줄과 수치 범위표(data/item-stats.json)를 만든다. 개발용 — 프로그램은 결과 파일만 읽는다.

입력: build/gamedata/ (tools/dev/gamedata/casc_read.py 로 설치된 게임 폴더의 원본 저장소에서 꺼낸 것, 내려받기 없음)
  casc_read.py "<게임 폴더>" extract build/gamedata "=excel/uniqueitems.txt" ... (머리말 참고)

결과의 한 줄 = 게임 툴팁의 옵션 한 줄:
  t  : 한국어 표시 형식 (게임 문자열 그대로. %+d %d 자리에 수치가 들어간다)
  v  : 수치 자리마다 [최소, 최대]. 최소 != 최대 인 자리가 '변동옵'
  k  : 무엇의 줄인지 (능력치 이름 또는 묶음 이름)
  note: perlevel(레벨에 비례 — 수치를 따지지 않음), skip(수치를 계산하지 않음: 독 피해 등),
        anyclass(어느 직업 기술인지가 무작위 — 지옥불 횃불)
  src: 이 줄에 수치를 보탠 속성 수 (2 이상이면 합친 값)

게임이 패치되면: casc_read.py 로 다시 꺼내고 → make_stats.py
"""
import csv
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
G = ROOT / "build" / "gamedata" / "data"
X = G / "global" / "excel"
LNG = G / "local" / "lng" / "strings"
OUT = ROOT / "data" / "item-stats.json"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CLASS_ORDER = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin", "Warlock"]
CLASS_CODE = {"ama": 0, "sor": 1, "nec": 2, "pal": 3, "bar": 4, "dru": 5, "ass": 6, "war": 7}
GROUPS = {  # dgrp: 네 능력치가 같은 값이면 한 줄로 나온다
    "all-stats": (["strength", "energy", "dexterity", "vitality"], "Moditem2allattrib"),
    "res-all": (["fireresist", "lightresist", "coldresist", "poisonresist"], "strModAllResistances"),
}
RANGE_PAIRS = {  # (최소 능력치, 최대 능력치) → 'X - Y 추가' 한 줄
    ("mindamage", "maxdamage"): "strModMinDamageRange",
    ("firemindam", "firemaxdam"): "strModFireDamageRange",
    ("coldmindam", "coldmaxdam"): "strModColdDamageRange",
    ("lightmindam", "lightmaxdam"): "strModLightningDamageRange",
    ("magicmindam", "magicmaxdam"): "strModMagicDamageRange",
}
NOT_SHOWN = {"maxdurability", "coldlength", "poisonlength", "item_extrablood", "item_numsockets_hidden"}


def tab(name):
    with open(X / name, encoding="utf-8", errors="replace", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def strings(name):
    return {e["Key"]: e for e in json.loads((LNG / name).read_text(encoding="utf-8-sig"))}


MOD = {k: e["koKR"] for k, e in strings("item-modifiers.json").items()}
SKILLSTR = {k: e["koKR"] for k, e in strings("skills.json").items()}
NAMES = strings("item-names.json")
RUNESTR = strings("item-runes.json")
STAT = {s["Stat"]: s for s in tab("itemstatcost.txt")}
PROP = {p["code"]: p for p in tab("properties.txt")}
CHAR = {c["class"]: c for c in tab("charstats.txt")}
SKILLS = tab("skills.txt")
SKILLDESC = {d["skilldesc"]: d for d in tab("skilldesc.txt")}
SKILL_BY = {}
for s in SKILLS:
    d = SKILLDESC.get(s["skilldesc"])
    ko = SKILLSTR.get(d["str name"]) if d else None
    if not ko:
        continue
    for key in (s["skill"], s.get("*Id")):
        if key:
            SKILL_BY[key.lower()] = (ko, s["charclass"])
CLASS_OF_CODE = {"ama": "Amazon", "sor": "Sorceress", "nec": "Necromancer", "pal": "Paladin", "bar": "Barbarian",
                 "dru": "Druid", "ass": "Assassin", "war": "Warlock"}


def ko_name(key):
    e = NAMES.get(key) or RUNESTR.get(key)
    if not e:
        return None
    return re.sub(r"ÿc.", "", e["koKR"]).split("\n")[-1].strip()


def en_name(key):
    e = NAMES.get(key) or RUNESTR.get(key)
    return e["enUS"].split("\n")[-1].strip() if e else None


def num(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return 0


def skill(par):
    return SKILL_BY.get(str(par).lower())


def stat_fmt(stat):
    s = STAT.get(stat)
    if not s:
        return None
    f = MOD.get(s["descstrpos"])
    if f and s.get("descstr2") and MOD.get(s["descstr2"]):
        f = f"{f} {MOD[s['descstr2']]}"
    return f


class Builder:
    def __init__(self):
        self.acc = {}      # 능력치 → [최소, 최대, 보탠 속성 수, 변동인 기여 수, 처음 나온 순서]
        self.special = []  # 능력치 합산이 아닌 줄들 (스킬·확률 시전·충전 등)
        self.order = 0
        self.groups = {}   # 묶음 속성 이름 → 같은 값을 받은 능력치들

    def add(self, stat, lo, hi):
        a = self.acc.setdefault(stat, [0, 0, 0, 0, self.order])
        a[0] += lo
        a[1] += hi
        a[2] += 1
        a[3] += lo != hi
        self.order += 1

    def line(self, k, fmt, v, note=None):
        self.special.append((self.order, {"k": k, "t": fmt, "v": v, **({"note": note} if note else {})}))
        self.order += 1

    def prop(self, code, par, lo, hi):
        p = PROP.get(code)
        if not p:
            return
        raw_lo, raw_hi = lo, hi  # 확률 시전·충전 스킬은 min·max 가 범위가 아니라 (확률|충전 수, 레벨)이다
        lo, hi = min(lo, hi), max(lo, hi)
        if code in GROUPS:
            self.groups.setdefault(code, []).append((lo, hi))
        prev = None
        for j in range(1, 8):
            func, stat = p.get(f"func{j}"), p.get(f"stat{j}")
            if not func:
                continue
            func = int(func)
            if func in (1, 2, 3, 8, 4):
                if stat in NOT_SHOWN:
                    continue
                self.add(stat, lo, hi)
            elif func == 5:
                self.add("mindamage", lo, hi)
            elif func == 6:
                self.add("maxdamage", lo, hi)
            elif func == 7:  # 피해 % 증가
                self.line("ed", MOD["strModEnhancedDamage"], [[lo, hi]])
            elif func == 15:
                self.add(stat, lo, lo)
            elif func == 16:
                self.add(stat, hi, hi)
            elif func == 17:  # 캐릭터 레벨에 비례
                f = stat_fmt(stat)
                if f:
                    self.line(stat, f, [], "perlevel")
            elif func == 10:  # 스킬 계열
                t = num(par)
                cls = CLASS_ORDER[t // 3] if t // 3 < len(CLASS_ORDER) else None
                if cls:
                    f = MOD.get(CHAR[cls][f"StrSkillTab{t % 3 + 1}"])
                    if f:
                        self.line(f"tab{t}", f, [[lo, hi]])
            elif func == 21:  # 직업 기술 전체
                cls = CLASS_ORDER[num(p.get(f"val{j}"))]
                self.line(f"class{cls}", MOD[CHAR[cls]["StrAllSkills"]], [[lo, hi]])
            elif func == 36:  # 무작위 직업 기술 (지옥불 횃불)
                fmts = [MOD[CHAR[c]["StrAllSkills"]] for c in CLASS_ORDER]
                self.line("randclass", fmts[0], [[3, 3]], "anyclass")
                self.special[-1][1]["alt"] = fmts
            elif func == 22:
                sk = skill(par)
                if not sk:
                    continue
                name, cls = sk
                if stat == "item_aura":
                    f = MOD[STAT[stat]["descstrpos"]]  # 장착 시 %d 레벨 %s 오라 효과 적용
                    self.line(f"aura:{name}", f.replace("%s", name, 1), [[lo, hi]])
                elif stat == "item_nonclassskill":
                    self.line(f"oskill:{name}", f"%+d {name}", [[lo, hi]])
                else:
                    only = MOD.get(CHAR.get(CLASS_OF_CODE.get(cls, ""), {}).get("StrClassOnly", ""), "")
                    self.line(f"skill:{name}", f"%+d {name} {only}".strip(), [[lo, hi]])
            elif func == 11:  # 타격 시 몇 % 확률로 몇 레벨 스킬 시전 (min = 확률, max = 레벨)
                sk = skill(par)
                f = MOD.get(STAT.get(stat, {}).get("descstrpos", ""))
                if sk and f:
                    self.line(f"{stat}:{sk[0]}", f.replace("%s", sk[0]), [[raw_lo, raw_lo], [raw_hi, raw_hi]])
            elif func == 19:  # 충전 스킬 (min = 충전 수, max = 레벨)
                sk = skill(par)
                f = MOD.get(STAT[stat]["descstrpos"])
                if sk and f:
                    ch, lv = raw_lo, raw_hi
                    # '%d 레벨 %s (충전 %d/%d회)'
                    self.line(f"charged:{sk[0]}", f.replace("%s", sk[0]), [[lv, lv], [0, ch], [ch, ch]])
            elif func == 12:  # 무작위 스킬
                pass
            elif func == 14:
                self.line("sock", MOD.get("Socketable", "홈 있음 (%i)").replace("%i", "%d"), [[lo, hi]])
            elif func == 20:
                self.line("indestruct", MOD["ModStre9s"], [])
            elif func == 23:
                pass  # 무형: 맨 위 '무형' 표시로 따로 본다
            prev = stat
        return prev

    def lines(self):
        out = []
        used = set()
        for gname, (members, key) in GROUPS.items():
            vals = [tuple(self.acc[m][:2]) for m in members if m in self.acc]
            only = len(self.groups.get(gname, [])) == 1 and all(self.acc[m][2] == 1 for m in members if m in self.acc)
            # 게임은 넷의 최종 수치가 같으면 한 줄('모든 능력치 +10')로 보여 준다. 넷을 따로 붙인 아이템도
            # 수치가 고정이고 같으면 늘 한 줄이다 (섬습격자: 힘·민첩·활력·마력 +10 → '모든 능력치 +10')
            fixed_same = len(vals) == 4 and vals[0][0] == vals[0][1]
            if len(vals) == 4 and len(set(vals)) == 1 and (only or fixed_same):
                a = self.acc[members[0]]
                out.append((a[4], {"k": gname, "t": MOD[key], "v": [list(vals[0])]}))
                used |= set(members)
        for (mn, mx), key in RANGE_PAIRS.items():
            if mn in self.acc and mx in self.acc:
                a, b = self.acc[mn], self.acc[mx]
                out.append((a[4], {"k": f"{mn}-{mx}", "t": MOD[key], "v": [a[:2], b[:2]],
                                   **({"src": a[2] + b[2]} if a[2] + b[2] > 2 else {})}))
                used |= {mn, mx}
        for stat, a in self.acc.items():
            if stat in used:
                continue
            f = stat_fmt(stat)
            if not f:
                continue
            desc = STAT.get(stat, {}).get("descfunc")
            # 독 피해(초당 환산)·내구도 회복(100/값 초)은 화면 수치가 원본 값과 달라 대조하지 않는다
            # (독 저항·독 지속시간 감소는 보통 옵션이라 대조한다 — 'poison' 으로 시작한다고 다 빼면 안 된다)
            note = "skip" if stat in ("poisonmindam", "poisonmaxdam", "poisonlength") or desc == "11" else None
            lo, hi = a[:2]
            if desc == "5":  # '적중 시 괴물 도주': 화면 % = 원본 값 × 100 / 128 (얼굴의 공포 64 → 50%)
                lo, hi = lo * 100 // 128, hi * 100 // 128
            row = {"k": stat, "t": f, "v": [[lo, hi]] if "%" in f.replace("%%", "") else []}
            if a[2] > 1:
                row["src"] = a[2]
            if note:
                row["note"] = note
            out.append((a[4], row))
        out += self.special
        out.sort(key=lambda x: x[0])
        return [r for _, r in out]


def build(props):
    b = Builder()
    for code, par, lo, hi in props:
        b.prop(code, par, lo, hi)
    return b.lines()


def base_name(code):
    return ko_name(code)


def main():
    items = {}
    for u in tab("uniqueitems.txt"):
        if not u.get("code") or u.get("disabled") == "1" or not u.get("index"):
            continue
        props = [(u[f"prop{i}"], u.get(f"par{i}"), num(u.get(f"min{i}")), num(u.get(f"max{i}")))
                 for i in range(1, 13) if u.get(f"prop{i}")]
        ko = ko_name(u["index"])
        if not ko:
            continue
        items.setdefault(ko, []).append({"kind": "unique", "id": u["index"], "en": en_name(u["index"]), "ko": ko,
                                         "base": u["code"], "base_ko": base_name(u["code"]), "lvl": num(u.get("lvl req")),
                                         "lines": build(props)})
    for s in tab("setitems.txt"):
        if not s.get("item") or not s.get("index"):
            continue
        props = [(s[f"prop{i}"], s.get(f"par{i}"), num(s.get(f"min{i}")), num(s.get(f"max{i}")))
                 for i in range(1, 10) if s.get(f"prop{i}")]
        ko = ko_name(s["index"])
        if not ko:
            continue
        items.setdefault(ko, []).append({"kind": "set", "id": s["index"], "en": en_name(s["index"]), "ko": ko,
                                         "set": s.get("set"), "base": s["item"], "base_ko": base_name(s["item"]),
                                         "lvl": num(s.get("lvl req")), "lines": build(props)})
    for r in tab("runes.txt"):
        if r.get("complete") != "1":
            continue
        props = [(r[f"T1Code{i}"], r.get(f"T1Param{i}"), num(r.get(f"T1Min{i}")), num(r.get(f"T1Max{i}")))
                 for i in range(1, 8) if r.get(f"T1Code{i}")]
        ko = ko_name(r["Name"])
        if not ko:
            continue
        runes = [r[f"Rune{i}"] for i in range(1, 7) if r.get(f"Rune{i}")]
        items.setdefault(ko, []).append({"kind": "runeword", "id": r["Name"], "en": en_name(r["Name"]), "ko": ko,
                                         "runes": runes, "types": [r[f"itype{i}"] for i in range(1, 7) if r.get(f"itype{i}")],
                                         "lines": build(props)})
    # 베이스의 필요 능력치·내구도·한손/양손 — 이름이 일부만 읽혔을 때(폴액스 → 액스, 롱소드 → 워 소드)
    # 툴팁의 숫자로 어느 베이스인지 맞춰 본다 (2026-12-17, 2차 적대 리뷰 #5)
    bases, dup = {}, set()
    for fname in ("weapons.txt", "armor.txt"):
        for w in tab(fname):
            ko = ko_name(w["code"]) if w.get("code") else None
            if not ko:
                continue
            e = {"str": num(w.get("reqstr")), "dex": num(w.get("reqdex")), "lvl": num(w.get("levelreq")),
                 "dur": 0 if w.get("nodurability") == "1" else num(w.get("durability"))}
            if fname == "weapons.txt":
                two = w.get("2handed") == "1"
                e["h1"] = not two or w.get("1or2handed") == "1"
                e["h2"] = two or w.get("1or2handed") == "1"
            else:
                e["ac"] = [num(w.get("minac")), num(w.get("maxac"))]
            if ko in bases and bases[ko] != e:
                dup.add(ko)
            bases[ko] = e
    for ko in dup:  # 같은 한국어 이름에 값이 다른 베이스가 둘 → 숫자로 가르지 않는다
        del bases[ko]
    nvar = sum(1 for vs in items.values() for it in vs for ln in it["lines"]
               if any(lo != hi for lo, hi in ln.get("v", [])) and not ln.get("note"))
    ver = (ROOT / "build" / "gamedata").stat().st_mtime
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "source": "Diablo II Resurrected 3.4.95032 게임 원본 표",
           "items": items, "bases": bases}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    kinds = {}
    for vs in items.values():
        for it in vs:
            kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    print(f"{kinds} · 변동옵 줄 {nvar}개 · 베이스 {len(bases)}개 (이름 겹쳐 뺀 것 {len(dup)}) → {OUT} ({OUT.stat().st_size:,} 바이트)")


if __name__ == "__main__":
    main()
