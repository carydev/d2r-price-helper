"""공개 저장소에 올릴 파일만 골라 다른 폴더로 옮긴다 (개발 PC용). 개인 자료·내 PC 전용 도구는 옮기지 않는다.

사용: python tools/dev/export_public.py <공개용 폴더> [--check]
  --check  옮기지 않고 고를 파일 목록과 개인 정보 검사 결과만 보여 준다.
공개용 폴더는 비어 있거나 .git 과 이 스크립트가 옮긴 파일만 있어야 한다 (옮긴 파일은 새로 덮어쓰고, 목록에서 빠진 파일은 지운다).
개인 정보 검사(메일·내 PC 경로·모드 이름 등)에 걸리면 아무것도 옮기지 않고 멈춘다.
"""
import fnmatch
import re
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]

# 공개하는 것 (docs/배포_계획.md §2-1)
ALLOW = [
    "LICENSE", "update.json", "README.md", ".gitignore", ".github/ISSUE_TEMPLATE/*",
    "assets/icon.ico", "assets/readme/*.png",
    "tools/apppaths.py", "tools/winstall.py", "tools/uistyle.py", "tools/collect.py", "tools/prices.py",
    "tools/history.py", "tools/rolls.py", "tools/magic_rare.py", "tools/aliases.json",
    "tools/overlay/*.py",
    "tools/overlay/models/NOTICE.txt", "tools/overlay/models/licenses/*",
    "tools/overlay/tests/*.py", "tools/overlay/tests/*.json", "tools/overlay/tests/fixtures/*",
    "tools/installer/*.py",
    "tools/dev/build_exe.py", "tools/dev/build-requirements.txt", "tools/dev/export_public.py",
    "tools/dev/extract_vanilla_strings.py", "tools/dev/make_names.py", "tools/dev/make_stats.py",
    "tools/dev/gamedata/casc_read.py",
]
# 위 목록에 걸려도 빼는 것
DENY = ["*/__pycache__/*", "*.pyc", "*.local.*"]
# 개인 정보·내 PC 흔적 (걸리면 멈춤). 개인 이름·메일처럼 이 스크립트에 적으면 그 자체로 공개되는 것은
# tools/dev/private.local.txt (공개 안 함, 한 줄에 정규식 하나)에 둔다
PRIVATE = [
    (r"(?i)@gmail\.com|@naver\.com|@kakao\.com", "개인 메일"),
    (r"(?i)\b[a-z]:[\\/]+(users|blizzard|dev|vault|0\.document)\b", "내 PC 경로"),
]
LOCAL = ROOT / "tools" / "dev" / "private.local.txt"
if LOCAL.exists():
    PRIVATE += [(line.strip(), "개인 목록") for line in LOCAL.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")]
NO_SCAN = ["tools/overlay/models/licenses/*"]  # 제3자 라이선스 원문 (저작권자 메일이 들어 있는 게 정상)
TEXT = {".py", ".json", ".md", ".txt", ".yml", ""}


def picked():
    out = []
    for f in sorted(ROOT.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(ROOT).as_posix()
        if rel.startswith(".git/"):
            continue
        if any(fnmatch.fnmatch(rel, p) for p in ALLOW) and not any(fnmatch.fnmatch(rel, p) for p in DENY):
            out.append(rel)
    return out


def scan(rels):
    hits = []
    for rel in rels:
        p = ROOT / rel
        if p.suffix.lower() not in TEXT or any(fnmatch.fnmatch(rel, n) for n in NO_SCAN):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for n, line in enumerate(text.splitlines(), 1):
            for pat, why in PRIVATE:
                if re.search(pat, line):
                    hits.append(f"{rel}:{n} [{why}] {line.strip()[:120]}")
    return hits


def main():
    dest = Path(sys.argv[1]).resolve()
    check = "--check" in sys.argv
    rels = picked()
    missing = [p for p in ALLOW if "*" not in p and p not in rels]
    size = sum((ROOT / r).stat().st_size for r in rels)
    print(f"고른 파일 {len(rels)}개 · {size / 1e6:.1f}MB")
    if missing:
        print("목록에 있는데 없는 파일:", missing)
    hits = scan(rels)
    for h in hits:
        print("  개인 정보?", h)
    if check:
        for r in rels:
            print("  ", r)
        return
    if hits:
        sys.exit("개인 정보 검사에 걸려 멈춤 (아무것도 옮기지 않았다)")
    if dest == ROOT or ROOT in dest.parents:
        sys.exit("공개용 폴더는 이 프로젝트 밖이어야 한다")
    dest.mkdir(parents=True, exist_ok=True)
    keep = set(rels)
    for f in sorted(dest.rglob("*"), reverse=True):
        rel = f.relative_to(dest).as_posix()
        if rel == ".git" or rel.startswith(".git/"):
            continue
        if f.is_file() and rel not in keep:
            f.unlink()
        elif f.is_dir() and not any(f.iterdir()):
            f.rmdir()
    for rel in rels:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, target)
    print("옮김 →", dest)


if __name__ == "__main__":
    main()
