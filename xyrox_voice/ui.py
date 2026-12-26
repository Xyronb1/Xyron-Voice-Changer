"""Masaüstü penceresi: web/ içindeki arayüzü WebView2 ile gösterir ve denetleyiciye bağlar."""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import APP_NAME, startup
from .i18n import tr as _
from .splash import Splash
from .tray import MARGIN, TrayIcon, place, work_area

if TYPE_CHECKING:
    from .controller import Controller

WINDOW_SIZE = (1120, 740)
MIN_SIZE = (900, 620)
PANEL_SIZE = (340, 600)       # web/tray.css
MENU_SIZE = (196, 88)
PAGE_TIMEOUT = 30.0
PANEL_TIMEOUT = 6.0          # panel bu sürede yüklenmezse sade Windows menüsü açılır
PUMP_SECONDS = 0.05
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
        self._background: Background | None = None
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
        hidden = self._background is not None and self._background.hidden
        return self._controller.tick(take_events=not hidden)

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


class PanelBridge:
    """Sağ alttaki panelin ve menünün çağırabildiği yüzey."""

    ACTIONS = ("select", "power", "monitor", "mute", "bypass")

    def __init__(self, controller: Controller, background: Background) -> None:
        self._controller, self._background = controller, background

    def state(self) -> dict[str, Any]:
        return self._controller.state()

    def tick(self) -> dict[str, Any]:
        return self._controller.tick(take_events=self._background.panel_open)

    def act(self, action: str, *args: Any) -> dict[str, Any]:
        if action not in self.ACTIONS:
            raise ValueError(f"unknown action: {action}")
        return getattr(self._controller, "do_" + action)(*args)

    def panel_ready(self) -> None:
        self._background.panel_ready()

    def open_window(self) -> None:
        self._background.run(self._background.open_window)

    def dismiss(self) -> None:
        self._background.run(self._background.close_panel)

    def quit(self) -> None:
        self._background.run(self._background.quit)


