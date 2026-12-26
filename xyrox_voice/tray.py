"""Sağ alttaki bildirim alanı simgesi. Sadece Win32; kendi iş parçacığında çalışır.

Pencere kapatılınca simge görünür. Tıklamalar buradan sadece bildirilir (`on_event`), ne
yapılacağına ui.py karar verir. `on_event` simgenin iş parçacığında çalışır, hemen dönmelidir.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

WINDOW_CLASS = "XyronVoiceChangerTray"
MARGIN = 8                              # panel ile ekran kenarı arası (mantıksal piksel)
ADD_ATTEMPTS = 5                        # görev çubuğu meşgulse simge ilk seferde eklenemeyebilir

WM_NULL, WM_DESTROY, WM_CLOSE, WM_CONTEXTMENU, WM_APP = 0x0, 0x2, 0x10, 0x7B, 0x8000
WM_ICON, WM_SHOW_ICON, WM_HIDE_ICON, WM_TIP, WM_OPEN = (WM_APP + i for i in range(1, 6))
NIN_SELECT, NIN_KEYSELECT = 0x400, 0x401
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_SHOWTIP = 0x1, 0x2, 0x4, 0x80
ICON_ID = 1

Rect = tuple[int, int, int, int]        # sol, üst, sağ, alt


def place(anchor: tuple[int, int], size: tuple[int, int], area: Rect, margin: int) -> tuple[int, int]:
    """Kutuyu simgenin üstüne ortalar; görev çubuğu hangi kenarda olursa olsun ekranda tutar."""
    x = min(max(anchor[0] - size[0] // 2, area[0] + margin), area[2] - size[0] - margin)
    y = min(max(anchor[1] - size[1], area[1] + margin), area[3] - size[1] - margin)
    return max(x, area[0]), max(y, area[1])


def icon_file() -> Path:
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent
    return Path(base) / "assets" / "icon.ico"


def work_area(point: tuple[int, int]) -> Rect:
    """Noktanın bulunduğu ekranın, görev çubuğu dışında kalan kısmı."""
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    user32.MonitorFromPoint.argtypes = (wintypes.POINT, wintypes.DWORD)
    user32.GetMonitorInfoW.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(*point), 2), ctypes.byref(info))
    work = info.work
    return work.left, work.top, work.right, work.bottom


def ask_to_open() -> bool:
    """Açık kopyadan penceresini göstermesini ister. Kopya yoksa False döner."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    hwnd = user32.FindWindowW(WINDOW_CLASS, None)
    if not hwnd:
        return False
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.c_void_p)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    user32.AllowSetForegroundWindow(owner)      # öne gelme hakkını açık kopyaya devret
    return bool(user32.PostMessageW(hwnd, WM_OPEN, 0, 0))


class _IconData(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("hwnd", wintypes.HWND), ("id", wintypes.UINT),
                ("flags", wintypes.UINT), ("message", wintypes.UINT), ("icon", wintypes.HANDLE),
                ("tip", wintypes.WCHAR * 128), ("state", wintypes.DWORD),
                ("state_mask", wintypes.DWORD), ("info", wintypes.WCHAR * 256),
                ("version", wintypes.UINT), ("info_title", wintypes.WCHAR * 64),
                ("info_flags", wintypes.DWORD), ("guid", ctypes.c_byte * 16),
                ("balloon_icon", wintypes.HANDLE)]


