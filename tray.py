# -*- coding: utf-8 -*-
"""
Windows 原生系统托盘与桌面通知（纯 ctypes，零额外第三方依赖）。
在独立后台线程运行隐藏消息窗口，负责托盘图标、右键菜单和系统气泡/Toast 通知。
"""
import ctypes
import os
import threading
from ctypes import wintypes

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)
ENUMWINDOWSPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, LPARAM)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
NIIF_ERROR = 0x00000003

MF_STRING = 0x00000000
MF_GRAYED = 0x00000001
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
IDI_APPLICATION = 32512

ID_SHOW = 1001
ID_STATUS = 1002
ID_UPDATE = 1003
ID_QUIT = 1004


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HICON),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadIconW.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.EnumWindows.argtypes = [ENUMWINDOWSPROC, LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


def find_own_hwnd(title=None):
    """按当前进程 PID 查找本应用的主顶层窗口句柄，避免 FindWindowW 误匹配同名窗口"""
    my_pid = os.getpid()
    matches = []
    buf = ctypes.create_unicode_buffer(256)

    def cb(hwnd, _lp):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != my_pid:
            return True
        user32.GetWindowTextW(hwnd, buf, 256)
        txt = buf.value
        if title and txt == title:
            matches.insert(0, hwnd)
        elif user32.IsWindowVisible(hwnd) and txt:
            matches.append(hwnd)
        return True

    user32.EnumWindows(ENUMWINDOWSPROC(cb), 0)
    return matches[0] if matches else None


def set_window_dark_title(dark, title="MaaHub"):
    hwnd = find_own_hwnd(title)
    if not hwnd:
        return False
    val = ctypes.c_int(1 if dark else 0)
    # 20: DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 20H1+/Win11), 19 兼容早期 Win10
    for attr in (20, 19):
        if dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
            return True
    return False


class TrayIcon:
    """Windows 系统托盘图标管理器"""

    def __init__(self, icon_path, on_show, on_quit, on_check_update=None, get_status=None):
        self._icon_path = icon_path
        self._on_show = on_show
        self._on_quit = on_quit
        self._on_check_update = on_check_update
        self._get_status = get_status or (lambda: "MaaHub")
        self._hwnd = None
        self._hicon = None
        self._custom_icon = False
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._tip = "MaaHub"
        self._alive = False
        self._wndproc = WNDPROC(self._proc)
        self._thread = threading.Thread(target=self._run, name="MaaHub-Tray", daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait(2.0)

    def _load_icon(self):
        if self._icon_path and os.path.isfile(self._icon_path):
            h = user32.LoadImageW(None, self._icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if h:
                self._custom_icon = True
                return h
        return user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    def _nid(self, flags=0):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self._tip[:127]
        return nid

    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"MaaHubTray_{os.getpid()}"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, "MaaHubTray", 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            self._ready.set()
            return
        self._hwnd = hwnd
        self._hicon = self._load_icon()
        nid = self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        self._alive = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self._cleanup()

    def _proc(self, hwnd, msg, wp, lp):
        if msg == WM_TRAYICON:
            evt = lp & 0xFFFF
            if evt in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                threading.Thread(target=self._safe_call, args=(self._on_show,), daemon=True).start()
            elif evt in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_menu(hwnd)
            return 0
        if msg == WM_COMMAND:
            cid = wp & 0xFFFF
            if cid == ID_SHOW:
                threading.Thread(target=self._safe_call, args=(self._on_show,), daemon=True).start()
            elif cid == ID_UPDATE and self._on_check_update:
                threading.Thread(target=self._safe_call, args=(self._on_check_update,), daemon=True).start()
            elif cid == ID_QUIT:
                threading.Thread(target=self._safe_call, args=(self._on_quit,), daemon=True).start()
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _safe_call(self, fn):
        try:
            fn()
        except Exception:
            pass

    def _show_menu(self, hwnd):
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            status = str(self._get_status() or "MaaHub")[:64]
            user32.AppendMenuW(menu, MF_STRING, ID_SHOW, "显示 MaaHub")
            user32.SetMenuDefaultItem(menu, ID_SHOW, 0)
            user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, ID_STATUS, status)
            if self._on_check_update:
                user32.AppendMenuW(menu, MF_STRING, ID_UPDATE, "检查全部更新")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_QUIT, "退出 MaaHub")
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN, pt.x, pt.y, 0, hwnd, None)
            user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        finally:
            user32.DestroyMenu(menu)

    def set_tooltip(self, text):
        text = str(text or "MaaHub")[:127]
        with self._lock:
            if not self._alive or not self._hwnd or text == self._tip:
                return
            self._tip = text
            nid = self._nid(NIF_TIP)
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def notify(self, title, text, kind="info"):
        """通过系统托盘发送 Windows 原生桌面通知"""
        with self._lock:
            if not self._alive or not self._hwnd:
                return False
            nid = self._nid(NIF_INFO)
            nid.szInfoTitle = str(title or "MaaHub")[:63]
            nid.szInfo = str(text or "")[:255]
            nid.dwInfoFlags = {
                "error": NIIF_ERROR,
                "warn": NIIF_WARNING,
            }.get(kind, NIIF_INFO)
            return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))

    def _cleanup(self):
        with self._lock:
            if self._alive and self._hwnd:
                nid = self._nid()
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._alive = False
            if self._custom_icon and self._hicon:
                user32.DestroyIcon(self._hicon)
                self._hicon = None
            self._hwnd = None

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=1.5)
        self._cleanup()
