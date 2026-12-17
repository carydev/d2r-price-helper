"""저장된 캡처를 다시 분석한다(조정용).  python tools/overlay/replay.py [폴더이름 ...]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image  # noqa: E402

import app  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
# 이름을 주면 테스트 자료(data/corpus) → 실행 기록(data/captures) 순으로 찾는다. 안 주면 테스트 자료 전부.
dirs = [next((d / n for d in (app.CORPUS, app.CAPTURES) if (d / n).exists()), app.CORPUS / n) for n in sys.argv[1:]] \
    or sorted(p for p in app.CORPUS.iterdir() if p.is_dir())
for d in dirs:
    cur = d / "cursor.txt"
    if cur.exists():
        cx, cy = map(int, cur.read_text(encoding="utf-8").split())
    else:  # 예전 캡처는 ocr.txt 첫 줄에 커서가 있다
        first = (d / "ocr.txt").read_text(encoding="utf-8").split()[1]
        cx, cy = map(int, first.split(","))
    print(f"##### {d.name}")
    print(app.analyze(Image.open(d / "screen.png"), cx, cy, d))
    print()
