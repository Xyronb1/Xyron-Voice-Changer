"""Uygulamanın mantığı: profiller, aygıtlar, ses akışı, ayarlar. Pencereden bağımsızdır.

Arayüz buradaki `do_*` metotlarını çağırır ve `state()` / `tick()` ile durumu okur. Bildirimler
`notify` ile kuyruğa girer, arayüz bir sonraki `tick`'te gösterir.
"""

from __future__ import annotations

import functools
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from . import APP_NAME, __version__
from .audio_io import (
    SOUNDDEVICE_ERROR,
    AudioRouter,
    Device,
    default_devices,
    find_device,
    is_cable,
    list_devices,
    list_hostapis,
)
from .config import AppConfig, app_data_dir
from .hotkeys import HOTKEYS, GlobalHotkeys
from .i18n import LANGUAGES, TRANSLATIONS, get_language, resolve_language, set_language
from .i18n import tr as _
from .neural import ModelError
from .params import PARAM_SPECS, VoiceParams, format_param
from .presets import CATEGORIES, DEFAULT_PRESET_KEY, OWN_CATEGORY, Preset, PresetStore
from .processor import QUALITY_MODES, VoiceProcessor

TEST_SECONDS = 5.0
RECONNECT_LIMIT = 3
GPU_TRIAL_SECONDS = 60.0
WAVE_POINTS = 128
HOTKEY_NAMES = {"bypass": "Ham ses", "mute": "Sustur", "power": "Başlat / durdur"}

# (başlık, parametreler): ekrandaki sıra budur.
SECTIONS: list[tuple[str, list[str]]] = [
    ("Ses", ["pitch", "size", "intonation", "vibrato", "vibrato_rate", "whisper", "clean"]),
    ("Ton", ["bass", "body", "presence", "air", "hpf", "lpf"]),
    ("Efekt", ["reverb", "room", "delay", "delay_time", "delay_feedback", "chorus", "phaser",
               "drive", "bitcrush"]),
    ("Çıkış", ["volume", "comp"]),
]
NEURAL_PARAMS = ("pitch", "size", "intonation", "vibrato", "vibrato_rate", "whisper")


def locked(method: Callable[..., Any]) -> Callable[..., Any]:
    """Akışı başlatan/durduran işler sırayla yapılır (düğme, kısayol ve yeniden bağlanma çakışmaz)."""
    @functools.wraps(method)
    def wrapper(self: Controller, *args: Any) -> Any:
        with self._lock:
            return method(self, *args)
    return wrapper


OPENING_TIMEOUT = 40.0


class GpuGuard:
    """Ekran kartı sürücüsü bilgisayarı kilitlerse bir sonraki açılışta işlemciye dönülür.

    Kart kullanılmadan önce diske bir işaret bırakılır; bir süre sorunsuz çalışınca ya da uygulama
    düzgün kapanınca silinir. Açılışta işaret duruyorsa önceki deneme yarıda kalmıştır.
    """

    def __init__(self, folder: Path) -> None:
        self._mark = folder / "gpu_trial"

    def crashed_last_time(self) -> bool:
        if not self._mark.exists():
            return False
        self.clear()
        return True

    def begin(self) -> None:
        self._mark.parent.mkdir(parents=True, exist_ok=True)
        with open(self._mark, "w", encoding="ascii") as fh:
            fh.write("1")
            fh.flush()
            os.fsync(fh.fileno())

    def clear(self) -> None:
        try:
            self._mark.unlink(missing_ok=True)
        except OSError:
            pass


