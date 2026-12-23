"""Masaüstü penceresi: web/ içindeki arayüzü WebView2 ile gösterir ve denetleyiciye bağlar."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import APP_NAME, startup
from .i18n import tr as _
from .splash import Splash

if TYPE_CHECKING:
    from .controller import Controller

WINDOW_SIZE = (1120, 740)
MIN_SIZE = (900, 620)
PAGE_TIMEOUT = 30.0
INTRO_SECONDS = 1.8          # web/app.js: intro() ve ilk adın yazılması
AUDIO_TYPES = "*.wav;*.mp3;*.flac;*.ogg;*.m4a;*.aiff"
WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"


def web_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "xyrox_voice" / "web" if base else Path(__file__).parent / "web"


class Bridge:
    """JavaScript'in çağırabildiği yüzey. Alt çizgiyle başlayan adlar dışarı açılmaz."""

    ACTIONS = ("select", "param", "reset", "save_preset", "delete_preset", "refresh_devices",
               "device", "power", "monitor", "mute", "bypass", "test", "quality", "gpu", "language")

    def __init__(self, controller: Controller) -> None:
        self._controller = controller
        self._window: Any = None
        self._splash: Splash | None = None
        self._intro_done = threading.Event()

    def page_ready(self) -> None:
        """Sayfa çizilmeye hazır: imzanın yazılması bitsin. Pencere o sırada onun altında durur."""
        if self._splash is not None:
            self._splash.drawn.wait(5.0)

    def painted(self) -> None:
        if self._splash is not None:
            time.sleep(0.08)        # ilk kare ekrana ulaşsın
            self._splash.close()
        timer = threading.Timer(INTRO_SECONDS, self._intro_done.set)
        timer.daemon = True
        timer.start()

    def state(self) -> dict[str, Any]:
        return self._controller.state()

    def tick(self) -> dict[str, Any]:
        return self._controller.tick()

    def act(self, action: str, *args: Any) -> dict[str, Any]:
        if action not in self.ACTIONS:
            raise ValueError(f"unknown action: {action}")
        return getattr(self._controller, "do_" + action)(*args)

    def convert(self) -> None:
        import webview
        dialog = webview.FileDialog
        chosen = self._window.create_file_dialog(
            dialog.OPEN, file_types=(f"{_('Ses dosyaları')} ({AUDIO_TYPES})",))
        if not chosen:
            return
        src = Path(chosen[0])
        saved = self._window.create_file_dialog(
            dialog.SAVE, directory=str(src.parent), file_types=("WAV (*.wav)",),
            save_filename=f"{src.stem}_{self._controller.preset.key}.wav")
        if saved:
            dst = Path(saved if isinstance(saved, str) else saved[0])
            self._controller.do_convert(src, dst.with_suffix(".wav"))

    def install_cable(self) -> None:
        result = self._controller.do_install_cable()
        if result.get("url"):
            webbrowser.open(result["url"])


def has_webview2() -> bool:
    """WebView2 çalışma zamanı kurulu mu? (Windows 11'de ve güncel Windows 10'da hazır gelir.)"""
    import winreg
    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, prefix in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"),
                         (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"),
                         (winreg.HKEY_CURRENT_USER, "Software")):
        try:
            with winreg.OpenKey(root, prefix + "\\" + client) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def _raise_priority() -> None:
    """Ses hesabı arka plandaki işlerin ardında beklemesin (oyunların da önüne geçmez)."""
    try:
        above_normal = 0x8000
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), above_normal)
    except (AttributeError, OSError):
        pass


def _dark_title_bar(title: str) -> None:
    """Windows başlık çubuğunu siyah yapar; olmazsa pencere yine çalışır."""
    try:
        hwnd = ctypes.windll.user32.FindWindowW(None, title)
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
    except (AttributeError, OSError):
        pass


_instance_lock: object | None = None


def run_app(language: str | None = None) -> int:
    global _instance_lock
    _instance_lock = startup.acquire_single_instance()
    if _instance_lock is None:  # zaten açık: yeni kopya açma, açık olanı öne getir
        startup.wait_and_focus_existing_window(APP_NAME)
        return 0
    splash = Splash("Xyron", WINDOW_SIZE)
    if sys.platform == "win32":
        try:  # görev çubuğunda Python ikonu yerine uygulamanın kendi ikonu
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Xyron.VoiceChanger")
        except (AttributeError, OSError):
            pass
        _raise_priority()
        if not has_webview2():
            webbrowser.open(WEBVIEW2_URL)
            raise RuntimeError(_("Arayüz için Microsoft WebView2 gerekiyor. Açılan sayfadan "
                                 "“Evergreen” sürümünü kurup uygulamayı yeniden aç."))
        splash.start()
    try:
        return _run_window(language, splash)
    finally:
        splash.close()


def _run_window(language: str | None, splash: Splash) -> int:
    # Ağır kütüphaneler açılış penceresi çizilmeye başladıktan sonra yüklenir.
    import webview

    from .controller import Controller
    controller = Controller(language)
    bridge = Bridge(controller)
    window = webview.create_window(
        APP_NAME, (web_dir() / "index.html").as_uri(), js_api=bridge, width=WINDOW_SIZE[0],
        height=WINDOW_SIZE[1], x=splash.position[0], y=splash.position[1], min_size=MIN_SIZE,
        background_color="#000000", text_select=False)
    bridge._window, bridge._splash = window, splash

    # Sayfa açılamadıysa imza pencerenin önünde sonsuza dek durmasın.
    rescue = threading.Timer(PAGE_TIMEOUT, splash.close)
    rescue.daemon = True
    rescue.start()
    window.events.shown += lambda: _dark_title_bar(APP_NAME)
    threading.Thread(target=controller.open, args=(bridge._intro_done,), name="xyron-open",
                     daemon=True).start()
    try:
        webview.start(gui="edgechromium", private_mode=True)
    finally:
        rescue.cancel()
        controller.close()
    return 0
