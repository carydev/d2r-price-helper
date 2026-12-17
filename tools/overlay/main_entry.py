"""배포판(exe)의 시작점.

  D2RPriceHelper.exe                       시세 도우미 실행
  D2RPriceHelper.exe --autostart           윈도우가 켜지며 같이 켜질 때 (안내 창 없이 조용히 켠다)
  D2RPriceHelper.exe --uninstall [--quiet] 프로그램 지우기 (--quiet: 묻지 않고)
  D2RPriceHelper.exe --tool <이름> [...]   수집·계산 도구 하나 실행 (프로그램이 시세를 갱신할 때 스스로 부른다)
  D2RPriceHelper.exe --selftest <폴더>     저장된 캡처 한 장(screen.png + cursor.txt)을 판독해 결과를 selftest.txt 에 쓴다
                                           (배포 전 점검용: 글자 판독·이름 사전·시세표가 exe 안에서 도는지 확인)
"""
import importlib
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):  # 소스로 돌릴 때만: 모듈을 찾을 곳
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parent)]
import apppaths  # noqa: E402


def main():
    args = sys.argv[1:]
    if args and args[0] == "--uninstall":  # 윈도우 설정 → 앱 → 제거, 또는 알림 영역 메뉴 '프로그램 지우기'
        import winstall
        sys.exit(winstall.uninstall(quiet="--quiet" in args))
    if len(args) >= 2 and args[0] == "--tool":
        if args[1] not in apppaths.TOOLS:
            sys.exit(f"모르는 도구: {args[1]}")
        if sys.stdout is None:  # 창 없는 exe 를 출력 연결 없이 부른 경우
            apppaths.setup_logging("tools")
        apppaths.seed(repair=False)  # 깨진 자료 바꾸기는 프로그램을 켤 때만 (2차 리뷰 설치 #14)
        sys.argv = [args[1]] + args[2:]
        try:
            importlib.import_module(args[1]).main()
        except Exception:
            # 창 없는 exe 는 처리 안 된 오류가 나면 'Unhandled exception' 창을 띄우고 누가 닫을 때까지 안 끝난다
            # (출력이 숨겨진 채로 부르면 창도 안 보여 프로세스가 그대로 남는다) → 기록만 하고 실패 코드로 끝낸다
            import traceback
            traceback.print_exc()
            sys.exit(1)
        return
    if len(args) >= 2 and args[0] == "--selftest":
        apppaths.setup_logging("selftest")
        apppaths.seed()
        from PIL import Image

        import app
        d = Path(args[1])
        cx, cy = map(int, (d / "cursor.txt").read_text(encoding="utf-8").split())
        res = app.analyze(Image.open(d / "screen.png"), cx, cy, None)
        (apppaths.HOME / "selftest.txt").write_text(res, encoding="utf-8")
        return
    import app
    app.main()


if __name__ == "__main__":
    main()
