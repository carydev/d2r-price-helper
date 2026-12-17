"""시세 갱신 테스트 (인터넷·실제 자료 없이, 임시 폴더에서)

- 새로 받은 거래가 없고 거래 자료가 최근 것이면 계산을 건너뛰고 '방금 확인함'만 남긴다 (1차 리뷰 S8)
- 새 거래가 있거나, 자료가 오래됐거나(3시간), 형식이 다르면 계산한다
- 기간 자르기는 한국 시간으로 (PC 시간대가 달라도 같은 글자, 1차 리뷰 T1)

사용:  python tools/overlay/tests/t_refresh.py      (틀리면 종료 코드 1)
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["D2R_PRICE_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import apppaths  # noqa: E402
import history as H  # noqa: E402
import sell  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
ok = True


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("  OK " if cond else "  X  ") + what)


tmp = Path(tempfile.mkdtemp(prefix="d2r_refresh_"))
real_data, real_cmd = apppaths.DATA, apppaths.tool_cmd
apppaths.DATA = tmp
calls = []


def fake_cmd(name, *args):
    """수집은 '완료: 신규 N, 갱신 M' 만 찍고, 계산은 불렸다는 표시만 남기는 가짜 도구."""
    calls.append(name)
    if name == "collect":
        return [sys.executable, "-c", f"print('완료: 신규 {NEW[0]}, 갱신 {NEW[1]}, DB 총 1건')"]
    return [sys.executable, "-c", "pass"]


apppaths.tool_cmd = fake_cmd
hist = tmp / "history.json"


def write_hist(hours_ago, fmt=H.FORMAT):
    made = time.time() - hours_ago * 3600
    hist.write_text(json.dumps({"format": fmt, "generated": time.strftime("%Y-%m-%d %H:%M", time.localtime(made))}),
                    encoding="utf-8")
    os.utime(hist, (made, made))


try:
    for what, new, hours, fmt, want in (
            ("새 거래 0건 · 1시간 전 자료 → 계산을 건너뛴다", (0, 0), 1, H.FORMAT, ["collect"]),
            ("바뀐 글이 있으면 계산한다", (0, 3), 1, H.FORMAT, ["collect", "history"]),
            ("새 글이 있으면 계산한다", (2, 0), 1, H.FORMAT, ["collect", "history"]),
            ("새 거래가 없어도 4시간 지난 자료면 계산한다 (기간이 저절로 바뀜)", (0, 0), 4, H.FORMAT, ["collect", "history"]),
            ("새 거래가 없어도 형식이 다르면 계산한다", (0, 0), 1, H.FORMAT - 1, ["collect", "history"])):
        NEW = new
        write_hist(hours, fmt)
        del calls[:]
        before = hist.stat().st_mtime
        good, note = sell.refresh(lambda m: None)
        check(f"{what}: {calls}", good and calls == want)
        if want == ["collect"]:
            check("건너뛰어도 '방금 확인함'으로 남긴다 (1분마다 다시 받지 않게)",
                  hist.stat().st_mtime > before + 1000 and sell.data_age_min() < 1)

    # 한국 시간 자르기
    ts = 1_800_000_000  # 2027-01-15 08:00 UTC = 17:00 한국
    check(f"한국 시간 글자: {apppaths.kst_stamp(ts)}", apppaths.kst_stamp(ts) == "2027-01-15T17:00:00")
    check("PC 시간대와 상관없다 (UTC 시각에 9시간을 더한 글자)",
          apppaths.kst_stamp(ts, "%H") == time.strftime("%H", time.gmtime(ts + 9 * 3600)))
finally:
    apppaths.DATA, apppaths.tool_cmd = real_data, real_cmd
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
print("통과" if ok else "실패")
sys.exit(0 if ok else 1)