class TrayIcon:
    """`show()` ve `hide()` her iş parçacığından çağrılabilir.

    `on_event(ad, nokta)`: "click" sol tık, "menu" sağ tık, "open" ikinci kopya açılmak istendi.
    """

    def __init__(self, tip: str, on_event: Callable[[str, tuple[int, int]], None]) -> None:
        self._tip, self._on_event = tip, on_event
        self._hwnd: int | None = None
        self._visible = False
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="xyron-tray", daemon=True)

    # ------------------------------------------------------------ dışarıdan
    def start(self) -> None:
        if sys.platform == "win32":
            self._thread.start()
            self._ready.wait(3.0)

    def show(self) -> bool:
        """Simgeyi ekler. Eklenemediyse False döner: pencere o zaman gizlenmemeli."""
        return self._send(WM_SHOW_ICON)

    def hide(self) -> None:
        self._send(WM_HIDE_ICON)

    def set_tip(self, tip: str) -> None:
        if tip != self._tip:
            self._tip = tip
            self._send(WM_TIP)

    def stop(self) -> None:
        if self._hwnd:
            self._send(WM_CLOSE)
            self._thread.join(timeout=2.0)

    def _send(self, message: int) -> bool:
        return bool(self._hwnd and self._user32.SendMessageW(self._hwnd, message, 0, 0))

    def native_menu(self, items: list[tuple[str, str]], point: tuple[int, int]) -> str | None:
        """Yedek: panel yüklenemezse çıkış yine mümkün olsun. Seçilen anahtarı döndürür."""
        user32 = ctypes.WinDLL("user32")
        user32.CreatePopupMenu.restype = ctypes.c_void_p
        user32.AppendMenuW.argtypes = (ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t,
                                       wintypes.LPCWSTR)
        user32.TrackPopupMenu.argtypes = (ctypes.c_void_p, wintypes.UINT, ctypes.c_int,
                                          ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p)
        user32.DestroyMenu.argtypes = (ctypes.c_void_p,)
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                           wintypes.DWORD, *[ctypes.c_int] * 4, wintypes.HWND,
                                           ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
        user32.SetForegroundWindow.argtypes = user32.DestroyWindow.argtypes = (wintypes.HWND,)
        owner = user32.CreateWindowExW(0x80, "Static", None, 0x80000000, 0, 0, 0, 0,
                                       None, None, None, None)
        menu = user32.CreatePopupMenu()
        try:
            for number, (_key, label) in enumerate(items, start=1):
                user32.AppendMenuW(menu, 0, number, label)
            user32.SetForegroundWindow(owner)
            chosen = user32.TrackPopupMenu(menu, 0x100 | 0x20, *point, 0, owner, None)
        finally:
            user32.DestroyMenu(menu)
            user32.DestroyWindow(owner)
        return items[chosen - 1][0] if chosen else None

    # ------------------------------------------------------------ simgenin iş parçacığı
    def _run(self) -> None:
        try:
            self._create()
        except (OSError, AttributeError):
            self._hwnd = None
        finally:
            self._ready.set()
        if not self._hwnd:
            return
        message = wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self._user32.DispatchMessageW(ctypes.byref(message))

    def _create(self) -> None:
        user32, shell32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
        handle, word, long = wintypes.HWND, ctypes.c_size_t, ctypes.c_ssize_t
        procedure = ctypes.WINFUNCTYPE(long, handle, wintypes.UINT, word, long)

        class WindowClass(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("procedure", procedure),
                        ("class_extra", ctypes.c_int), ("window_extra", ctypes.c_int),
                        ("instance", wintypes.HANDLE), ("icon", wintypes.HANDLE),
                        ("cursor", wintypes.HANDLE), ("background", wintypes.HANDLE),
                        ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]

        user32.DefWindowProcW.restype = user32.SendMessageW.restype = long
        user32.DefWindowProcW.argtypes = user32.SendMessageW.argtypes = (
            handle, wintypes.UINT, word, long)
        user32.CreateWindowExW.restype = handle
        user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                           wintypes.DWORD, *[ctypes.c_int] * 4, handle,
                                           ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
        user32.DestroyWindow.argtypes = user32.SetForegroundWindow.argtypes = (handle,)
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT)
        shell32.Shell_NotifyIconW.argtypes = (wintypes.DWORD, ctypes.c_void_p)
        self._user32, self._shell32 = user32, shell32

        self._procedure = procedure(self._on_message)       # çöpe gitmesin diye saklanır
        user32.RegisterClassW(ctypes.byref(WindowClass(procedure=self._procedure,
                                                       name=WINDOW_CLASS)))
        # Gizli ama üst düzey pencere: "görev çubuğu yeniden açıldı" duyurusu sadece bunlara gelir.
        self._restarted = user32.RegisterWindowMessageW("TaskbarCreated")
        small = user32.GetSystemMetrics(49)                 # SM_CXSMICON, ekran ölçeğine göre
        self._icon = user32.LoadImageW(None, str(icon_file()), 1, small, small, 0x10)
        self._hwnd = user32.CreateWindowExW(0x80, WINDOW_CLASS, None, 0x80000000, 0, 0, 0, 0,
                                            None, None, None, None)

    def _notify(self, action: int) -> bool:
        data = _IconData(size=ctypes.sizeof(_IconData), hwnd=self._hwnd, id=ICON_ID,
                         flags=NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP, message=WM_ICON,
                         icon=self._icon, tip=self._tip[:127], version=4)
        return bool(self._shell32.Shell_NotifyIconW(action, ctypes.byref(data)))

    def _add(self) -> bool:
        for attempt in range(ADD_ATTEMPTS):
            if self._notify(NIM_ADD) or self._notify(NIM_MODIFY):
                self._notify(NIM_SETVERSION)
                return True
            time.sleep(0.1 * (attempt + 1))
        return False

    def _on_message(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        if message == WM_ICON:
            event = lparam & 0xFFFF
            name = {NIN_SELECT: "click", NIN_KEYSELECT: "click", WM_CONTEXTMENU: "menu"}.get(event)
            if name:
                self._user32.SetForegroundWindow(hwnd)      # panel öne gelebilsin
                x, y = (ctypes.c_short(v).value for v in (wparam & 0xFFFF, wparam >> 16 & 0xFFFF))
                self._on_event(name, (x, y))
        elif message == WM_SHOW_ICON:
            self._visible = self._visible or self._add()
            return self._visible
        elif message == WM_HIDE_ICON:
            if self._visible:
                self._notify(NIM_DELETE)
            self._visible = False
        elif message == WM_TIP:
            if self._visible:
                self._notify(NIM_MODIFY)
        elif message == WM_OPEN:
            self._on_event("open", (0, 0))
        elif message == self._restarted:                    # Explorer yeniden başladı
            if self._visible:
                self._visible = self._add()
        elif message == WM_CLOSE:
            if self._visible:
                self._notify(NIM_DELETE)
            self._visible = False
            self._user32.DestroyWindow(hwnd)
        elif message == WM_DESTROY:
            self._hwnd = None
            self._user32.PostQuitMessage(0)
        else:
            return self._user32.DefWindowProcW(hwnd, message, wparam, lparam)
        return 0