class Controller:
    def __init__(self, language: str | None = None, data_dir: Path | None = None,
                 router_factory: Callable[..., Any] = AudioRouter) -> None:
        self.data_dir = data_dir or app_data_dir()
        self.config_path = self.data_dir / "settings.json"
        self.cfg = AppConfig.load(self.config_path)
        set_language(language or resolve_language(self.cfg.language))
        self._lock = threading.RLock()
        self._events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._revision = 0
        self.gpu_guard = GpuGuard(self.data_dir)
        if self.gpu_guard.crashed_last_time() and self.cfg.device == "gpu":
            self.cfg.device = "cpu"
            self._save()
            self.notify(_("Ekran kartı geçen sefer yanıt vermedi; işlemciyle devam ediliyor."))

        self.store = PresetStore(self.data_dir / "presets.json")
        if self.store.load_error:
            self.notify(self.store.load_error)
        preset = self.store.get(self.cfg.preset) or self.store.get(DEFAULT_PRESET_KEY)
        assert preset is not None
        self.preset: Preset = preset
        # Eski sürümün ayarları farklı bir motora aitti; sadece aynı sürümün değişikliği geri gelir.
        same_engine = self.cfg.params and "voice" in self.cfg.params
        self.params = VoiceParams.from_dict(self.cfg.params) if same_engine else preset.params

        self.processor = VoiceProcessor(self.cfg.quality, self.cfg.device, self.cfg.speaker_f0)
        self.processor.set_params(self.params)
        self.processor.on_device_lost = self._on_device_lost
        self.router = None if SOUNDDEVICE_ERROR else router_factory(self.processor, self.notify)
        if SOUNDDEVICE_ERROR:
            self.notify(_("Ses sistemi yüklenemedi: {error}").format(error=SOUNDDEVICE_ERROR))
        self.monitor_on = self.cfg.monitor_on
        self.hostapi = ""
        self.inputs: list[Device] = []
        self.outputs: list[Device] = []
        self.chosen: dict[str, str] = {"mic": "", "cable": "", "monitor": ""}
        self.hotkeys = GlobalHotkeys()
        self._testing = False
        self._converting = False
        self._attempts = 0
        self._last_check = 0.0
        self._alive_since = 0.0
        self._gpu_since = 0.0
        self._started = 0.0
        self._waiting = False       # ağlar, açılış animasyonu bitince yüklenecek

    # ---------------------------------------------------------------- yaşam döngüsü
    def open(self, models_after: threading.Event | None = None) -> None:
        """Yavaş işler: aygıt listesi, kısayollar, ağların arka planda yüklenmesi.

        onnxruntime yüklenirken Python birkaç saniye durur; `models_after` bunu, ekranda
        animasyon akarken değil sonrasında yaptırır.
        """
        self._waiting = models_after is not None
        if self.router is not None:
            self._load_devices(self.cfg.hostapi, saved=True)
        self.hotkeys.start()
        if self.hotkeys.failed:
            self.notify(_("Kısayol alınamadı (başka program kullanıyor): {keys}").format(
                keys=", ".join(self.hotkeys.failed)))
        if models_after is not None:
            models_after.wait(OPENING_TIMEOUT)
        self._load_models()
        self._waiting = False

    def close(self) -> None:
        if self.router is not None:
            self.router.stop()
        self.hotkeys.stop()
        self.gpu_guard.clear()
        self._save()

    def save(self) -> None:
        with self._lock:
            self._save()

    @property
    def summary(self) -> str:
        """Simgenin üstünde durunca görünen kısa metin."""
        name = _(self.preset.name) if self.preset.builtin else self.preset.name
        return f"{APP_NAME}\n{name}, {_('Açık') if self.running else _('Kapalı')}"

    def _save(self) -> None:
        cfg = self.cfg
        if getattr(self, "hostapi", ""):
            cfg.hostapi = self.hostapi
            cfg.mic, cfg.cable, cfg.monitor = (self.chosen[k] for k in ("mic", "cable", "monitor"))
        if hasattr(self, "processor"):
            cfg.monitor_on = self.monitor_on
            cfg.quality, cfg.device = self.processor.quality, self.processor.device
            cfg.speaker_f0 = round(self.processor.speaker_f0, 1)
            cfg.language, cfg.preset = get_language(), self.preset.key
            cfg.params = self.params.to_dict() if self.modified else {}
        try:
            cfg.save(self.config_path)
        except OSError:
            pass  # ayar kaydedilemese de uygulama çalışsın

    # ---------------------------------------------------------------- ağlar
    def _load_models(self, device: str | None = None) -> None:
        if self.processor.loading:
            return
        device = device or self.processor.device
        self.processor.loading = True
        self._bump()

        def work() -> None:
            try:
                if device == "gpu":
                    self.gpu_guard.begin()
                    self._gpu_since = 0.0
                self.processor.load_models(device)
            except ModelError as exc:
                if device == "gpu":
                    self.gpu_guard.clear()
                    self.notify(_("Ekran kartı kullanılamadı, işlemciye dönüldü: {error}").format(
                        error=exc))
                    self._load_models("cpu")
                    return
                self.notify(_("Ses modeli yüklenemedi: {error}").format(error=exc))
            except Exception as exc:  # beklenmeyen hata: ekran "yükleniyor"da takılı kalmasın
                self.processor.loading = False
                self.processor.load_error = str(exc)
                self.notify(_("Ses modeli yüklenemedi: {error}").format(error=exc))
            finally:
                self._bump()

        threading.Thread(target=work, name="xyron-models", daemon=True).start()

    def _on_device_lost(self, error: str) -> None:
        """Ses iş parçacığından gelir: aygıt yanıt vermiyor. Sessizlik çalarken işlemciye geç."""
        self.gpu_guard.clear()
        self.processor.device = "cpu"
        self.notify(_("Ekran kartı yanıt vermedi, işlemciye geçiliyor: {error}").format(error=error))
        self._load_models("cpu")

    # ---------------------------------------------------------------- durum
    def _bump(self) -> None:
        self._revision += 1

    def notify(self, message: str) -> None:
        self._events.put({"text": message})
        self._bump()

    @property
    def running(self) -> bool:
        return bool(self.router and self.router.running)

    @property
    def modified(self) -> bool:
        return self.params != self.preset.params

    def state(self) -> dict[str, Any]:
        with self._lock:
            p = self.processor
            return {
                "revision": self._revision, "app": APP_NAME, "version": __version__,
                "language": get_language(), "languages": LANGUAGES,
                "words": TRANSLATIONS.get(get_language(), {}),
                "categories": [{"key": c, "name": _(c)} for c in CATEGORIES],
                "presets": [{"key": s.key, "name": _(s.name) if s.builtin else s.name,
                             "desc": _(s.desc), "category": s.category, "own": not s.builtin,
                             "neural": bool(s.params.voice)} for s in self.store.all().values()],
                "active": self.preset.key, "modified": self.modified,
                "params": self._params_view(),
                "devices": self._devices_view(),
                "quality": p.quality, "gpu": p.device == "gpu",
                "qualities": [{"key": k, "name": _(v[0])} for k, v in QUALITY_MODES.items()],
                "hotkeys": [{"keys": HOTKEYS[a][0], "name": _(n)} for a, n in HOTKEY_NAMES.items()],
                "running": self.running, "ready": p.ready, "loading": p.loading or self._waiting,
                "monitor": self.monitor_on, "muted": p.muted, "bypass": p.bypass,
                "testing": self._testing, "converting": self._converting,
            }

    def _params_view(self) -> list[dict[str, Any]]:
        sections = []
        for title, names in SECTIONS:
            rows = []
            for name in names:
                if name in NEURAL_PARAMS and not self.params.voice:
                    continue
                lo, hi, step, label, _unit = PARAM_SPECS[name]
                value = getattr(self.params, name)
                rows.append({"name": name, "label": _(label), "min": lo, "max": hi, "step": step,
                             "value": value, "base": getattr(self.preset.params, name),
                             "text": format_param(name, value)})
            sections.append({"title": _(title), "rows": rows})
        return sections

    def _devices_view(self) -> dict[str, Any]:
        return {"apis": list_hostapis() if self.router else [], "api": self.hostapi,
                "inputs": [d.name for d in self.inputs], "outputs": [d.name for d in self.outputs],
                "chosen": dict(self.chosen),
                "has_cable": any(is_cable(d.name) for d in self.outputs)}

    @locked
    def pump(self) -> None:
        """Ekrandan bağımsız işler. Pencere gizliyken sayfa yavaşladığı için Python da çağırır."""
        self._run_hotkeys()
        self._poll_test()
        if self.running:
            self._check_health()

    def tick(self, take_events: bool = True) -> dict[str, Any]:
        """Saniyede ~30 kez çağrılır: sadece hızla değişen küçük veriler.

        Gizli pencere `take_events=False` ile çağırır, yoksa bildirimler görülmeden silinirdi.
        """
        self.pump()
        running = self.running
        out: dict[str, Any] = {"revision": self._revision, "events": self._drain_events() if take_events else [],
                               "running": running, "input": 0.0, "output": 0.0, "wave": []}
        if running and self.router is not None:
            wave = self.router.scope(WAVE_POINTS)
            out.update(input=round(self.processor.in_level, 4),
                       output=round(self.router.out_level, 4),
                       wave=[round(float(v), 4) for v in wave],
                       latency=round(self.router.total_latency_ms),
                       load=round(100 * self.processor.load), health=self.router.health(),
                       seconds=int(time.monotonic() - self._started))
        return out

    def _drain_events(self) -> list[dict[str, Any]]:
        events = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                return events

    # ---------------------------------------------------------------- profiller
    def do_select(self, key: str) -> dict[str, Any]:
        preset = self.store.get(key)
        if preset is not None:
            with self._lock:
                self.preset = preset
                self._apply(preset.params)
        return self.state()

    def _apply(self, params: VoiceParams) -> None:
        self.params = params
        self.processor.set_params(params)
        self._bump()

    def do_param(self, name: str, value: float) -> dict[str, Any]:
        if name not in PARAM_SPECS:
            return {}
        with self._lock:
            self.params = self.params.with_value(name, value)
            self.processor.set_params(self.params)
            return {"text": format_param(name, getattr(self.params, name)),
                    "modified": self.modified}

    def do_reset(self) -> dict[str, Any]:
        with self._lock:
            self._apply(self.preset.params)
        return self.state()

    def do_save_preset(self, name: str) -> dict[str, Any]:
        name = str(name).strip()
        if name:
            try:
                self.preset = self.store.add(name, self.params, desc=_(self.preset.name))
                self.notify(_("“{name}” kaydedildi.").format(name=self.preset.name))
            except OSError as exc:
                self.notify(_("Kaydedilemedi: {error}").format(error=exc))
        return self.state()

    def do_delete_preset(self, key: str) -> dict[str, Any]:
        preset = self.store.get(key)
        if preset is not None and preset.category == OWN_CATEGORY and self.store.delete(key):
            self.notify(_("“{name}” silindi.").format(name=preset.name))
            if self.preset.key == key:
                return self.do_select(DEFAULT_PRESET_KEY)
        return self.state()

    # ---------------------------------------------------------------- aygıtlar
    def _load_devices(self, api: str, saved: bool) -> None:
        apis = list_hostapis()
        self.hostapi = api if api in apis else (apis[0] if apis else "")
        self.inputs, self.outputs = list_devices(self.hostapi)
        defaults = default_devices(self.hostapi)
        wanted = (self.cfg.mic, self.cfg.cable, self.cfg.monitor) if saved else ("", "", "")
        pools = (self.inputs, self.outputs, self.outputs)
        for key, name, pool, fallback in zip(("mic", "cable", "monitor"), wanted, pools, defaults):
            device = find_device(name, pool) or fallback
            self.chosen[key] = device.name if device else ""
        self._bump()

    @locked
    def do_refresh_devices(self) -> dict[str, Any]:
        if self.router is not None:
            keep = dict(self.chosen)
            self._load_devices(self.hostapi, saved=True)
            for key, pool in (("mic", self.inputs), ("cable", self.outputs),
                              ("monitor", self.outputs)):
                if find_device(keep[key], pool):
                    self.chosen[key] = keep[key]
            self.notify(_("Aygıt listesi yenilendi."))
        return self.state()

    @locked
    def do_device(self, kind: str, name: str) -> dict[str, Any]:
        if kind == "api":
            self._load_devices(name, saved=False)
        elif kind in self.chosen:
            self.chosen[kind] = name
        self._bump()
        if self.running:
            self._start()
        self._save()
        return self.state()

    def _devices(self) -> tuple[Device | None, Device | None, Device | None]:
        return (find_device(self.chosen["mic"], self.inputs),
                find_device(self.chosen["cable"], self.outputs),
                find_device(self.chosen["monitor"], self.outputs))

    # ---------------------------------------------------------------- ses akışı
    @locked
    def do_power(self) -> dict[str, Any]:
        if self.running:
            assert self.router is not None
            self.router.stop()
            self._testing = False
            self._bump()
            self._save()
        elif self.router is None:
            self.notify(_("Ses sistemi yüklenemedi: {error}").format(error=SOUNDDEVICE_ERROR))
        elif self.params.voice and not self.processor.ready:
            self.notify(_("Ses modeli hâlâ yükleniyor, birkaç saniye sonra tekrar dene.")
                        if self.processor.loading else
                        _("Ses modeli yüklenemedi: {error}").format(error=self.processor.load_error))
        else:
            self._attempts = 0
            self._start()
        return self.state()

    def _start(self) -> bool:
        assert self.router is not None
        mic, cable, phones = self._devices()
        if mic is None:
            self.notify(_("Önce Bağlantı bölümünden bir mikrofon seç."))
            return False
        if cable is None and not (self.monitor_on and phones):
            self.notify(_("Çıkış yok: VB-Cable kur ya da “Kendimi duy”u aç."))
            return False
        try:
            self.router.start(mic, cable, phones, self.monitor_on)
        except Exception as exc:
            self.notify(_("Ses başlatılamadı: {error}. Mikrofonu başka program kullanıyor olabilir; "
                          "başka bir ses sistemi dene.").format(error=exc))
            self._bump()
            return False
        self._started = self._alive_since = self._last_check = time.monotonic()
        self._bump()
        return True

    @locked
    def do_monitor(self, on: bool) -> dict[str, Any]:
        self.monitor_on = bool(on)
        if self.running and self.router is not None:
            try:
                self.router.set_monitor(self.monitor_on)
            except Exception as exc:
                self.monitor_on = False
                self.notify(_("Kulaklık açılamadı: {error}").format(error=exc))
        self._bump()
        return self.state()

    def do_mute(self, on: bool) -> dict[str, Any]:
        self.processor.muted = bool(on)
        self._bump()
        return self.state()

    def do_bypass(self, on: bool) -> dict[str, Any]:
        self.processor.bypass = bool(on)
        if on:
            self.notify(_("Dikkat: karşı taraf şu an gerçek sesini duyuyor."))
        self._bump()
        return self.state()

    def do_test(self) -> dict[str, Any]:
        """Dönüştürülmüş sesi kısa süre kaydedip kulaklıktan çalar (karşı tarafın duyduğu)."""
        if not self.running or self.router is None:
            self.notify(_("Önce başlat, sonra kaydet."))
        elif self._devices()[2] is None:
            self.notify(_("Kaydı dinlemek için bir kulaklık seç."))
        elif not self._testing:
            self._testing = True
            self.router.start_capture(TEST_SECONDS)
            self.notify(_("Konuş: {seconds} saniye kaydediliyor.").format(
                seconds=round(TEST_SECONDS)))
        return self.state()

    def _poll_test(self) -> None:
        if not self._testing or self.router is None:
            return
        audio: np.ndarray | None = self.router.take_capture()
        if audio is None:
            return
        self._testing = False
        phones = self._devices()[2]
        try:
            if phones is None:
                raise RuntimeError(_("Kaydı dinlemek için bir kulaklık seç."))
            self.router.play_clip(audio, phones)
            self.notify(_("Çalınıyor: karşı taraf seni böyle duyuyor."))
        except Exception as exc:
            self.notify(_("Kayıt çalınamadı: {error}").format(error=exc))

    def _run_hotkeys(self) -> None:
        while True:
            try:
                action = self.hotkeys.events.get_nowait()
            except queue.Empty:
                return
            if action == "power":
                self.do_power()
            elif action == "mute":
                self.do_mute(not self.processor.muted)
            elif action == "bypass":
                self.do_bypass(not self.processor.bypass)

    @locked
    def _check_health(self) -> None:
        """Saniyede bir: kopan aygıta yeniden bağlan, ekran kartı denemesini onayla."""
        now = time.monotonic()
        if now - self._last_check < 1.0:
            return
        self._last_check = now
        if self.processor.device == "gpu" and self.processor.ready:
            self._gpu_since = self._gpu_since or now
            if now - self._gpu_since > GPU_TRIAL_SECONDS:
                self.gpu_guard.clear()
        assert self.router is not None
        if self.router.streams_alive():
            if now - self._alive_since > 30:
                self._attempts = 0
            return
        self._alive_since = now
        self._attempts += 1
        if self._attempts > RECONNECT_LIMIT:
            self.router.stop()
            self.notify(_("Ses aygıtının bağlantısı koptu. Aygıtları yenileyip tekrar başlat."))
            return
        self.notify(_("Aygıt koptu, yeniden bağlanılıyor ({n}/{limit}).").format(
            n=self._attempts, limit=RECONNECT_LIMIT))
        self._load_devices(self.hostapi, saved=True)
        self._start()

    # ---------------------------------------------------------------- ayarlar
    def do_quality(self, key: str) -> dict[str, Any]:
        if (key in QUALITY_MODES and key != self.processor.quality
                and not self.processor.loading):
            self.processor.set_quality(key)
            self._load_models()
            self._save()
        return self.state()

    def do_gpu(self, on: bool) -> dict[str, Any]:
        device = "gpu" if on else "cpu"
        if not self.processor.loading and (device != self.processor.device
                                           or not self.processor.ready):
            if not on:
                self.gpu_guard.clear()
            self._load_models(device)
        return self.state()

    def do_language(self, code: str) -> dict[str, Any]:
        if code in LANGUAGES:
            set_language(code)
            self._save()
            self._bump()
        return self.state()

    # ---------------------------------------------------------------- dosya / kurulum
    def do_convert(self, src: Path, dst: Path) -> None:
        """Dosyayı arka planda dönüştürür. Canlı akışla aynı ağları paylaşmaz."""
        if self._converting:
            return
        self._converting = True
        params = self.params
        self.notify(_("Dönüştürülüyor: {name}").format(name=src.name))

        def work() -> None:
            from .render import RENDER_QUALITY, render_file
            try:
                seconds = render_file(src, dst, params, VoiceProcessor(RENDER_QUALITY))
                self.notify(_("{seconds} sn ses kaydedildi: {path}").format(
                    seconds=f"{seconds:.1f}", path=dst.name))
            except Exception as exc:
                self.notify(_("Dönüştürme başarısız: {error}").format(error=exc))
            finally:
                self._converting = False
                self._bump()

        threading.Thread(target=work, name="xyron-render", daemon=True).start()

    def do_install_cable(self) -> dict[str, Any]:
        """Yanında gelen VB-Cable kurulumunu açar; yoksa resmi sayfanın adresini döndürür."""
        root = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parent.parent)
        setup = root / "VBCable" / "VBCABLE_Setup_x64.exe"
        if not setup.exists() or sys.platform != "win32":
            return {"url": "https://vb-audio.com/Cable/"}
        import ctypes
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(setup), None,
                                                     str(setup.parent), 1)
        if result <= 32:
            self.notify(_("Kurulum başlatılamadı (izin verilmedi olabilir)."))
        return {}
