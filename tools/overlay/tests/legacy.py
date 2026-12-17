"""저장 캡처(data/corpus) 테스트 공용: 예전 모드 딱지 지우기.

예전 캡처에는 예전 모드가 붙인 시세 줄('시세 …')과 '(시세확인)' 딱지가 찍혀 있다(2026-12-09 모드에서 걷어냄).
프로그램은 더 이상 이것을 따로 다루지 않으므로, 테스트에서만 판독 글에서 지우고 넘긴다.
run_corpus.py · t_resolution.py · bench_ocr.py 가 같이 쓴다 (예전엔 run_corpus 에만 있어서
해상도 흉내 테스트가 딱지 섞인 이름을 못 읽어 76/98 로 떨어져 보였다).
"""
import re

import match

TAG = re.compile(r"[(\[]?시세.{0,2}인[)\]]?")
_describe = match.Matcher.describe


def _legacy_clean(self, rows, colors, extra=(), alts=None):
    keep = [i for i, r in enumerate(rows) if not r.replace(" ", "").startswith("시세")]
    rows2 = [TAG.sub("", rows[i]) for i in keep]
    colors2 = [colors[i] for i in keep if i < len(colors)]
    alts2 = [[TAG.sub("", a) for a in alts[i]] for i in keep] if alts else None
    extra2 = [TAG.sub("", e) for e in extra if not e.replace(" ", "").startswith("시세")]
    return _describe(self, rows2, colors2, extra2, alts2)


def install():
    match.Matcher.describe = _legacy_clean


def refused(res):
    """판정 거절 글에도 읽힌 이름이 따옴표로 들어 있으므로, 거절은 이름이 들어 있어도 틀린 것으로 센다."""
    return "판정하지않았습니다" in res.replace(" ", "")


def load_state():
    """expected_state.json: 캡처마다 판정 상태 정답 (종류·이름·상태·무형·룬워드 베이스). '_' 로 시작하는 키는 설명."""
    import json
    from pathlib import Path
    doc = json.loads((Path(__file__).with_name("expected_state.json")).read_text(encoding="utf-8"))
    return {k: v for k, v in doc.items() if not k.startswith("_")}


def judge(want, state, res, last):
    """정답 판정. want: expected.json 의 글, state: expected_state.json 의 칸(없으면 None), res: 팝업 글,
    last: 그때 matcher.last (판정 결과 dict, 판정이 없으면 None). → (맞음, 틀린 까닭)
    글에 이름이 들어 있는 것만으로는 부족하다: 종류·이름·상태·무형이 정확히 같아야 맞다 (배포 검토 A7)."""
    if refused(res):
        return False, "판정 거절"
    if want.replace(" ", "") not in res.replace(" ", ""):
        return False, "글에 정답 이름 없음"
    if state is None:
        return True, ""
    if state.get("none"):
        return (last is None, "" if last is None else f"판정이 없어야 하는데 {last.get('kind')} {last.get('ko')}")
    if last is None:
        return False, "판정 결과 없음"
    for k, v in state.items():
        got = bool(last.get("eth")) if k == "eth" else last.get(k)
        if got != v:
            return False, f"{k}: 정답 {v} · 판독 {got}"
    return True, ""