class Background:
    """Çarpıya basınca program kapanmaz, sağ alttaki simgeye iner. Simge, panel ve çıkış buradadır.

    Simgeden gelen işler tek bir iş parçacığında sırayla yapılır. Pencerelere sadece arayüzün
    kendi iş parçacığında dokunulur (`_on_ui`).
    """

    OFF_SCREEN = -20000
    REOPEN_GUARD = 0.4           # panel açıkken simgeye tıklamak onu kapatır, yeniden açmaz

    def __init__(self, controller: Controller, window: Any) -> None:
        self.controller, self.window = controller, window
        self.hidden = self.panel_open = False
        self._quitting = False
        self._panel: Any = None
        self._panel_loaded = threading.Event()
        self._closed_at = 0.0
        self._jobs: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._stopped = threading.Event()
        self._tray = TrayIcon(controller.summary, self._on_tray)

    def start(self) -> None:
        """Ana pencere göründükten sonra çağrılır."""
        self._tray.start()
        self.window.native.FormClosing += self._on_main_closing
        threading.Thread(target=self._work, name="xyron-tray-jobs", daemon=True).start()
        threading.Thread(target=self._pump, name="xyron-pump", daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()
        self._jobs.put(None)
        self._tray.stop()

    def run(self, job: Callable[[], None]) -> None:
        self._jobs.put(job)

    def _work(self) -> None:
        while (job := self._jobs.get()) is not None:
            try:
                job()
            except Exception as exc:  # pencere o sırada kapanmış olabilir; simge yaşamaya devam etsin
                if not self._quitting:
                    self.controller.notify(str(exc))

    def _pump(self) -> None:
        while not self._stopped.wait(PUMP_SECONDS):
            self.controller.pump()
            if self.hidden:
                self._tray.set_tip(self.controller.summary)

    def _on_tray(self, event: str, point: tuple[int, int]) -> None:
        if event == "open":
            self.run(self.open_window)
        elif event == "menu":
            self.run(lambda: self._open_panel("menu", point))
        elif not self.panel_open and time.monotonic() - self._closed_at > self.REOPEN_GUARD:
            self.run(lambda: self._open_panel("panel", point))

    @staticmethod
    def _on_ui(form: Any, job: Callable[[], None]) -> None:
        from System import Action
        form.Invoke(Action(job))

    # ------------------------------------------------------------ ana pencere
    def _on_main_closing(self, sender: Any, args: Any) -> None:
        """Arayüz iş parçacığında. Windows kapanırken ya da simge eklenemezse normal kapanır."""
        if self._quitting or str(args.CloseReason) != "UserClosing" or not self._tray.show():
            return
        args.Cancel = True
        self.hidden = True
        sender.Hide()
        self.run(self.controller.save)
        self.run(self._create_panel)

    def open_window(self) -> None:
        form = self.window.native

        def show() -> None:
            form.Show()
            if str(form.WindowState) == "Minimized":
                ctypes.windll.user32.ShowWindow(form.Handle.ToInt32(), 9)        # SW_RESTORE
            form.Activate()
        self._on_ui(form, show)
        self.hidden = False
        self._tray.hide()
        self.close_panel()

    def quit(self) -> None:
        self._quitting = True
        self._tray.hide()
        self.close_panel()
        if self._panel is not None:
            self._panel.destroy()
        self.window.destroy()

    # ------------------------------------------------------------ panel ve menü
    def _create_panel(self) -> None:
        if self._panel is not None:
            return
        import webview
        # hidden=True ile WebView2 bazen hiç başlamıyor: ekran dışında açılıp yüklenince gizlenir.
        panel = webview.create_window(
            "Xyron", (web_dir() / "tray.html").as_uri(), js_api=PanelBridge(self.controller, self),
            width=PANEL_SIZE[0], height=PANEL_SIZE[1], x=self.OFF_SCREEN, y=0, min_size=(1, 1),
            resizable=False, frameless=True, easy_drag=False, focus=False, on_top=True,
            background_color="#000000", text_select=False)
        self._panel = panel
        panel.events.shown.wait(PANEL_TIMEOUT)
        form = panel.native
        form.Deactivate += self._on_panel_deactivate
        form.FormClosing += self._on_panel_closing

    def panel_ready(self) -> None:
        """Sayfa yüklendi: gizle ve bundan sonra tıklanınca öne gelebilir yap."""
        def settle() -> None:
            form, user32 = self._panel.native, ctypes.windll.user32
            form.Hide()
            handle = form.Handle.ToInt32()
            self._panel.focus = True
            style = user32.GetWindowLongW(handle, -20)
            # WS_EX_NOACTIVATE kalkar; WS_EX_TOOLWINDOW ile görev çubuğunda ve Alt+Tab'da görünmez.
            user32.SetWindowLongW(handle, -20, (style & ~0x8000000 & ~0x40000) | 0x80)
        self._on_ui(self._panel.native, settle)
        self._panel_loaded.set()

    def _open_panel(self, mode: str, point: tuple[int, int]) -> None:
        self._create_panel()
        if not self._panel_loaded.wait(PANEL_TIMEOUT):
            chosen = self._tray.native_menu(
                [("open", _("Pencereyi aç")), ("quit", _("Çıkış yap"))], point)
            if chosen:
                (self.open_window if chosen == "open" else self.quit)()
            return
        form = self._panel.native
        area = work_area(point)
        scale = form._scale
        width, height = (round(v * scale) for v in (MENU_SIZE if mode == "menu" else PANEL_SIZE))
        height = min(height, area[3] - area[1])
        x, y = place(point, (width, height), area, round(MARGIN * scale))
        # Önce boyut: sayfa yerleşimini (adın ölçeği, listenin kayması) son boyuta göre hesaplar.
        self._on_ui(form, lambda: form.SetBounds(x, y, width, height))
        self._panel.run_js(f"void openAs('{mode}')")

        def show() -> None:
            form.Show()
            form.Activate()
            form.webview.Focus()
        self.panel_open = True
        self._on_ui(form, show)

    def close_panel(self) -> None:
        if self._panel is not None and self.panel_open:
            self._on_ui(self._panel.native, self._panel.native.Hide)
        self.panel_open = False

    def _on_panel_deactivate(self, sender: Any, _args: Any) -> None:
        """Başka bir yere tıklandı."""
        if self.panel_open:
            self.panel_open = False
            self._closed_at = time.monotonic()
            sender.Hide()

    def _on_panel_closing(self, sender: Any, args: Any) -> None:
        if not self._quitting and str(args.CloseReason) == "UserClosing":        # Alt+F4
            args.Cancel = True
            self.panel_open = False
            sender.Hide()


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
    background = Background(controller, window)
    bridge._background = background

    def shown() -> None:
        _dark_title_bar(APP_NAME)
        background.start()
    window.events.shown += shown
    threading.Thread(target=controller.open, args=(bridge._intro_done,), name="xyron-open",
                     daemon=True).start()
    try:
        webview.start(gui="edgechromium", private_mode=True)
    finally:
        rescue.cancel()
        background.stop()
        controller.close()
    return 0
