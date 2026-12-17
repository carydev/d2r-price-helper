"""작업 표시줄 알림 영역(트레이) 아이콘과 클릭 메뉴. 표준 라이브러리(ctypes)만 쓴다.

아이콘을 만든 스레드가 창 메시지를 돌려야 한다 (app.hotkey_thread 가 DispatchMessage 를 부른다).
"""
import ctypes
import ctypes.wintypes as wt
import threading

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
WM_TRAY = 0x8000 + 20  # 아이콘을 누르면 우리 창으로 오는 메시지
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HANDLE),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT), ("hIcon", wt.HANDLE), ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wt.HANDLE)]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HANDLE, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.LoadIconW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadIconW.restype = wt.HANDLE
user32.CreatePopupMenu.restype = wt.HANDLE
user32.AppendMenuW.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.DestroyMenu.argtypes = [wt.HANDLE]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wt.BOOL
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
user32.RegisterWindowMessageW.restype = wt.UINT


class Tray:
    def __init__(self, tip, items, on_pick, icon_path=None):
        """items: () → [(번호, 글, 체크 표시)] (None 은 구분선). 메뉴에서 고르면 on_pick(번호)."""
        self.items, self.on_pick = items, on_pick
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")  # 작업 표시줄이 새로 생길 때 모든 창에 오는 알림
        self.proc = WNDPROC(self._proc)  # 창이 살아 있는 동안 지워지면 안 된다
        inst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = self.proc, inst, "D2RPriceHelperTray"
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, wc.lpszClassName, tip, 0, 0, 0, 0, 0, None, None, inst, None)
        icon = None
        if icon_path and icon_path.exists():
            icon = user32.LoadImageW(None, str(icon_path), 1, 0, 0, 0x10 | 0x40)  # 파일에서, 기본 크기
        self.nid = NOTIFYICONDATAW()
        self.nid.cbSize = ctypes.sizeof(self.nid)
        self.nid.hWnd, self.nid.uID = self.hwnd, 1
        self.nid.uFlags = 0x1 | 0x2 | 0x4  # 메시지 · 아이콘 · 풍선말
        self.nid.uCallbackMessage = WM_TRAY
        self.nid.hIcon = icon or user32.LoadIconW(None, 32512)  # 없으면 윈도우 기본 아이콘
        self.nid.szTip = tip[:127]
        self.ok = False
        self.add()

    def add(self):
        """아이콘을 알림 영역에 넣는다. 작업 표시줄이 아직 없으면(윈도우가 막 켜진 때) 실패한다 → 나중에 다시 부른다.
        작업 표시줄이 바쁘면 시간 초과로 '실패'를 돌려주고도 실제로는 들어가 있을 때가 있다 (2차 리뷰 실행 #15)
        → 고치기(NIM_MODIFY)가 되면 이미 들어 있는 것이다 (다시 넣으면 아이콘이 두 개가 되지는 않지만 '실패'로 보인다)."""
        self.ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.nid))
                       or shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.nid)))
        return self.ok

    def _proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY and lparam in (WM_LBUTTONUP, WM_RBUTTONUP):
            self._menu()
            return 0
        if msg == self.taskbar_created:  # 탐색기(작업 표시줄)가 다시 떴다 → 사라진 아이콘을 다시 넣는다
            self.add()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _menu(self):
        menu = user32.CreatePopupMenu()
        for item in self.items():
            if item is None:
                user32.AppendMenuW(menu, 0x800, 0, None)  # 구분선
            else:
                cid, label, checked = item
                # 번호 0 = 누를 수 없는 알림 줄 (회색)
                user32.AppendMenuW(menu, (0x8 if checked else 0) | (0 if cid else 0x1), cid, label)
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)  # 이걸 안 하면 메뉴 밖을 눌러도 메뉴가 안 닫힌다
        cmd = user32.TrackPopupMenu(menu, 0x100 | 0x2, pt.x, pt.y, 0, self.hwnd, None)  # 고른 번호를 돌려받는다
        user32.PostMessageW(self.hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)
        if cmd:  # 고른 일(파일 열기·등록 바꾸기 등)은 다른 스레드에서: 그동안 이 스레드의 단축키가 멈추지 않게 (1차 T5)
            threading.Thread(target=self.on_pick, args=(cmd,), daemon=True, name=f"tray-{cmd}").start()

    def balloon(self, title, text):
        """아이콘 옆에 알림을 한 번 띄운다 (아이콘이 어디 있는지 알려 주려고). 윈도우 알림 설정에 따라 안 보일 수 있다."""
        self.nid.uFlags = 0x1 | 0x2 | 0x4 | 0x10
        self.nid.szInfoTitle, self.nid.szInfo, self.nid.dwInfoFlags = title[:63], text[:255], 0x1
        shell32.Shell_NotifyIconW(1, ctypes.byref(self.nid))
        self.nid.uFlags = 0x1 | 0x2 | 0x4

    def set_tip(self, tip):
        """아이콘에 마우스를 올렸을 때 보이는 설명을 바꾼다 (127자까지)."""
        self.nid.szTip = tip[:127]
        self.nid.uFlags = 0x1 | 0x2 | 0x4
        shell32.Shell_NotifyIconW(1, ctypes.byref(self.nid))  # NIM_MODIFY

    def remove(self):
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
