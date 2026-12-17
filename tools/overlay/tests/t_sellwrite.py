"""판매글 만들기 테스트: 받아 둔 거래 자료가 새것이면 카큐에서 다시 받지 않고, 담을 때와 자료가 같으면 다시 읽지도 않는다.
글 짜임도 본다: 프로그램은 값을 정하지 않는다 — 가격 칸은 비워 두고(____cp), 맨 아래 참고 칸에 최근 낙찰 내역을 그대로.
(게임·인터넷 없이, 임시 폴더에서)

예전에 실제로 만든 판매 목록(data/sell_history 에서 가장 큰 것)을 그대로 다시 담아 글을 만든다.
실제 판매 목록·바탕화면은 건드리지 않고, 시세 받기는 가짜로 바꿔 불렸는지만 센다.

사용:  python tools/overlay/tests/t_sellwrite.py
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["D2R_PRICE_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import match  # noqa: E402
import sell  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
past = sorted(sell.HISTORY.glob("*.json"), key=lambda p: p.stat().st_size)  # 가장 큰 목록(아이템이 많은 것)으로
if not past:
    print("지난 판매 목록(data/sell_history)이 없어 건너뜀")
    sys.exit(0)
items = [{k: v for k, v in it.items() if k != "table"} for it in json.loads(past[-1].read_text(encoding="utf-8"))]
tmp = Path(tempfile.mkdtemp(prefix="d2r_sellwrite_"))
sell.LIST, sell.HISTORY, sell.TIMING = tmp / "sell_list.json", tmp / "history", tmp / "timing.json"
sell.desktop = lambda: tmp
fetches, reads = [], []
real_refresh = sell.refresh


def fake_refresh(progress, quick=False):
    fetches.append(time.time())
    quicks.append(quick)
    return True, "카오스큐브 최신 거래까지 반영"


quicks = []  # 판매글을 만들며 받을 땐 짧게 받아야 한다 (사용자가 기다린다)


sell.refresh = fake_refresh
matcher = match.Matcher()
real_describe = matcher.describe


def counting_describe(*a, **k):
    reads.append(1)
    return real_describe(*a, **k)


matcher.describe = counting_describe
ok = True


def check(what, good):
    global ok
    ok &= bool(good)
    print(("  OK " if good else "  실패 ") + what)


def run(age, use):
    """시세표가 age 분 전 것일 때 use 목록으로 판매글을 만든다 → (잘 됐나, 팝업 글, 걸린 초, 만든 글, 다시 읽은 개수)."""
    sell.save(use)
    for f in tmp.glob("판매글_*.txt"):
        f.unlink()
    del reads[:]
    sell.data_age_min = lambda: age
    began = time.time()
    good, text = sell.write(matcher)
    took = time.time() - began
    posts = [p for p in tmp.glob("판매글_*.txt") if not p.stem.endswith("_참고")]
    refs = list(tmp.glob("판매글_*_참고.txt"))
    main = posts[0].read_text(encoding="utf-8") if posts else ""
    if refs:  # 판매글 + 옆의 참고 파일 (붙여 넣을 글에는 참고가 없어야 한다)
        last_ref.update(main=main, ref=refs[0].read_text(encoding="utf-8"), n=len(posts))
    return good, text, took, main + "\n" + (refs[0].read_text(encoding="utf-8") if refs else ""), len(reads)


last_ref = {}


print(f"판매 목록 {len(items)}개 ({past[-1].name})")

print("1) 시세표가 12분 전 것 → 카큐에서 다시 받지 않는다 (옛 목록이라 값은 다시 매긴다)")
sell.data_age_min = lambda: 12
check("will_fetch() 가 False", sell.will_fetch() is False)
good, text, slow, post1, n = run(12, items)
check("시세 받기를 부르지 않았다", not fetches)
check(f"아이템을 모두 다시 읽어 값을 매겼다 ({n}개, {slow:.1f}초)", n == len(items))
check("글이 만들어졌다 (제목·본문·최근 낙찰 내역)", "[제목]" in post1 and "[본문]" in post1 and "최근 낙찰 내역" in post1)
check("본문에 프로그램이 정한 값이 없다 (가격 칸은 모두 ____cp)",
      all(l.endswith("→ ____cp") for l in post1.split("[본문]")[1].split("────")[0].splitlines() if l.startswith("· ")))
check("'시세보다 싸게' 같은 사실이 아닐 수 있는 말이 없다", "시세보다" not in post1)
check("몇 분 전 시세로 썼는지 글과 팝업에 적었다", "12분 전에 받은 시세로 작성" in post1 and "12분 전에 받은 시세로 작성" in text)
check("잘 된 것으로 알린다 · 판매 목록을 비웠다", good and sell.load() == [])
check("다음 번 예상 시간은 바꾸지 않았다 (받고 쓴 경우만 기억)", not sell.TIMING.exists())
check("판매글 파일에는 [제목]·[본문]만, 최근 낙찰 내역은 옆의 _참고.txt 로 (T21)",
      last_ref.get("n") == 1 and "최근 낙찰 내역" not in last_ref["main"] and "────" not in last_ref["main"]
      and "최근 낙찰 내역" in last_ref["ref"] and "12분 전에 받은 시세로 작성" in last_ref["ref"]
      and "_참고.txt" in text)

print("2) 담을 때와 거래 자료가 그대로 → 다시 읽지 않고 바로 쓴다")
priced = json.loads(sorted(sell.HISTORY.glob("*.json"))[-1].read_text(encoding="utf-8"))  # 방금 매긴 값
stamp = list(matcher.mtime)
now = [{**it, "table": stamp} for it in priced]
good, text, fast, post2, n = run(12, now)
check(f"다시 읽은 아이템이 없다 · 바로 끝났다 ({fast:.2f}초)", n == 0 and fast < 2)
check("글은 다시 읽었을 때와 글자 하나 다르지 않다", post2 == post1)
check("팝업에 '0초 걸림'이 아니라 '바로 만들었습니다'라고 나온다", "바로 만들었습니다" in text and "0초" not in text)
check("저장했다 읽어도 시세표 표식이 그대로다 (목록 파일을 거쳐도 같다고 본다)",
      json.loads(json.dumps(now, ensure_ascii=False))[0]["table"] == stamp)

print("3) 그 뒤 시세표가 바뀐 아이템만 다시 매긴다")
mixed = [{**it, "table": [0, 0, 0, 0, 0] if i < 3 else stamp} for i, it in enumerate(priced)]
good, text, took, post3, n = run(12, mixed)
check(f"시세표가 바뀐 3개만 다시 읽었다 ({n}개)", n == 3)
check("글은 같다", post3 == post1)

print("4) 시세표가 방금 것 → '방금 받은 시세'")
good, text, took, post, n = run(0.2, now)
check("방금 받은 시세로 썼다고 적었다 · 받기는 부르지 않았다", "방금 받은 시세로 작성" in post and not fetches)

print("5) 시세표가 90분 전 것 → 먼저 받고 쓴다")
sell.data_age_min = lambda: 90
check("will_fetch() 가 True", sell.will_fetch() is True)
good, text, took, post, n = run(90, now)
check("시세 받기를 한 번 불렀다", len(fetches) == 1)
check("판매글을 만들며 받을 땐 짧게 받는다 (quick)", quicks[-1:] == [True])
check("최신 거래까지 반영했다고 적었다", "카오스큐브 최신 거래까지 반영" in post and good)
check("걸린 시간을 다음 번 예상 시간으로 기억했다", sell.TIMING.exists() and sell.eta() >= 30)

print("6) 시세표가 낡았는데 지금 받는 중 → 기다리지 않고 가진 것으로 쓴다")
sell.refresh = real_refresh
sell._refreshing.acquire()
try:
    check("will_fetch() 가 False (받는 중)", sell.will_fetch() is False)
    before = sell.TIMING.read_text(encoding="utf-8")
    good, text, took, post, n = run(90, now)
    check(f"바로 끝났다 ({took:.2f}초) · 주의 색으로 알린다", took < 2 and good is False)
    check("받는 중이라 가진 데이터로 썼다고 적었다", "지금 시세를 받는 중이라 가지고 있는 데이터로 작성" in post)
    check("예상 시간은 그대로다", sell.TIMING.read_text(encoding="utf-8") == before)
finally:
    sell._refreshing.release()

print("1-1) 만드는 동안 새로 담은 것은 목록에 남긴다 (2차 리뷰 실행 #9)")
late = {**items[0], "added": "2099-01-01 00:00:00", "title": "만드는 중에 담은 것"}
real_compose = sell.compose


def compose_and_add(use):  # 글을 짜는 사이에 사용자가 하나 더 담은 것처럼
    sell.save(sell.load() + [late])
    return real_compose(use)


sell.compose = compose_and_add
good, text, _, _, _ = run(12, items[:2])
sell.compose = real_compose
check("이번 글에 넣은 것만 빼고, 그 사이 담은 것은 남긴다",
      [x["title"] for x in sell.load()] == ["만드는 중에 담은 것"] and "1개는 판매 목록에 남김" in text)
sell.save([])

print("7) 안내 글")
quick, wait = sell.started(39, 5, False), sell.started(39, 111, True)
check("바로 쓸 때: '몇 초면 됩니다', 카큐에서 받는다는 말이 없다", "몇 초면 됩니다" in quick and "카오스큐브" not in quick)
check("받고 쓸 때: 예상 시간(2분)과 카큐에서 받는다는 말이 있다", "약 2분 걸립니다" in wait and "카오스큐브" in wait)
check("두 안내 모두 팝업 줄 수가 같다 (5줄)", quick.count("\n") == wait.count("\n") == 4)

print("8) 글 짜임: 가격 칸은 비워 두고, 참고 칸에 분류와 최근 낙찰 내역을 그대로")


def item(title, cat, rows=(), opts=()):
    return {"title": title, "short": title, "kind": "", "opts": list(opts), "cat": cat, "rows": [list(r) for r in rows]}


ROWS = [("2026-12-08T21:55", 5000, "20/18/10 애니", 1), ("2026-12-08T21:39", 5700, "20/20/6 애니꽁", 1)]
sample = [item("굴 룬", "rich_good", [("2026-12-08T20:01", 3000, "굴룬", 1)]),
          item("어나이얼러스", "rich_bad", ROWS, ["올스탯16", "12올레"]),
          item("어나이얼러스", "rich_bad", ROWS, ["올스탯16", "12올레"]),
          item("노에테 3솟 러셋 아머 225방", "hold")]
title, body, merged = sell.compose(sample)
rows = body.split("\n")
check("제목: 이름이 한 번씩 · [개별]", title == "[개별] 굴 룬 어나이얼러스 노에테 3솟 러셋 아머 225방 팝니다")
check("같은 이름·옵션은 한 줄로 묶어 x2", "· 어나이얼러스 (올스탯16 / 12올레) x2 (개당) → ____cp" in rows)
check("값 줄은 모두 ____cp (프로그램이 값을 정하지 않음)",
      all(r.endswith("→ ____cp") for r in rows if r.startswith("· ")) and len([r for r in rows if r.startswith("· ")]) == 3)
check("'일괄' 값이 없다", "일괄" not in body)
check("본문은 '무엇 → 얼마' 줄만 (쪽지·깎아드려요 같은 말 없음)", all(r.startswith("· ") for r in rows) and "쪽지" not in body and "깎" not in body)
ref = "\n".join(sell.reference(merged, {"data_to": "2026-12-09T09:01:00+09:00"}))
check("참고 칸: 분류 낱말", "- 굴 룬: 비싸고 잘 팔림" in ref and "- 노에테 3솟 러셋 아머 225방: 판단 보류" in ref)
check("참고 칸: 날짜 · 낙찰가 · 글 제목 그대로", "12/08 21:55 · 5천 CP · 20/18/10 애니" in ref)
check("참고 칸: 기록이 없으면 그렇다고", "최근 30일 낙찰 기록 없음" in ref)
check("참고 칸: 자료 출처(래더 소프트코어)와 시각", "래더 소프트코어" in ref and "12/09 09:01까지" in ref)
sell.save([])
matcher.last = None
added, text = sell.add({"texts": ["워트의 의족"], "colors": [None], "extra": [], "alts": [[]], "box": None},
                       "아이템 이름을 읽지 못했습니다.", matcher)
check("판정을 못 한 아이템은 담지 않는다", added is False and "담지 못했습니다" in text and sell.load() == [])
res = matcher.describe(["굴 룬", "삽입 가능", "(25) 굴 룬"], [(255, 165, 0), (150, 150, 150), (150, 150, 150)], [], [[], [], []])
added, text = sell.add({"texts": ["굴 룬", "삽입 가능", "(25) 굴 룬"], "colors": [None] * 3, "extra": [], "alts": [[]] * 3,
                        "box": None}, res, matcher)
check("담을 때 팝업: 분류와 '가격은 판매글에서 직접'", added is True and "가격은 판매글에서 직접" in text
      and re.search(r"(싸고|비싸고) 잘 (안 )?팔림|판단 보류", text))
check("담긴 항목에 최근 낙찰 내역이 들어 있다", bool(sell.load()[0].get("rows")))
sell.save([])

shutil.rmtree(tmp, ignore_errors=True)
print("9) 바탕화면 쓰기가 막힌 PC → 자료 폴더에 쓰고 그 위치를 알린다")
tmp9 = Path(tempfile.mkdtemp(prefix="d2r_sellwrite9_"))
blocked = tmp9 / "막힘.txt"
blocked.write_text("파일이라 그 아래에 쓸 수 없다", encoding="utf-8")
real_desktop, real_data = sell.desktop, sell.apppaths.DATA
sell.desktop = lambda: blocked  # 파일 아래 경로 → 쓰기에서 OSError
sell.apppaths.DATA = tmp9 / "data"
sell.save(items)
sell.data_age_min = lambda: 12
good9, text9 = sell.write(matcher)
saved = [q for q in (tmp9 / "data" / "판매글").glob("판매글_*.txt") if not q.stem.endswith("_참고")]
check("자료 폴더(data/판매글)에 판매글이 생겼다", good9 and len(saved) == 1)
check("팝업이 바탕화면이 아니라 그 폴더를 알려 준다", "바탕화면" not in text9.splitlines()[1] and "판매글" in text9.splitlines()[1])
sell.desktop, sell.apppaths.DATA = real_desktop, real_data

print(f"걸린 시간 ({len(items)}개): 다시 읽을 때 {slow:.1f}초 · 거래 자료가 그대로일 때 {fast:.2f}초")
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
