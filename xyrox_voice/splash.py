"""Açılış: siyah pencerede imza, kalem sırasıyla yazılır. Asıl pencere hazır olunca yerini alır.

Kendi iş parçacığında, sadece Win32 ile çizer; böylece ağır kütüphaneler yüklenirken akar.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

WRITE_SECONDS = 1.5
PULSE_SECONDS = 1.5             # yükleme uzarsa alt çizgi bu sürede bir yeniden çekilir
SIGNATURE_WIDTH = 460           # web/style.css içindeki --intro ile aynı
FRAME_SECONDS = 1 / 60
GIVE_UP_SECONDS = 40.0

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED = 0x8, 0x80, 0x80000
SRCCOPY = 0x00CC0020


def signature_file() -> Path:
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent
    return Path(base) / "assets" / "signature.npz"


def _resize(image: np.ndarray, height: int, width: int) -> np.ndarray:
    """Alan ortalamasıyla küçültme (kenarlar yumuşak kalır)."""
    def shrink(data: np.ndarray, size: int) -> np.ndarray:
        edges = np.linspace(0, data.shape[0], size + 1)
        total = np.vstack((np.zeros((1, data.shape[1])), np.cumsum(data, axis=0)))
        low = np.floor(edges).astype(int)
        high = np.minimum(low + 1, data.shape[0])
        at = total[low] + (total[high] - total[low]) * (edges - low)[:, None]
        return np.diff(at, axis=0) / np.diff(edges)[:, None]
    return shrink(shrink(image.astype(np.float64), height).T, width).T


class Signature:
    """İmzanın istenen andaki hali (0..255 parlaklık)."""

    SOFT = 0.006                # kalem ucunun arkasında mürekkebin dolma süresi

    def __init__(self, width: int) -> None:
        with np.load(signature_file()) as data:
            ink = data["ink"].astype(np.float64)
            when = data["when"].astype(np.float64) / 65535.0
            self.underline = float(data["underline"])
        height = round(width * ink.shape[0] / ink.shape[1])
        amount = _resize(ink, height, width)
        self.when = (_resize(ink * when, height, width) / np.maximum(amount, 1e-6)).astype(np.float32)
        self.ink = amount.astype(np.float32)

    def frame(self, progress: float) -> np.ndarray:
        shown = np.clip((progress * (1 + 2 * self.SOFT) - self.when) / self.SOFT, 0.0, 1.0)
        return (self.ink * shown).astype(np.uint8)

    def waiting(self, phase: float) -> np.ndarray:
        """Yazım bitti, program hâlâ yükleniyor: alt çizgi soluktan başlayıp yeniden çekilir."""
        at = self.underline + (1 - self.underline) * phase * 1.05
        redrawn = np.clip((at - self.when) / 0.02, 0.0, 1.0)
        level = np.where(self.when >= self.underline - 0.002, 0.3 + 0.7 * redrawn, 1.0)
        return (self.ink * level).astype(np.uint8)


def ease(x: float) -> float:
    """Kalem yavaş başlar, hızlanır, sonda yavaşlar."""
    x = min(1.0, max(0.0, x))
    return x + 0.12 * np.sin(2 * np.pi * (x - 0.5)) if 0 < x < 1 else x


class Splash:
    """`start()` hemen döner. `drawn` imza bitince kurulur, `close()` pencereyi kapatır."""

    def __init__(self, title: str, size: tuple[int, int], icon: Path | None = None) -> None:
        self.title, self.size = title, size
        self.position = _centre(size) if sys.platform == "win32" else (None, None)
        self.drawn = threading.Event()
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="xyron-splash", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._closing.set()
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        try:
            self._show()
        except (OSError, AttributeError, ValueError, KeyError):
            pass                # açılış ekranı süs: çizilemezse program yine açılır
        finally:
            self.drawn.set()

    def _show(self) -> None:
        user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        _declare(user32, gdi32)
        scale = user32.GetDpiForSystem() / 96.0
        # Asıl pencerenin görünen kısmı: Windows yanlara ve alta görünmez bir kenar ekler.
        edge = user32.GetSystemMetrics(32) + user32.GetSystemMetrics(92) - 1
        x, y = int(self.position[0] * scale) + edge, int(self.position[1] * scale)
        width, height = int(self.size[0] * scale) - 2 * edge, int(self.size[1] * scale) - edge
        # İçerik başlık çubuğunun altında ortalanır; imza da orada dursun ki geçişte oynamasın.
        content_top = user32.GetSystemMetrics(4) + edge + 1
        window = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED, "Static",
                                        self.title, WS_POPUP, x, y, width, height, None, None, None, None)
        if not window:
            raise ctypes.WinError()
        # Tam opak olsaydı WebView2 "üstüm örtülü" deyip alttaki sayfayı çizmezdi (254/255 yeter).
        user32.SetLayeredWindowAttributes(window, 0, 254, 2)
        screen = user32.GetDC(window)
        canvas = _Canvas(gdi32, screen, width, height)
        try:
            user32.ShowWindow(window, 8)                                 # SW_SHOWNA
            canvas.paint(screen)
            signature = Signature(int(SIGNATURE_WIDTH * scale))
            tall, wide = signature.ink.shape
            top = content_top + (height - 1 - content_top - tall) // 2
            left = (width - wide) // 2
            started = time.perf_counter()
            message = wintypes.MSG()
            while not self._closing.is_set():
                now = time.perf_counter() - started
                if now > GIVE_UP_SECONDS:
                    break
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user32.DispatchMessageW(ctypes.byref(message))
                if now < WRITE_SECONDS:
                    image = signature.frame(ease(now / WRITE_SECONDS))
                else:
                    image = signature.frame(1.0)
                    self.drawn.set()
                    late = now - WRITE_SECONDS - 0.4
                    if late > 0:
                        image = signature.waiting(min(1.0, late % PULSE_SECONDS / 1.0))
                canvas.pixels[top:top + tall, left:left + wide, :3] = image[:, :, None]
                canvas.paint(screen)
                rest = started + now + FRAME_SECONDS - time.perf_counter()
                time.sleep(max(0.001, rest))
        finally:
            canvas.free()
            user32.ReleaseDC(window, screen)
            user32.DestroyWindow(window)


def _centre(size: tuple[int, int]) -> tuple[int, int]:
    """Ana ekranın ortası, ölçeklenmemiş (mantıksal) pikselle; asıl pencere de buraya açılır."""
    user32 = ctypes.WinDLL("user32")
    user32.SetProcessDPIAware()
    scale = user32.GetDpiForSystem() / 96.0
    area = wintypes.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)         # SPI_GETWORKAREA
    x, y = ((start + end) / scale - length for start, end, length in
            ((area.left, area.right, size[0]), (area.top, area.bottom, size[1])))
    return max(int(area.left / scale), int(x / 2)), max(int(area.top / scale), int(y / 2))


class _Canvas:
    """Bellekte 32 bit resim; `pixels` numpy dizisi olarak doğrudan yazılır."""

    def __init__(self, gdi32: ctypes.WinDLL, screen: int, width: int, height: int) -> None:
        class Header(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG),
                        ("height", wintypes.LONG), ("planes", wintypes.WORD),
                        ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                        ("image", wintypes.DWORD), ("xppm", wintypes.LONG),
                        ("yppm", wintypes.LONG), ("used", wintypes.DWORD),
                        ("important", wintypes.DWORD)]
        header = Header(ctypes.sizeof(Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        self._gdi, self.width, self.height = gdi32, width, height
        memory = ctypes.c_void_p()
        self._bitmap = gdi32.CreateDIBSection(screen, ctypes.byref(header), 0,
                                              ctypes.byref(memory), None, 0)
        if not self._bitmap or not memory.value:
            raise OSError("CreateDIBSection failed")
        self._dc = gdi32.CreateCompatibleDC(screen)
        self._old = gdi32.SelectObject(self._dc, self._bitmap)
        raw = (ctypes.c_uint8 * (width * height * 4)).from_address(memory.value)
        self.pixels = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
        self.pixels[:] = 0

    def paint(self, screen: int) -> None:
        self._gdi.BitBlt(screen, 0, 0, self.width, self.height, self._dc, 0, 0, SRCCOPY)

    def free(self) -> None:
        self.pixels = np.zeros((0, 0, 4), dtype=np.uint8)
        self._gdi.SelectObject(self._dc, self._old)
        self._gdi.DeleteObject(self._bitmap)
        self._gdi.DeleteDC(self._dc)


def _declare(user32: ctypes.WinDLL, gdi32: ctypes.WinDLL) -> None:
    """64 bit tutamaçlar kırpılmasın diye imzalar açıkça yazılır."""
    handle, integer = ctypes.c_void_p, ctypes.c_int
    user32.CreateWindowExW.restype = handle
    user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                       wintypes.DWORD, integer, integer, integer, integer,
                                       handle, handle, handle, handle)
    user32.GetDC.restype, user32.GetDC.argtypes = handle, (handle,)
    user32.ReleaseDC.argtypes = (handle, handle)
    user32.ShowWindow.argtypes = (handle, integer)
    user32.DestroyWindow.argtypes = (handle,)
    user32.SetLayeredWindowAttributes.argtypes = (handle, wintypes.DWORD, ctypes.c_ubyte,
                                                  wintypes.DWORD)
    gdi32.CreateCompatibleDC.restype, gdi32.CreateCompatibleDC.argtypes = handle, (handle,)
    gdi32.CreateDIBSection.restype = handle
    gdi32.CreateDIBSection.argtypes = (handle, handle, wintypes.UINT, handle, handle,
                                       wintypes.DWORD)
    gdi32.SelectObject.restype, gdi32.SelectObject.argtypes = handle, (handle, handle)
    gdi32.DeleteObject.argtypes = gdi32.DeleteDC.argtypes = (handle,)
    gdi32.BitBlt.argtypes = (handle, integer, integer, integer, integer, handle, integer, integer,
                             wintypes.DWORD)
