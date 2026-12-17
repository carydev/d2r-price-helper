"""저장 캡처의 판정 입력 묶음(dump)을 지금 코드의 describe() 에 다시 넣어 결과를 적고, 이전 결과와 바뀐 것만 보여 준다.

판정 입력 묶음은 개인 화면에서 나온 것이라 공개하지 않는 data/ 아래에 둔다 (예: data/review_1213/fable/dump_1217.json).
변형(2026-12-13 적대 리뷰 방식): 이름 줄을 일부러 망가뜨려, 틀린 아이템으로 확정하는 대신 거절·추정 표시를 하는지 본다.
  normal    그대로
  dropexact 이름을 정확히 읽은 판독만 빼고 오독은 남긴다
  blank     이름 줄을 통째로 못 읽었다
  firstoff  이름 줄의 모든 판독이 첫 한글 한 자를 놓쳤다
  cut       (유니크·세트·룬워드) 이름 줄이 줄 목록에서 아예 빠졌다

사용: python tools/overlay/tests/replay_dump.py <dump.json> --save <결과.json> [--modes normal,dropexact,blank,firstoff]
      python tools/overlay/tests/replay_dump.py <dump.json> --diff <이전 결과.json> [--modes ...]
"""
import copy
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "overlay" / "tests"))
sys.path.insert(0, str(ROOT / "tools" / "overlay"))
sys.path.insert(0, str(ROOT / "tools"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import apppaths  # noqa: E402

apppaths.log = lambda m: None
import legacy  # noqa: E402
import match  # noqa: E402

legacy.install()
NH = match.NOT_HANGUL


def summary(m, res):
    last = m.last or {}
    first = res.splitlines()[0] if res else ""
    refused = legacy.refused(res) or res.startswith("아이템 이름을") or not last
    return {"first": first[:90], "refused": bool(refused), "kind": last.get("kind"), "ko": last.get("ko"),
            "variant": last.get("variant"), "eth": last.get("eth"), "guess": "추정" in first,
            "mine": [r[:2] for r in (last.get("mine") or [])][:8] if isinstance(last.get("mine"), list) else None}


def variant(c, truth, mode):
    rows, alts, colors = list(c["rows"]), copy.deepcopy(c["alts"]), list(c["colors"])
    hit = False
    has = lambda t: truth in NH.sub("", t)  # noqa: E731
    if mode == "cut":  # 이름 줄이 툴팁 줄 목록에서 아예 빠졌다 (줄 찾기가 놓침)
        keep = [j for j in range(len(rows)) if not (j < 6 and (has(rows[j]) or any(has(a) for a in alts[j])))]
        if len(keep) == len(rows):
            return None
        return [rows[j] for j in keep], [alts[j] for j in keep], [colors[j] for j in keep if j < len(colors)]
    for j in range(min(6, len(rows))):
        if not (has(rows[j]) or any(has(a) for a in alts[j])):
            continue
        hit = True
        if mode == "dropexact":
            keep = [a for a in alts[j] if not has(a)]
            if has(rows[j]):
                rows[j] = keep[0] if keep else ""
                keep = keep[1:]
            alts[j] = keep
        elif mode == "blank":
            rows[j], alts[j] = "", []
        elif mode == "firstoff":
            cut = lambda t: re.sub(r"[가-힣]", "", t, count=1)  # noqa: E731
            rows[j], alts[j] = cut(rows[j]), [cut(a) for a in alts[j]]
    return (rows, alts, colors) if hit else None


def run(dump, modes):
    m = match.Matcher()
    out = {}
    for name, e in dump.items():
        if not e.get("calls"):
            continue
        c = e["calls"][-1]
        for mode in modes:
            if mode == "normal":
                rows, alts, colors = c["rows"], c["alts"], c["colors"]
            else:
                base = (out.get(f"normal|{name}") or {})
                truth = NH.sub("", base.get("ko") or "")
                if base.get("refused") or len(truth) < 2:
                    continue
                if mode == "cut" and base.get("kind") not in ("유니크", "세트", "룬워드"):
                    continue
                got = variant(c, truth, mode)
                if not got:
                    continue
                rows, alts, colors = got
            m.last = None
            res = m.describe(rows, colors, c["extra"], alts)
            out[f"{mode}|{name}"] = summary(m, res)
    return out


def report(cur, modes):
    for mode in modes:
        if mode == "normal":
            continue
        cnt = Counter()
        for k, v in cur.items():
            if not k.startswith(mode + "|"):
                continue
            base = cur.get("normal|" + k.split("|", 1)[1])
            if v["refused"]:
                cnt["거절"] += 1
            elif base and v["ko"] == base["ko"] and v["kind"] == base["kind"]:
                cnt["그대로 맞음" + (" (추정 표시)" if v["guess"] else "")] += 1
            else:
                cnt["다른 아이템으로 확정" + (" (추정 표시)" if v["guess"] else "")] += 1
        print(f"[{mode}] {dict(cnt)}")


def main():
    args = sys.argv[1:]
    dump = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    modes = (args[args.index("--modes") + 1] if "--modes" in args else "normal,dropexact,blank,firstoff,cut").split(",")
    if "normal" not in modes:
        modes = ["normal"] + modes
    cur = run(dump, modes)
    report(cur, modes)
    if "--save" in args:
        Path(args[args.index("--save") + 1]).write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    if "--diff" in args:
        old = json.loads(Path(args[args.index("--diff") + 1]).read_text(encoding="utf-8"))
        changed = [k for k in sorted(set(cur) | set(old)) if cur.get(k) != old.get(k)]
        print(f"바뀐 것 {len(changed)}개")
        for k in changed:
            a, b = old.get(k) or {}, cur.get(k) or {}
            print(f"  {k}\n     전: {a.get('first')} | {a.get('kind')} {a.get('ko')} {a.get('variant')}"
                  f"\n     후: {b.get('first')} | {b.get('kind')} {b.get('ko')} {b.get('variant')}")


if __name__ == "__main__":
    main()
