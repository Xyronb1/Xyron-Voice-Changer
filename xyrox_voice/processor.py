"""Ses yolu: mikrofon -> (neural dönüştürme) -> efekt zinciri. Aygıt seçimi ve ölçümler burada."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .denoise import Denoiser
from .effects import EffectChain
from .neural import (
    DEFAULT_SPEAKER_F0,
    FRAME,
    SAMPLE_RATE,
    ModelError,
    Networks,
    NeuralEngine,
    SpeechGate,
)
from .params import VoiceParams

# anahtar: (etiket, parça karesi, bağlam sn). Parça büyüdükçe işlemci yükü azalır, gecikme artar.
QUALITY_MODES: dict[str, tuple[str, int, float]] = {
    "auto": ("Otomatik", 0, 2.0),
    "fast": ("Hızlı", 14, 1.0),
    "balanced": ("Dengeli", 20, 2.0),
    "quality": ("Güvenli", 34, 2.0),
}
DEFAULT_QUALITY = "auto"
AUTO_CHUNKS = (10, 12, 14, 16, 18, 20, 22, 26, 30, 34, 42, 50)
TARGET_LOAD = 0.78      # hesap süresi / parça süresi: otomatik mod bunu aşmayan en kısa parçayı seçer
OVERLOAD = 0.92         # canlı yük bunu aşarsa daha uzun parçaya geçilir
CALM_STEPS = 40         # bu kadar adım (~10 sn konuşma) rahat geçerse parça kısalır

CEILING_KNEE = 0.9
CEILING_MAX = 0.98


def models_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "xyrox_voice" / "models" if base else Path(__file__).parent / "models"


def soft_ceiling(x: np.ndarray) -> np.ndarray:
    """Diz noktasının üstünü tanh ile yumuşakça sıkıştırır; çıkış asla 0.98'i geçmez."""
    out = np.asarray(x, dtype=np.float32).copy()
    mag = np.abs(out)
    over = mag > CEILING_KNEE
    if np.any(over):
        span = CEILING_MAX - CEILING_KNEE
        squashed = CEILING_KNEE + span * np.tanh((mag[over] - CEILING_KNEE) / span)
        out[over] = np.sign(out[over]) * squashed
    return out


class DryPath:
    """Kendi sesin: hafif gürültü azaltma ve sessizlikte kısma. Gecikme ~31 ms."""

    LATENCY = Denoiser.LATENCY + FRAME

    def __init__(self) -> None:
        self._denoiser = Denoiser()
        self.reset()

    def reset(self) -> None:
        self._denoiser.reset()
        self._gate = SpeechGate()
        self._pending = np.zeros(0, dtype=np.float32)
        self._gain = 1.0

    def push(self, block: np.ndarray, strength: float) -> np.ndarray:
        cleaned = self._denoiser.process(block, strength)
        data = np.concatenate((self._pending, cleaned))
        count = data.size // FRAME
        self._pending = data[count * FRAME:]
        if not count:
            return np.zeros(0, dtype=np.float32)
        frames = data[:count * FRAME].reshape(count, FRAME)
        if strength < 0.01:
            self._gain = 1.0
            return frames.reshape(-1).copy()
        closed = 10.0 ** (-24.0 * strength / 20.0)
        gains = [self._gain]
        for active in self._gate.push(frames, strength):
            target = 1.0 if active else closed
            gains.append(gains[-1] + (target - gains[-1]) * (0.7 if active else 0.12))
        self._gain = gains[-1]
        curve = np.interp(np.arange(count * FRAME) / FRAME, np.arange(count + 1), gains)
        return (frames.reshape(-1) * curve).astype(np.float32)


