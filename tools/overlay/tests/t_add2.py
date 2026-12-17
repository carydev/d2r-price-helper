import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")
from PIL import Image
import app, sell
tmp = Path(tempfile.mkdtemp())
sell.LIST = tmp / "sell_list.json"
out = tmp / "cap"; out.mkdir()
C = app.CAPTURES
for n in ("20261128-223039", "20261128-223120", "20261128-223153", "20261128-223105", "20261128-223107", "20261128-223109"):
    cx, cy = map(int, (C / n / "cursor.txt").read_text(encoding="utf-8").split())
    app.analyze.last = None
    res = app.analyze(Image.open(C / n / "screen.png"), cx, cy, out)
    ok, text = sell.add(app.analyze.last, res, app.matcher()) if app.analyze.last else (False, sell.fail(res.split("\n")[0]))
    print(f"##### {n} box={app.analyze.last and app.analyze.last.get('box')} ok={ok}\n{text}\n")
