"""판독 회귀 테스트: 저장된 캡처(data/corpus)를 전부 다시 판독해 정답표(expected.json)와 비교한다.

사용:  python tools/overlay/tests/run_corpus.py          틀린 것과 합계만
       python tools/overlay/tests/run_corpus.py --all    정답표가 없는 캡처의 판독 결과도 한 줄씩 (고치기 전후 비교용)

정답표: {"캡처 폴더 이름": "결과 글에 들어 있어야 하는 말"} — 띄어쓰기는 무시하고 비교한다.
상태 정답표(expected_state.json): 같은 캡처의 종류·이름·상태(감정·에테·4솟…)·무형 — 판정 결과(matcher.last)와 정확히 비교한다.
끝나면 맞은 수/정답표 수를 찍고, 틀린 것이 있으면 종료 코드 1.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from PIL import Image  # noqa: E402

import app  # noqa: E402
import legacy  # noqa: E402

legacy.install()  # 예전 모드 딱지('(시세확인)')는 테스트에서만 지운다

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
expect = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
states = legacy.load_state()
show_all = "--all" in sys.argv
ok = n = 0
for d in sorted(p for p in app.CORPUS.iterdir() if p.is_dir()):
    if not (d / "screen.png").exists():
        continue
    if (d / "cursor.txt").exists():
        cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
    else:  # 예전 캡처는 ocr.txt 첫 줄에 커서가 있다
        cx, cy = map(int, (d / "ocr.txt").read_text(encoding="utf-8").split()[1].split(","))
    app.matcher().last = None  # 툴팁을 못 찾으면 판정을 안 하므로, 앞 캡처의 결과가 남지 않게
    res = app.analyze(Image.open(d / "screen.png"), cx, cy, d)
    want = expect.get(d.name)
    if want is None:
        if show_all:
            print(f"? {d.name} got[{res.splitlines()[0]}]", flush=True)
        continue
    n += 1
    good, why = legacy.judge(want, states.get(d.name), res, app.matcher().last)
    ok += good
    if not good:
        print(f"X {d.name} want[{want}] {why} · got[{' / '.join(res.splitlines()[:3])}]", flush=True)
    elif "--rolls" in sys.argv and "옵션 대조" in res:
        print(f"  {d.name} " + " | ".join(l.strip() for l in res.splitlines() if "범위" in l or "→ 변동옵" in l), flush=True)
print(f"{ok}/{n}")
sys.exit(0 if ok == n else 1)
