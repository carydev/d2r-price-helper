"""화면 캡처 + 윈도우 내장 OCR(한국어).

capture(rect)  → PIL 이미지
read(img)      → [(글자, x, y, w, h)] 줄 단위, 위에서 아래 순서
"""
import asyncio
import ctypes
import ctypes.wintypes as wt

from PIL import ImageGrab
from winsdk.windows.globalization import Language
from winsdk.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winsdk.windows.media.ocr import OcrEngine
from winsdk.windows.security.cryptography import CryptographicBuffer

# 한국어 글자 판독 팩이 없을 때의 안내 (app.py 의 안내 창·시작 알림·읽기 실패가 모두 이 글을 쓴다)
OCR_HELP = ("윈도우 설정 → 시간 및 언어 → 언어(및 지역) → 한국어 → 옵션 → '광학 문자 인식' 설치 "
            "→ 설치가 끝나면 이 프로그램을 끄고 다시 켜세요")  # 판독기는 켤 때 한 번만 만든다 (아래 _engine)

def _dpi_aware():
    """고해상도 배율에서 좌표가 어긋나지 않게: 모니터마다 배율이 다른 PC(노트북 + 외부 모니터 등)에서도
    커서·창·캡처 좌표가 모두 실제 픽셀이 되도록 '모니터별 배율 인식'을 먼저 시도하고, 안 되면 예전 방식(시스템 배율)으로
    (1차 리뷰 S4 — 이 PC 는 모니터 하나라 여러 모니터 실기기에서는 아직 확인하지 않았다). → 켠 방식"""
    u = ctypes.windll.user32
    try:
        if u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2 (윈도우 10 1703+)
            return "모니터별 v2"
    except AttributeError:
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE (윈도우 8.1+)
            return "모니터별"
    except (AttributeError, OSError):
        pass
    u.SetProcessDPIAware()  # 이미 정해져 있으면(실행 파일 설정) 위 둘은 실패하고 이것도 바뀌지 않는다
    return "시스템"


DPI_MODE = _dpi_aware()
_engine =OcrEngine.try_create_from_language(Language("ko"))  # 한국어 판독 팩이 없는 윈도우면 None


def available():
    """한국어 글자 판독 기능이 이 윈도우에 설치돼 있는가."""
    return _engine is not None


def game_rect(title="Diablo II: Resurrected"):
    """게임 창의 화면 좌표 (left, top, right, bottom). 없으면 None."""
    u = ctypes.windll.user32
    hwnd = u.FindWindowW(None, title)
    if not hwnd:
        return None
    r = wt.RECT()
    u.GetClientRect(hwnd, ctypes.byref(r))
    pt = wt.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y, pt.x + r.right, pt.y + r.bottom)


def cursor():
    pt = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def capture(rect):
    return ImageGrab.grab(bbox=rect, all_screens=True)


async def _read(img):
    if _engine is None:
        raise RuntimeError("한국어 글자 판독 기능이 설치돼 있지 않습니다. " + OCR_HELP)
    img = img.convert("RGBA")
    buf = CryptographicBuffer.create_from_byte_array(img.tobytes())
    bmp = SoftwareBitmap.create_copy_from_buffer(buf, BitmapPixelFormat.RGBA8, img.width, img.height)
    bmp = SoftwareBitmap.convert(bmp, BitmapPixelFormat.BGRA8)
    res = await _engine.recognize_async(bmp)
    out = []
    for line in res.lines:
        ws = list(line.words)
        if not ws:  # 낱말 없는 줄 (드물게 나온다) — min() 이 빈 목록에서 죽지 않게
            continue
        x0 = min(w.bounding_rect.x for w in ws)
        y0 = min(w.bounding_rect.y for w in ws)
        x1 = max(w.bounding_rect.x + w.bounding_rect.width for w in ws)
        y1 = max(w.bounding_rect.y + w.bounding_rect.height for w in ws)
        out.append((line.text, int(x0), int(y0), int(x1 - x0), int(y1 - y0)))
    out.sort(key=lambda t: t[2])
    return out


def read(img):
    return asyncio.run(_read(img))