class VoiceProcessor:
    """`process` ses iş parçacığından çağrılır ve hazır olan kadar örnek döndürür.

    Ağlar yüklenmemişse ses dönüştüren profiller sessizlik verir: kullanıcının gerçek sesi
    yanlışlıkla karşı tarafa gitmez.
    """

    def __init__(self, quality: str = DEFAULT_QUALITY, device: str = "cpu",
                 speaker_f0: float = DEFAULT_SPEAKER_F0, folder: Path | None = None) -> None:
        self.sample_rate = SAMPLE_RATE
        self.folder = folder or models_dir()
        self.device = device
        self.quality = quality if quality in QUALITY_MODES else DEFAULT_QUALITY
        self.params = VoiceParams()
        self.chain = EffectChain(SAMPLE_RATE)
        self.engine: NeuralEngine | None = None
        self.load_error = ""
        self.loading = False
        self.bypass = False
        self.muted = False
        self.on_device_lost: Callable[[str], None] | None = None
        self.idle = False            # son parçada konuşma yoktu
        self.load = 0.0              # neural hesap süresi / gerçek süre
        self.step_ms = 0.0
        self.in_level = 0.0
        self._speaker_f0 = speaker_f0
        self._lock = threading.RLock()
        self._dry = DryPath()
        self._mute_gain = 1.0
        self._path = ""
        self._fade_in = False
        self._next_engine: NeuralEngine | None = None   # arka planda hazırlanan yeni parça boyu
        self._switching = False
        self._calm = 0               # daha kısa parçanın yeteceği ardışık adım sayısı

    # ---------------------------------------------------------------- ağlar
    @property
    def ready(self) -> bool:
        return self.engine is not None

    @property
    def speaker_f0(self) -> float:
        return self.engine.speaker.hz if self.engine else self._speaker_f0

    def load_models(self, device: str | None = None) -> None:
        """Ağları yükler ve bilgisayara uygun parça boyunu ölçer (birkaç saniye, arka planda)."""
        device = device or self.device
        self.loading = True
        try:
            networks = Networks(self.folder, device)
            chunk, context = self._choose_chunk(networks)
            engine = self._make_engine(networks, chunk, context)
        except ModelError as exc:
            self.load_error = str(exc)
            raise
        finally:
            self.loading = False
        with self._lock:
            self.engine, self.device, self.load_error = engine, device, ""
            self._next_engine = None
            self.load = self.step_ms = 0.0
            self._path = ""

    def _make_engine(self, networks: Networks, chunk: int, context: float) -> NeuralEngine:
        engine = NeuralEngine(networks, chunk=chunk, context=context, speaker_f0=self.speaker_f0)
        engine.set_params(self.params.neural_params())
        return engine

    def _choose_chunk(self, networks: Networks) -> tuple[int, float]:
        _, chunk, context = QUALITY_MODES[self.quality]
        if chunk:
            return chunk, context
        # Süre parça boyuyla yaklaşık doğrusal artar: iki ölçümden hepsi tahmin edilir.
        small, large = 10, 22
        t_small, t_large = (measure_step(networks, c, context) for c in (small, large))
        slope = max(0.0, (t_large - t_small) / (large - small))
        for candidate in AUTO_CHUNKS:
            if t_small + slope * (candidate - small) <= TARGET_LOAD * candidate * 0.01:
                return candidate, context
        return AUTO_CHUNKS[-1], context

    def set_quality(self, quality: str) -> None:
        """Yeni kalite modu; ağlar yüklüyse arka planda yeniden yükleme gerekir."""
        if quality in QUALITY_MODES:
            self.quality = quality

    # ---------------------------------------------------------------- kontrol
    def set_params(self, params: VoiceParams) -> None:
        self.params = params
        self.chain.update(params)
        if self.engine is not None:
            self.engine.set_params(params.neural_params())

    def reset(self) -> None:
        with self._lock:
            if self.engine is not None:
                self.engine.reset()
            self._dry.reset()
            self.chain.reset()
            self._path = ""
            self.in_level = 0.0

    @property
    def neural_active(self) -> bool:
        return bool(self.params.voice) and not self.bypass

    @property
    def burst_samples(self) -> int:
        """Çıkışın bir seferde geldiği en büyük miktar; çalma tamponu buna göre ayarlanır."""
        return self.engine.chunk * FRAME if self.neural_active and self.engine else FRAME

    @property
    def latency_ms(self) -> float:
        if self.bypass:
            return 0.0
        if self.neural_active and self.engine:
            return self.engine.latency_samples / 48.0 + self.step_ms
        return DryPath.LATENCY / 48.0

    # ---------------------------------------------------------------- işleme
    def process(self, mono: np.ndarray) -> np.ndarray:
        block = np.asarray(mono, dtype=np.float32).reshape(-1)
        if block.size == 0:
            return block.copy()
        self.in_level = max(float(np.max(np.abs(block))), self.in_level * 0.9)
        with self._lock:
            out = self._route(block)
        if out.size == 0:
            return out
        if self._fade_in:      # yol değişince tıkırtı olmasın
            fade = min(FRAME, out.size)
            out = out.copy()
            out[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
            self._fade_in = False
        target = 0.0 if self.muted else 1.0
        if self._mute_gain != target or target == 0.0:
            out = out * np.linspace(self._mute_gain, target, out.size, dtype=np.float32)
            self._mute_gain = target
        return soft_ceiling(out)

    def _route(self, block: np.ndarray) -> np.ndarray:
        path = "raw" if self.bypass else "neural" if self.params.voice else "dry"
        if path != self._path:
            self._enter(path)
        if path == "raw":
            return block.copy()
        if path == "dry":
            out = self._dry.push(block, self.params.clean)
        elif self.engine is None:
            return np.zeros_like(block)
        else:
            out = self._convert(block)
        return self.chain.process(out) if out.size else out

    def _enter(self, path: str) -> None:
        if path == "neural" and self.engine is not None:
            self.engine.reset()
        elif path == "dry":
            self._dry.reset()
        self._path = path
        self._fade_in = True

    def _convert(self, block: np.ndarray) -> np.ndarray:
        engine = self.engine
        assert engine is not None
        if self._next_engine is not None:
            self._next_engine.continue_from(engine)
            engine = self.engine = self._next_engine
            self._next_engine, self.load, self.step_ms = None, 0.0, 0.0
        start = time.perf_counter()
        try:
            out = engine.push(block)
        except ModelError as exc:
            self.engine = None
            self.load_error = str(exc)
            if self.on_device_lost:
                self.on_device_lost(str(exc))
            return np.zeros_like(block)
        self.idle = engine.idle
        if out.size and not engine.idle:      # sessizlikte ağlar çalışmaz, süre sayılmaz
            step = (time.perf_counter() - start) * engine.chunk * FRAME / out.size
            self.step_ms += (0.2 if self.step_ms else 1.0) * (step * 1000.0 - self.step_ms)
            self.load += 0.2 * (step * 100.0 / engine.chunk - self.load)
            self._adapt(engine)
        return out

    @property
    def idle_hold(self) -> float:
        """Konuşma yokken sonucun bekletileceği süre (sn): parça konuşurkenkiyle aynı anda çıkar.

        Yoksa cümle başında parça hesap süresi kadar geç kalır, çalma tamponu boşalırdı.
        """
        engine = self.engine
        if engine is None or not self.neural_active or not self.idle:
            return 0.0
        return min(self.step_ms * 0.001, engine.chunk * 0.008)

    def _adapt(self, engine: NeuralEngine) -> None:
        """Otomatik modda parça boyunu canlı yüke uydurur: zorlanınca hemen uzatır, bilgisayar
        rahatlayınca (ör. açılış yoğunluğu, kapanan oyun) gecikmeyi geri düşürür."""
        if self.quality != "auto" or self._switching:
            return
        if self.load > OVERLOAD:
            self.grow_chunk()
            return
        shorter = self._chunk_for(engine, TARGET_LOAD - 0.04, AUTO_CHUNKS[0])
        self._calm = self._calm + 1 if shorter < engine.chunk else min(self._calm, 0)
        if self._calm >= CALM_STEPS:
            self._calm = 0
            self._switch_chunk(engine, shorter)

    def _chunk_for(self, engine: NeuralEngine, load: float, shortest: int) -> int:
        """Ölçülen süreye göre yükü `load` altında tutan en kısa parça."""
        for chunk in AUTO_CHUNKS:      # parça iki katına çıkınca süre ~%25 uzar
            step = self.step_ms * (0.75 + 0.25 * chunk / engine.chunk)
            if chunk >= shortest and step <= load * chunk * 10:
                return chunk
        return AUTO_CHUNKS[-1]

    def grow_chunk(self) -> bool:
        """Bilgisayar yetişemiyorsa (ör. ağır oyun) otomatik modda daha uzun parçaya geçer."""
        engine = self.engine
        if (self.quality != "auto" or engine is None or self._switching
                or engine.chunk >= AUTO_CHUNKS[-1]):
            return False
        self._calm = -5 * CALM_STEPS      # yük yeniden artabilir: kısaltmak için acele etme
        self._switch_chunk(engine, self._chunk_for(engine, 0.85, engine.chunk + 1))
        return True

    def _switch_chunk(self, engine: NeuralEngine, chunk: int) -> None:
        """Yeni motoru arka planda hazırlar; ses o sırada eskisiyle sürer, hiçbir şey atılmaz."""
        self._switching = True
        threading.Thread(target=self._prepare, args=(engine, chunk),
                         name="xyrox-chunk", daemon=True).start()

    def _prepare(self, current: NeuralEngine, chunk: int) -> None:
        try:
            engine = self._make_engine(Networks(self.folder, self.device), chunk,
                                       QUALITY_MODES["auto"][2])
            with self._lock:
                if self.engine is current:     # bu arada kullanıcı modu değiştirmediyse
                    self._next_engine = engine
        except ModelError:
            pass                               # eldeki motorla devam
        finally:
            self._switching = False


def measure_step(networks: Networks, chunk: int, context: float) -> float:
    """Bir parçanın hesap süresi (sn): sentetik sesle ısınma + ortanca."""
    engine = NeuralEngine(networks, chunk=chunk, context=context)
    engine.set_params(VoiceParams(voice="dogal_kadin").neural_params())
    t = np.arange(chunk * FRAME) / SAMPLE_RATE
    block = (0.1 * np.sign(np.sin(2 * np.pi * 120.0 * t))).astype(np.float32)
    times = []
    for i in range(7):
        start = time.perf_counter()
        engine.push(block)
        if i >= 2:
            times.append(time.perf_counter() - start)
    return float(np.median(times))
