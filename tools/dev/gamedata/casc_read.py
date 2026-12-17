"""D2R 설치 폴더의 원본 자료 저장소(CASC)에서 파일 목록을 보고 꺼낸다. 읽기만 한다 (게임 파일은 바꾸지 않는다).

사용: casc_read.py <게임 폴더> list <경로에 들어갈 글자> [...]
      casc_read.py <게임 폴더> extract <꺼낼 폴더> <경로에 들어갈 글자> [...]
경로 비교는 소문자로 한다. 글자 앞에 '='를 붙이면 경로 끝이 그 글자와 같은 것만 고른다.
"""
import os
import struct
import sys
import zlib
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class Casc:
    def __init__(self, game):
        self.game = Path(game)
        self.data_dir = self.game / "Data" / "data"
        rows = [line.rstrip("\n").split("|") for line in open(self.game / ".build.info", encoding="utf-8")]
        head = [h.split("!")[0] for h in rows[0]]
        row = next(d for d in (dict(zip(head, r)) for r in rows[1:]) if d.get("Active") == "1")
        key = row["Build Key"]
        self.version = row.get("Version")
        self.cfg = {}
        for line in open(self.game / "Data" / "config" / key[:2] / key[2:4] / key, encoding="utf-8"):
            if " = " in line:
                k, v = line.strip().split(" = ", 1)
                self.cfg[k] = v.split()
        self.vfs_keys = {bytes.fromhex(v[1])[:9] for k, v in self.cfg.items()
                         if k.startswith("vfs-") and not k.endswith("-size") and len(v) == 2}
        self.index = {}
        newest = {}
        for name in os.listdir(self.data_dir):
            if name.endswith(".idx"):
                bucket, ver = name[:2], int(name[2:10], 16)
                if bucket not in newest or ver > newest[bucket][0]:
                    newest[bucket] = (ver, name)
        for _, name in newest.values():
            self._load_idx(self.data_dir / name)
        self.handles = {}

    def _load_idx(self, path):
        d = path.read_bytes()
        hsize = struct.unpack_from("<I", d, 0)[0]
        _ver, _bucket, _extra, size_len, off_len, key_len, off_bits = struct.unpack_from("<HBBBBBB", d, 8)
        p = (8 + hsize + 15) & ~15
        esize = struct.unpack_from("<I", d, p)[0]
        p += 8
        rec = key_len + off_len + size_len
        for i in range(esize // rec):
            q = p + i * rec
            key = d[q:q + key_len]
            packed = int.from_bytes(d[q + key_len:q + key_len + off_len], "big")
            size = int.from_bytes(d[q + key_len + off_len:q + rec], "little")
            self.index.setdefault(key, []).append((packed >> off_bits, packed & ((1 << off_bits) - 1), size))

    def read_raw(self, ekey):
        ekey = ekey[:9]
        for arch, off, size in self.index.get(ekey, []):
            fh = self.handles.get(arch)
            if fh is None:
                fh = self.handles[arch] = open(self.data_dir / f"data.{arch:03d}", "rb")
            fh.seek(off)
            blob = fh.read(size)
            if blob[:16][::-1][:9] == ekey:
                return blob[30:]
        raise KeyError(ekey.hex())

    def read(self, ekey):
        d = self.read_raw(ekey)
        if d[:4] != b"BLTE":
            raise ValueError("BLTE 아님")
        hsize = struct.unpack_from(">I", d, 4)[0]
        if hsize == 0:
            chunks = [(8, len(d) - 8)]
        else:
            count = int.from_bytes(d[9:12], "big")
            chunks, p = [], hsize
            for i in range(count):
                csize = struct.unpack_from(">I", d, 12 + i * 24)[0]
                chunks.append((p, csize))
                p += csize
        out = []
        for p, csize in chunks:
            mode, body = d[p:p + 1], d[p + 1:p + csize]
            if mode == b"N":
                out.append(body)
            elif mode == b"Z":
                out.append(zlib.decompress(body))
            else:
                raise ValueError(f"풀 수 없는 조각 방식 {mode!r}")
        return b"".join(out)

    def tree(self):
        files = {}
        self._tvfs(self.read(bytes.fromhex(self.cfg["vfs-root"][1])), "", files)
        return files

    def _tvfs(self, d, prefix, files):
        if d[:4] != b"TVFS":
            raise ValueError("TVFS 아님")
        ekey_size = d[6]
        _flags, path_off, path_size, vfs_off, _vfs_size, cft_off, cft_size = struct.unpack_from(">7I", d, 8)
        cft_w = 4 if cft_size > 0xFFFFFF else 3 if cft_size > 0xFFFF else 2 if cft_size > 0xFF else 1

        def walk(p, end, base):
            cur = base
            while p < end:
                pre = post = False
                name = ""
                if d[p] == 0:
                    pre = True
                    p += 1
                if p < end and d[p] != 0xFF:
                    n = d[p]
                    name = d[p + 1:p + 1 + n].decode("utf-8", "replace")
                    p += 1 + n
                if p < end and d[p] == 0:
                    post = True
                    p += 1
                value = None
                if p < end:
                    if d[p] == 0xFF:
                        value = struct.unpack_from(">I", d, p + 1)[0]
                        p += 5
                    else:
                        post = True
                cur += ("/" if pre else "") + name + ("/" if post else "")
                if value is None:
                    continue
                if value & 0x80000000:
                    dir_end = p + (value & 0x7FFFFFFF) - 4
                    walk(p, dir_end, cur)
                    p = dir_end
                else:
                    q = vfs_off + value
                    count = d[q]
                    q += 1
                    spans = []
                    for _ in range(count):
                        c_off, c_size = struct.unpack_from(">II", d, q)
                        cft = int.from_bytes(d[q + 8:q + 8 + cft_w], "big")
                        q += 8 + cft_w
                        e = cft_off + cft
                        spans.append((d[e:e + ekey_size], c_off, c_size))
                    if count == 1 and spans[0][0][:9] in self.vfs_keys:
                        self._tvfs(self.read(spans[0][0]), cur + ":", files)
                    else:
                        files[cur] = spans
                cur = base

        walk(path_off, path_off + path_size, prefix)

    def content(self, spans):
        return b"".join(self.read(ekey)[:size] for ekey, _off, size in spans)


def match(path, pats):
    low = path.lower()
    for pat in pats:
        if pat.startswith("="):
            if low.endswith(pat[1:].lower()):
                return True
        elif pat.lower() in low:
            return True
    return False


def main():
    game, mode = sys.argv[1], sys.argv[2]
    casc = Casc(game)
    files = casc.tree()
    print(f"게임 판 {casc.version} · 색인 {len(casc.index):,}개 · 파일 {len(files):,}개")
    if mode == "list":
        for pat in sys.argv[3:]:
            hits = sorted(p for p in files if match(p, [pat]))
            print(f"-- '{pat}' {len(hits)}개")
            for p in hits[:60]:
                print(f"   {sum(s[2] for s in files[p]):>10,}  {p}")
    elif mode == "extract":
        out, pats = Path(sys.argv[3]), sys.argv[4:]
        n = total = 0
        for p in sorted(files):
            if not match(p, pats):
                continue
            rel = p.split(":")[-1].lstrip("/")
            dst = out / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            data = casc.content(files[p])
            dst.write_bytes(data)
            n += 1
            total += len(data)
        print(f"꺼낸 파일 {n}개 · {total:,} 바이트 → {out}")


if __name__ == "__main__":
    main()
