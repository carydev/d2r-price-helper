"""다른 해상도 흉내: 저장 화면(2560x1440)을 줄이거나 늘려서 판독하고 정답표(expected.json + expected_state.json)와 비교한다.

사용:  python tools/overlay/tests/t_resolution.py <배율>
       0.75 = 1920x1080 · 1.5 = 3840x2160 · 0.5 = 1280x720 · 1 = 그대로(기준값, 98/98 이어야 한다)

게임이 그 해상도로 그린 화면이 아니라 그림 크기만 바꾼 것이다. 줄인 글자는 실제보다 조금 흐리므로
결과는 '대략 이 정도'로만 본다. 진짜 확인은 그 해상도의 게임 화면으로 한다(TC.md ENV-01).
저장 자료는 바꾸지 않는다(기록을 남기지 않게 out=None). 정답과 다른 것이 있어도 종료 코드는 0 (참고용 테스트).
"""
import json
import os
import sys
import time
from pathlib import Path

os.environ["D2R_PRICE_TEST"] = "1"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from PIL import Image  # noqa: E402

import app  # noqa: E402
import legacy  # noqa: E402

legacy.install()  # 예전 모드 딱지('(시세확인)')는 테스트에서만 지운다 (run_corpus 와 같게)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
scale = float(sys.argv[1]) if len(sys.argv) > 1 else 0.75
expect = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
states = legacy.load_state()
ok = n = 0
kinds = {"못 찾음": 0, "이름 못 읽음": 0, "다른 결과": 0}
began = time.time()
for d in sorted(p for p in app.CORPUS.iterdir() if p.is_dir()):
    want = expect.get(d.name)
    if want is None or not (d / "screen.png").exists():
        continue
    if (d / "cursor.txt").exists():
        cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
    else:  # 예전 캡처는 ocr.txt 첫 줄에 커서가 있다
        cx, cy = map(int, (d / "ocr.txt").read_text(encoding="utf-8").split()[1].split(","))
    img = Image.open(d / "screen.png").convert("RGB")
    if scale != 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    app.matcher().last = None  # 툴팁을 못 찾으면 판정을 안 하므로, 앞 캡처의 결과가 남지 않게
    try:
        res = app.analyze(img, round(cx * scale), round(cy * scale), None)
    except Exception as ex:  # 판독 중 오류도 실패로 센다
        res = f"오류: {ex!r}"
    n += 1
    good, why = legacy.judge(want, states.get(d.name), res, app.matcher().last)
    ok += good
    if not good:
        kind = ("못 찾음" if res.startswith(app.NOT_FOUND) else
                "이름 못 읽음" if res.startswith("아이템 이름을") else "다른 결과")
        kinds[kind] += 1
        print(f"X {d.name} [{kind}] want[{want}] {why} · got[{' / '.join(res.splitlines()[:2])}]", flush=True)
print(f"배율 {scale:g} ({round(2560 * scale)}x{round(1440 * scale)}): {ok}/{n} 통과 · 실패 내역 {kinds} · "
      f"{time.time() - began:.0f}초", flush=True)
