"""게임 원본(모드 없는 상태)의 문자열 파일을 설치 폴더에서 꺼낸다. 개발용 — 배포물에는 들어가지 않는다.

게임 데이터는 묶음 파일(data.NNN) 안에 조각(BLTE)으로 압축돼 있다. 색인을 풀지 않고, 묶음 파일을 통째로 훑어
'한국어(koKR)가 든 JSON 문자열 파일'만 골라낸다. 결과: build/vanilla-strings/<묶음>_<위치>.json

사용:  python tools/dev/extract_vanilla_strings.py ["게임 폴더"]
      게임 폴더를 안 주면 환경 변수 D2R_GAME_DIR → tools/dev/paths.local.json 의 "game_dir" 순서로 찾는다
      (paths.local.json 은 이 PC 전용 경로를 적는 곳 — 공개 저장소에 넣지 않는다).
"""
import json
import mmap
import os
import struct
import sys
import time
import zlib
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")


def local_path(key):
    try:
        return json.loads(Path(__file__).with_name("paths.local.json").read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


_game = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("D2R_GAME_DIR") or local_path("game_dir")
if not _game:
    sys.exit("게임 폴더를 알려 주세요: python tools/dev/extract_vanilla_strings.py \"…/Diablo II Resurrected\"")
GAME = Path(_game)
OUT = Path(__file__).resolve().parents[2] / "build" / "vanilla-strings"
OUT.mkdir(parents=True, exist_ok=True)


def chunks(mm, p, n):
    """p 에서 시작하는 BLTE 조각 목록 [(위치, 압축 크기)] 또는 None."""
    if p + 12 > n:
        return None
    hs = struct.unpack_from(">I", mm, p + 4)[0]
    if hs == 0:  # 조각 하나짜리: 크기는 바로 앞 30바이트 머리에 있다
        if p < 30:
            return None
        total = struct.unpack_from("<I", mm, p - 14)[0]
        if not 38 < total < 1 << 30 or p - 30 + total > n:
            return None
        return [(p + 8, total - 38)]
    if hs > 1 << 22 or mm[p + 8] != 0x0F:
        return None
    cnt = int.from_bytes(mm[p + 9:p + 12], "big")
    if cnt == 0 or 12 + cnt * 24 != hs or p + hs > n:
        return None
    out, off = [], p + hs
    for i in range(cnt):
        cs = struct.unpack_from(">I", mm, p + 12 + i * 24)[0]
        out.append((off, cs))
        off += cs
    return out if off <= n else None


def decode(mm, off, cs, limit=None):
    mode = mm[off:off + 1]
    if mode == b"N":
        return mm[off + 1:off + cs] if limit is None else mm[off + 1:off + 1 + limit]
    if mode == b"Z":
        d = zlib.decompressobj()
        if limit is None:
            return d.decompress(mm[off + 1:off + cs])
        return d.decompress(mm[off + 1:off + 1 + min(cs - 1, 4096)], limit)
    return None


t0, saved = time.time(), 0
for f in sorted((GAME / "Data" / "data").glob("data.*")):
    if not f.suffix[1:].isdigit():
        continue
    with open(f, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        n, p, hits = len(mm), 0, 0
        while True:
            p = mm.find(b"BLTE", p)
            if p < 0:
                break
            cs = chunks(mm, p, n)
            p += 4
            if not cs:
                continue
            try:
                head = decode(mm, cs[0][0], cs[0][1], 96)
            except zlib.error:
                continue
            if not head:
                continue
            head = head.lstrip(b"\xef\xbb\xbf").lstrip()
            if not (head.startswith(b"[") and b'"id"' in head):
                continue
            try:
                data = b"".join(decode(mm, o, c) or b"" for o, c in cs)
            except zlib.error:
                continue
            if b'"koKR"' not in data:
                continue
            (OUT / f"{f.name}_{p - 4}.json").write_bytes(data)
            hits += 1
            saved += 1
    print(f"{f.name} {n / 1e6:.0f}MB → {hits}개 ({time.time() - t0:.0f}초)", flush=True)
print(f"끝: {saved}개 저장 → {OUT}")
