"""Neural ses dönüştürme motoru: konuşanın sesini bükmez, aynı cümleyi başka bir sese söyletir.

Akış (her adımda `chunk` kare, 1 kare = 10 ms):
  1. İçerik ağı 16 kHz sesten "ne söylendiğini" çıkarır; kimin söylediği bilgisi elenir.
  2. Perde ağı konuşma melodisini ölçer; melodi hedef sesin perdesine taşınır.
  3. Üretici ağ bu içeriği ve melodiyi hedef kişinin sesiyle 48 kHz'de baştan üretir.
  4. Parçalar, uyarım fazı ve gizli gürültü ortak olduğu için duyulmadan birleştirilir.

Üretici ağa verilen her şey (faz, gürültü, perde) mutlak zamana bağlıdır. Ardışık iki parçanın
örtüşen kısmı bu sayede neredeyse aynı çıkar ve kısa bir çapraz geçiş yeter.
"""

from __future__ import annotations

import math
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .whisper import Whisperer

SAMPLE_RATE = 48000
FRAME = 480                 # 10 ms @ 48 kHz
FRAME16 = 160               # 10 ms @ 16 kHz
PITCH_HOP = 256             # perde ağının adımı (16 kHz)
F0_MIN, F0_MAX = 55.0, 1000.0
VOICED_THRESHOLD = 0.5
FADE = 4                    # parçalar arası çapraz geçiş (kare)
MARGIN_LEFT, MARGIN_RIGHT = 8, 5   # üretici ağın kenar etkisi için atılan kareler
DROP_LEFT, DROP_RIGHT = 7, 4       # bunların ağın kendi içinde, ilk katmandan sonra attıkları
HIDDEN_CHANNELS = 192
PITCH_CONTEXT = 35          # perde ağının geriye baktığı kare sayısı
HISTORY = 200               # üretici ağın dikkat katmanlarına verilen geçmiş (kare); kısalırsa kelimeler bozulur
FLOW_CONTEXT = 19           # akış katmanlarının geriye baktığı kare sayısı
LATENT_NOISE = 0.35         # düşükse daha temiz, yüksekse daha pürüzlü ses
LOUD_FRAME = 0.26           # üretilen sesin bu RMS üstü bastırılır
DEFAULT_SPEAKER_F0 = 125.0


@dataclass(frozen=True)
class Voice:
    """Bir ses kimliği: eğitim konuşmacılarının karışımı, doğal perdesi ve beden ölçeği.

    `size` > 1 ses yolunu kısaltır (çocuk), < 1 uzatır (dev). `blend` birkaç kişinin karışımıdır;
    böylece ortaya çıkan ses tek bir gerçek kişiye ait olmaz.
    """

    blend: tuple[tuple[int, float], ...]
    f0: float
    size: float = 1.0


@dataclass(frozen=True)
class NeuralParams:
    voice: str = ""
    pitch: float = 0.0          # hedef sesin doğal perdesine eklenen yarım ton
    size: float = 0.0           # sesin beden ölçeğine eklenen yüzde (-0.3..0.4)
    intonation: float = 1.0     # 0 = tekdüze, 1 = konuşanınki, >1 daha melodik
    whisper: float = 0.0        # >= 0.5 ise ses teli titreşimi yerine hava (whisper.py)
    vibrato: float = 0.0        # yarım ton
    vibrato_rate: float = 5.5   # Hz
    clean: float = 0.5          # 0..1 konuşma dışı sesleri susturma gücü


# Değerler ölçülerek seçildi: 109 eğitim konuşmacısının her birine aynı
# cümle okutulup ses yolu boyu (kadın/erkek farkının asıl kaynağı) ve kelime netliği ölçüldü.
VOICES: dict[str, Voice] = {
    # kadın
    "dogal_kadin": Voice(((13, 0.6), (42, 0.4)), 200.0),
    "genc_kadin": Voice(((35, 0.5), (38, 0.5)), 224.0, 1.05),
    "olgun_kadin": Voice(((42, 0.6), (62, 0.4)), 176.0),
    "kadife_kadin": Voice(((5, 0.6), (9, 0.4)), 184.0),
    "spiker_kadin": Voice(((94, 0.5), (102, 0.5)), 194.0),
    # erkek
    "dogal_erkek": Voice(((45, 0.6), (0, 0.4)), 114.0),
    "genc_erkek": Voice(((19, 0.6), (59, 0.4)), 134.0),
    "kalin_erkek": Voice(((53, 0.5), (17, 0.5)), 92.0),
    "bas_erkek": Voice(((17, 0.6), (12, 0.4)), 78.0, 0.95),
    "radyo_erkek": Voice(((45, 0.5), (17, 0.5)), 100.0),
    "yasli_erkek": Voice(((60, 0.6), (34, 0.4)), 116.0, 0.95),
    # çocuk
    "kiz_cocuk": Voice(((11, 0.6), (95, 0.4)), 285.0, 1.2),
    "erkek_cocuk": Voice(((38, 0.6), (10, 0.4)), 255.0, 1.2),
    "minik": Voice(((11, 0.7), (38, 0.3)), 330.0, 1.35),
    "ergen": Voice(((19, 0.5), (10, 0.5)), 168.0, 1.05),
    # karakter
    "anime": Voice(((11, 0.5), (38, 0.5)), 300.0, 1.1),
    "asistan": Voice(((94, 0.6), (13, 0.4)), 205.0),
    "robot": Voice(((45, 0.5), (53, 0.5)), 110.0),
    "iblis": Voice(((12, 0.5), (17, 0.5)), 72.0, 0.8),
    "dev": Voice(((12, 0.6), (2, 0.4)), 70.0, 0.75),
    "lord": Voice(((17, 0.6), (53, 0.4)), 82.0, 0.85),
    "sincap": Voice(((11, 0.6), (13, 0.4)), 400.0, 1.55),
    "uzayli": Voice(((38, 0.5), (12, 0.5)), 130.0, 1.3),
}


def coarse_pitch(f0: np.ndarray) -> np.ndarray:
    """Hz -> üretici ağın 1..255 mel perde sınıfı (sessiz kare = 1)."""
    lo, hi = 1127.0 * math.log(1 + 50.0 / 700.0), 1127.0 * math.log(1 + 1100.0 / 700.0)
    mel = 1127.0 * np.log1p(f0 / 700.0)
    return np.where(f0 > 0, np.clip(np.rint((mel - lo) * 254.0 / (hi - lo) + 1.0), 1, 255),
                    1).astype(np.int64)


class Decimator:
    """48 kHz -> 16 kHz akış dönüştürücü (doğrusal fazlı FIR, gecikme ~0.7 ms)."""

    TAPS = 63

    def __init__(self) -> None:
        n = np.arange(self.TAPS) - (self.TAPS - 1) / 2
        h = np.sinc(2 * 7400.0 / SAMPLE_RATE * n) * np.kaiser(self.TAPS, 7.0)
        self._h = (h / h.sum()).astype(np.float32)
        self.reset()

    def reset(self) -> None:
        self._hist = np.zeros(self.TAPS - 1, dtype=np.float32)

    def process(self, x: np.ndarray) -> np.ndarray:
        """Uzunluğu 3'ün katı olan bloğu alır, üçte birini döndürür."""
        joined = np.concatenate((self._hist, x))
        self._hist = joined[-(self.TAPS - 1):]
        return np.convolve(joined, self._h, "valid")[::3].astype(np.float32)


class RatioResampler:
    """Akışı `down/up` oranında kısaltır/uzatır (pencereli sinc). Beden ölçeği için kullanılır."""

    HALF = 16

    def __init__(self, up: int, down: int) -> None:
        self.up, self.down = up, down
        cutoff = min(1.0, up / down) * 0.96
        k = np.arange(-self.HALF + 1, self.HALF + 1)
        frac = np.arange(up)[:, None] / up
        t = k[None] - frac
        window = np.cos(np.clip(t / self.HALF, -1, 1) * math.pi / 2) ** 2
        table = cutoff * np.sinc(cutoff * t) * window
        self._table = table / table.sum(1, keepdims=True)
        self._hist = np.zeros(2 * self.HALF, dtype=np.float64)

    def process(self, x: np.ndarray) -> np.ndarray:
        """Uzunluğu `down`'ın katı olan bloktan tam olarak len*up/down örnek üretir."""
        joined = np.concatenate((self._hist, x))
        pos = np.arange(x.size * self.up // self.down) * self.down
        base, phase = pos // self.up, pos % self.up
        idx = base[:, None] + np.arange(1, 2 * self.HALF + 1)
        out = np.einsum("ij,ij->i", joined[idx], self._table[phase])
        self._hist = joined[-2 * self.HALF:]
        return out


class SpeechGate:
    """Konuşma yokken üretilen sesi susturur; gürültü tabanını kendisi öğrenir.

    Eşik tabana göredir ve kapanış geç gelir (hangover): kısık söylenen kelime başları, sonları
    ve sessiz harfler yutulmaz. Kapı konuşmadan ~50 ms önce açılır çünkü motor zaten ileriyi görür.
    """

    HANG_FRAMES, PRE_FRAMES = 28, 5
    ABS_FLOOR_DB = -72.0

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._recent: deque[float] = deque(maxlen=300)
        self._smooth = -90.0
        self._hang = 0
        self.floor_db = self.ABS_FLOOR_DB

    def push(self, frames: np.ndarray, strength: float) -> np.ndarray:
        """[n, örnek] boyutlu 10 ms'lik kareler için konuşma var/yok kararı döndürür."""
        db = 10.0 * np.log10(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-10)
        active = np.zeros(db.size, dtype=bool)
        for i, level in enumerate(db):
            self._smooth += (level - self._smooth) * (0.7 if level > self._smooth else 0.35)
            self._recent.append(self._smooth)
            quiet = float(np.partition(np.fromiter(self._recent, float), len(self._recent) // 12)
                          [len(self._recent) // 12]) if len(self._recent) >= 12 else -90.0
            self.floor_db = min(-38.0, max(self.ABS_FLOOR_DB, quiet))
            if self._smooth > self.floor_db + 5.0 + 8.0 * strength:
                self._hang = self.HANG_FRAMES
            else:
                self._hang = max(0, self._hang - 1)
            active[i] = self._hang > 0
        return active


class SpeakerPitch:
    """Konuşanın ortalama perdesini (log Hz) öğrenir: hedef sese ne kadar taşınacağını belirler."""

    def __init__(self, start_hz: float = DEFAULT_SPEAKER_F0) -> None:
        self._values: deque[float] = deque(maxlen=1200)   # ~12 sn sesli konuşma
        self._prior = math.log(start_hz)
        self.log_mean = self._prior

    @property
    def hz(self) -> float:
        return math.exp(self.log_mean)

    def update(self, voiced_log_f0: np.ndarray) -> float:
        if voiced_log_f0.size:
            self._values.extend(voiced_log_f0.tolist())
        if len(self._values) >= 10:
            weight = min(1.0, len(self._values) / 80.0)
            target = (1 - weight) * self._prior + weight * float(np.median(self._values))
            # İlk saniyede hızlı, sonra yavaş: cümle ortasında perde kayması duyulmaz.
            speed = 0.6 if len(self._values) < 200 else 0.12
            self.log_mean += (target - self.log_mean) * speed
        return self.log_mean


class ModelError(RuntimeError):
    """Ağlar yüklenemedi veya aygıt yanıt vermeyi kesti."""


class Networks:
    """Üç ONNX ağını seçilen aygıtta tutar. Şekiller sabittir: aygıtta yeniden derleme olmaz."""

    FILES = ("content.onnx", "generator.onnx", "pitch.onnx", "speakers.npy", "primer.npy")

    def __init__(self, folder: Path, device: str = "cpu", threads: int = 0) -> None:
        missing = [n for n in self.FILES if not (folder / n).is_file()]
        if missing:
            raise ModelError(f"missing model files: {', '.join(missing)}")
        self.folder, self.device = folder, device
        self.threads = threads or default_threads()
        self.speakers = np.load(folder / "speakers.npy").astype(np.float32)
        self.primer = np.load(folder / "primer.npy").astype(np.float32) / 32768.0
        self._pitch = self._open("pitch.onnx", {}, device="cpu", threads=1)
        self._content = self._generator = None
        self._helper = ThreadPoolExecutor(1, thread_name_prefix="xyrox-pitch")
        self._shape: tuple[int, ...] = ()

    def _open(self, name: str, dims: dict[str, int], device: str = "", threads: int = 0):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.log_severity_level = 3
        # Bekleyen iş parçacıkları boşa dönmesin: oyun açıkken işlemciyi meşgul etmez.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        for key, value in dims.items():
            options.add_free_dimension_override_by_name(key, value)
        providers: list = ["CPUExecutionProvider"]
        if (device or self.device) == "gpu":
            options.enable_mem_pattern = False
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            providers.insert(0, ("DmlExecutionProvider", {
                "performance_preference": "high_performance", "device_filter": "gpu"}))
        options.intra_op_num_threads = threads or self.threads
        try:
            return ort.InferenceSession(str(self.folder / name), options, providers=providers)
        except Exception as exc:
            raise ModelError(_error_text(exc)) from exc

    def prepare(self, content_frames: int, total: int, flow: int, decode: int) -> None:
        """Ağları verilen pencere boyları için (yeniden) açar."""
        shape = (content_frames, total, flow, decode)
        if shape == self._shape:
            return
        if self._content is None or not self._shape or self._shape[0] != content_frames:
            # 8 bitlik ağ işlemci içindir; ekran kartı seçiliyken de orada çalışır.
            self._content = self._open("content.onnx", {
                "N": content_frames * 320 + 80, "P": content_frames}, device="cpu")
        self._generator = self._open("generator.onnx", {"T": total, "F": flow, "S": decode * FRAME})
        self._shape = shape

    def content(self, audio16: np.ndarray) -> np.ndarray:
        return self._run(self._content, {"audio": audio16[None]})

    def pitch(self, audio16: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        hz, confidence = self._run(self._pitch, {
            "audio": audio16[None], "fmin": np.array(F0_MIN, np.float32),
            "fmax": np.array(F0_MAX, np.float32)}, ["pitch", "confidence"])
        return hz[0], confidence[0]

    def pitch_soon(self, audio16: np.ndarray) -> Future[tuple[np.ndarray, np.ndarray]]:
        return self._helper.submit(self.pitch, audio16)

    def generate(self, **inputs: np.ndarray) -> np.ndarray:
        return self._run(self._generator, inputs)[0, 0]

    @staticmethod
    def _run(session, inputs: dict[str, np.ndarray], outputs: list[str] | None = None):
        try:
            result = session.run(outputs, inputs)
        except Exception as exc:   # sürücü sıfırlandıysa buraya düşer
            raise ModelError(_error_text(exc)) from exc
        return result if outputs else result[0]


def _error_text(exc: Exception) -> str:
    if isinstance(exc, UnicodeDecodeError):   # Windows hata metni yerel kod sayfasıyla gelebiliyor
        return exc.object.decode("cp1254", "replace").strip()[-160:]
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0][:200]


def default_threads() -> int:
    """Sese yetecek kadar, oyuna yer bırakacak kadar çekirdek."""
    import os
    return max(2, min(8, (os.cpu_count() or 4) // 2))


def _tail_index(size: int, old_size: int, step: float) -> np.ndarray:
    """Sonları aynı ana denk gelen iki dizide, yeninin her karesinin eskideki yeri."""
    back = (np.arange(size) - size + 0.5) * step
    return np.clip(old_size + back, 0, old_size - 1).astype(int)


class NeuralEngine:
    """48 kHz mono akış. `push` hazır olan kadar örnek döndürür (parça dolana dek boş)."""

    def __init__(self, networks: Networks, chunk: int = 20, context: float = 2.0,
                 speaker_f0: float = DEFAULT_SPEAKER_F0, seed: int = 7) -> None:
        if chunk < 8 or chunk % 2:
            raise ValueError("chunk must be an even number of frames, at least 8")
        self.net = networks
        self.chunk = chunk
        self.params = NeuralParams()
        self.speaker = SpeakerPitch(speaker_f0)
        self._rng = np.random.default_rng(seed)
        self.live = chunk + FADE + MARGIN_RIGHT + MARGIN_LEFT
        self.live += self.live % 2                          # içeriği her adımda yenilenen kareler
        self.window = self.live + PITCH_CONTEXT + PITCH_CONTEXT % 2   # canlı giriş kareleri (10 ms)
        self.past = self.live + HISTORY                     # üretici ağın gördüğü kareler
        self.memory = 2 * int(round(context * 50))          # önceki konuşmadan hatırlanan kareler
        self.scale = chunk                        # parça başına üretilen kare (= chunk * size)
        self._pending = np.zeros(0, dtype=np.float32)
        self.reset()

    # ------------------------------------------------------------------ durum
    @property
    def latency_samples(self) -> int:
        """Parça + ileri bakış; hesap süresi hariç."""
        ahead = (FADE + MARGIN_RIGHT) * FRAME * self.chunk / self.scale
        return int(self.chunk * FRAME + ahead)

    def set_params(self, params: NeuralParams) -> None:
        self.params = params

    def reset(self) -> None:
        self._pending = np.zeros(0, dtype=np.float32)
        self._decimator = Decimator()
        self._audio16 = np.zeros(self.window * FRAME16 + 80, dtype=np.float32)
        # Son konuşma: sessizlikten sonraki ilk kelimede ağın dayanacağı bağlam. Uygulama yeni
        # açıldıysa yerleşik (sentetik) örnekle başlar, konuşuldukça kullanıcının sesiyle dolar.
        need = self.memory * FRAME16
        self._speech = np.tile(self.net.primer, math.ceil(need / self.net.primer.size))[-need:]
        self._gate = SpeechGate()
        self._active = np.zeros(self.window, dtype=bool)
        self._level = np.zeros(self.window)
        self._vibrato_phase = 0.0
        self._gain = 0.0
        self._ratio: float | None = None
        self._whisperer = Whisperer()
        self._phone: np.ndarray | None = None      # geçmişin içeriği: yeniden hesaplanmaz, saklanır
        self._f0 = np.zeros(0)
        self.idle = True          # son adımda konuşma yoktu, ağlar çalışmadı
        self._setup_scale(self.scale)

    def continue_from(self, old: NeuralEngine) -> None:
        """Başka parça boylu motorun kaldığı yerden sürer: geçiş sırasında kelime kaybolmaz."""
        self.params, self.speaker = old.params, old.speaker
        self._setup_scale(self._wanted_scale())
        for name in ("_pending", "_decimator", "_gate", "_whisperer", "_vibrato_phase", "_phase",
                     "_gain", "_ratio", "_tail", "idle"):
            setattr(self, name, getattr(old, name))
        for name in ("_audio16", "_active", "_level", "_speech", "_source"):   # sonları aynı an
            mine, theirs = getattr(self, name), getattr(old, name)
            n = min(mine.size, theirs.size)
            mine[mine.size - n:] = theirs[theirs.size - n:]
        if self.live < old.live:      # iki canlı bölümün farkı da konuşma belleğine girer
            between = slice(old.window - old.live, old.window - self.live)
            frames = old._audio16[80:].reshape(-1, FRAME16)[between]
            spoken = frames[old._open_frames()[between]].reshape(-1)
            self._speech = np.concatenate((self._speech, spoken))[-self.memory * FRAME16:]
        at = _tail_index(self.gen_total, old.gen_total, old.scale / old.chunk
                         * self.chunk / self.scale)
        self._f0 = old._f0[at] * (old.scale / old.chunk * self.chunk / self.scale)
        if old._phone is not None:
            self._phone = old._phone[_tail_index(self.past // 2, old.past // 2, 1.0)]
        if self._resampler is not None and old._resampler is not None:
            self._resampler._hist = old._resampler._hist

    def _setup_scale(self, scale: int) -> None:
        """Beden ölçeği değişince üretici tarafın tamponlarını yeni zaman ölçeğine kurar."""
        old_f0, old_scale = self._f0, self.scale
        self.scale = scale
        self.gen_total = math.ceil(self.past * scale / self.chunk)
        self.decode = scale + FADE + MARGIN_LEFT + MARGIN_RIGHT
        self.flow = min(self.gen_total, self.decode + FLOW_CONTEXT)
        self._f0 = np.zeros(self.gen_total)
        if old_f0.size:       # perde geçmişi yeni zaman ölçeğine taşınır, içerikle eşleşmesi bozulmaz
            self._f0 = old_f0[_tail_index(self.gen_total, old_f0.size, old_scale / scale)]
            self._f0 = self._f0 * (old_scale / scale)
        self._phase = 0.0
        self._source = np.zeros(self.decode * FRAME)
        self._noise = self._rng.standard_normal((HIDDEN_CHANNELS, self.flow)).astype(np.float32)
        self._tail = np.zeros(FADE * FRAME)
        divisor = math.gcd(self.chunk, scale)
        self._resampler = (None if scale == self.chunk else
                           RatioResampler(self.chunk // divisor, scale // divisor))
        self.net.prepare((self.live + self.memory) // 2, self.gen_total, self.flow, self.decode)

    # ------------------------------------------------------------------ akış
    def push(self, block: np.ndarray) -> np.ndarray:
        self._pending = np.concatenate((self._pending, np.asarray(block, np.float32).reshape(-1)))
        need = self.chunk * FRAME
        out = []
        while self._pending.size >= need:
            out.append(self._step(self._pending[:need]))
            self._pending = self._pending[need:]
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)

    def _wanted_scale(self) -> int:
        size = VOICES[self.params.voice].size * (1.0 + self.params.size)
        return max(8, int(round(self.chunk * min(1.6, max(0.6, size)))))

    def _step(self, block: np.ndarray) -> np.ndarray:
        voice = VOICES[self.params.voice]
        scale = self._wanted_scale()
        if scale != self.scale:
            self._setup_scale(scale)

        fresh = self._decimator.process(block)
        self._remember_speech(fresh.size)
        self._audio16 = np.concatenate((self._audio16[fresh.size:], fresh))
        frames = fresh.reshape(self.chunk, FRAME16)
        self._active = np.concatenate((self._active[self.chunk:], self._gate.push(frames, self.params.clean)))
        self._level = np.concatenate((self._level[self.chunk:],
                                      np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))))
        self.idle = not self._active.any()
        if self.idle:
            return self._silent_step()

        pitch = self.net.pitch_soon(self._audio16)      # içerik ağıyla aynı anda hesaplanır
        phone = self._update_content()
        log_f0, voiced = self._read_pitch(*pitch.result())
        self._advance_source(voice, log_f0, voiced)
        audio = self._generate(voice, phone)

        start = (MARGIN_LEFT - DROP_LEFT) * FRAME
        piece = audio[start:start + (scale + FADE) * FRAME].astype(np.float64)
        fade = FADE * FRAME
        ramp = np.sin(np.linspace(0, math.pi / 2, fade, endpoint=False)) ** 2
        piece[:fade] = piece[:fade] * ramp + self._tail * (1.0 - ramp)
        self._tail = piece[-fade:].copy()
        body = piece[:scale * FRAME]
        if self._resampler is not None:
            body = self._resampler.process(body)
        return self._finish(body)

    def _finish(self, body: np.ndarray) -> np.ndarray:
        out = self._shape_level(body)
        return self._whisperer.process(out) if self.params.whisper >= 0.5 else out

    def _silent_step(self) -> np.ndarray:
        """Konuşma yok: ağları hiç çalıştırma (işlemci boşta kalır), zamanı ilerlet.

        İçerik ve perde geçmişi durur: aradan sonraki ilk kelime önceki konuşmaya dayanır.
        """
        self._source = np.zeros_like(self._source)
        body = self._tail * np.linspace(1.0, 0.0, self._tail.size)
        padded = np.zeros(self.scale * FRAME)
        padded[:body.size] = body
        self._tail = np.zeros_like(self._tail)
        if self._resampler is not None:
            padded = self._resampler.process(padded)
        return self._finish(padded)

    # ------------------------------------------------------------------ perde
    def _read_pitch(self, hz: np.ndarray, confidence: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Penceredeki her 10 ms kare için log perde ve sesli/sessiz kararı."""
        times = np.arange(hz.size) * PITCH_HOP / 16000.0
        grid = (np.arange(self.window) + 0.5) * 0.01
        good = confidence >= VOICED_THRESHOLD
        if not good.any():
            return np.zeros(self.window), np.zeros(self.window, dtype=bool)
        log_f0 = np.interp(grid, times[good], np.log(hz[good]))
        voiced = np.interp(grid, times, confidence) >= VOICED_THRESHOLD
        recent = slice(self.window - self.chunk - FADE - MARGIN_RIGHT, self.window - MARGIN_RIGHT)
        self.speaker.update(log_f0[recent][voiced[recent]])
        return log_f0, voiced

    def _target_pitch(self, voice: Voice, log_f0: np.ndarray, voiced: np.ndarray) -> np.ndarray:
        """Konuşanın melodisini hedef sesin perdesine taşır (üretici karelerinde, Hz; 0 = sessiz)."""
        p = self.params
        pos = (np.arange(self.gen_total) - self.gen_total + 0.5) * self.chunk / self.scale
        idx = np.clip(self.window + pos, 0, self.window - 1)
        melody = np.interp(idx, np.arange(self.window) + 0.5, log_f0) - self.speaker.log_mean
        # Aşırı sıçramalar (kahkaha, ölçüm hatası) yumuşakça sınırlanır; ses çatlamaz.
        melody = 0.75 * np.tanh(melody * p.intonation / 0.75)
        base = math.log(voice.f0) + p.pitch * math.log(2.0) / 12.0
        out = np.exp(base + melody)
        out[~voiced[idx.astype(int)]] = 0.0
        return np.where(out > 0, np.clip(out, 50.0, 1050.0), 0.0) * (self.chunk / self.scale)

    def _advance_source(self, voice: Voice, log_f0: np.ndarray, voiced: np.ndarray) -> None:
        """Yeni kareler için uyarım üretir. Daha önce çalınmış kareler dondurulur: faz atlamaz."""
        scale, p = self.scale, self.params
        target = self._target_pitch(voice, log_f0, voiced)
        frozen = np.concatenate((self._f0[scale:], np.zeros(scale)))
        fresh = scale + MARGIN_RIGHT        # sondaki kareler: ileri bakış geldikçe yeniden ölçülür
        frozen[-fresh:] = target[-fresh:]
        if p.vibrato > 0.01:
            step = 2 * math.pi * p.vibrato_rate * 0.01 * self.chunk / scale
            wobble = np.sin(self._vibrato_phase + step * np.arange(fresh))
            frozen[-fresh:] *= 2.0 ** (p.vibrato * wobble / 12.0)
            self._vibrato_phase = (self._vibrato_phase + step * scale) % (2 * math.pi)
        self._f0 = frozen

        hz = np.repeat(frozen[-fresh:], FRAME)
        phase = self._phase + 2 * math.pi * np.cumsum(hz) / SAMPLE_RATE
        self._phase = float(phase[scale * FRAME - 1] % (2 * math.pi))
        noise = self._rng.standard_normal(hz.size)
        wave = np.where(hz > 0, 0.1 * np.sin(phase) + 0.003 * noise, noise / 30.0)
        self._source = np.concatenate((self._source[scale * FRAME:],
                                       np.zeros(scale * FRAME)))
        self._source[-wave.size:] = wave
        self._noise = np.concatenate((self._noise[:, scale:], self._rng.standard_normal(
            (HIDDEN_CHANNELS, min(scale, self.flow))).astype(np.float32)), axis=1)[:, -self.flow:]

    # ------------------------------------------------------------------ üretim
    def identity(self, voice: Voice) -> np.ndarray:
        mix = sum(w * self.net.speakers[i] for i, w in voice.blend)
        # Karışım vektörü kısalır; ağın gördüğü uzunluğa geri getir (ses donuklaşmasın).
        length = sum(w * float(np.linalg.norm(self.net.speakers[i])) for i, w in voice.blend)
        return (mix * length / (np.linalg.norm(mix) + 1e-9)).astype(np.float32)

    def _open_frames(self) -> np.ndarray:
        """Konuşma kareleri; kelimenin ilk sesi kaçmasın diye birkaç kare önceden açılır."""
        pre = SpeechGate.PRE_FRAMES
        padded = np.concatenate((self._active, np.zeros(pre, dtype=bool)))
        return np.lib.stride_tricks.sliding_window_view(padded, pre + 1).any(axis=1)

    def _remember_speech(self, leaving: int) -> None:
        """Canlı bölümden çıkmak üzere olan konuşma karelerini belleğe ekler (sessizlik eklenmez)."""
        first = self.window - self.live
        frames = self._audio16[first * FRAME16:][:leaving].reshape(-1, FRAME16)
        spoken = frames[self._open_frames()[first:first + frames.shape[0]]].reshape(-1)
        if spoken.size:
            self._speech = np.concatenate((self._speech, spoken))[-self.memory * FRAME16:]

    def _speech_only(self) -> np.ndarray:
        """Önceki konuşma + canlı bölüm, konuşma araları sıfırlanmış. Ağ sesi pencere istatistiğiyle ölçekler;
        aradaki mikrofon gürültüsü bu ölçeği bozup kelimeleri bulanıklaştırıyordu."""
        mask = self._open_frames()[-self.live:].astype(np.float32)
        audio = self._audio16[-(self.live * FRAME16 + 80):]
        x = np.arange(audio.size) / FRAME16 - 0.5
        live = audio * np.interp(x, np.arange(mask.size), mask).astype(np.float32)
        return np.concatenate((self._speech, live))

    def _update_content(self) -> np.ndarray:
        """Canlı bölümün içeriğini hesaplar, öncesini saklanan geçmişten verir ([past / 2, 768])."""
        fresh = self.net.content(self._speech_only())[0, self.memory // 2:]
        if self._phone is None:
            self._phone = np.repeat(fresh[:1], self.past // 2, axis=0)
        self._phone = np.concatenate((self._phone[self.chunk // 2:], fresh[:self.chunk // 2]))
        self._phone[-fresh.shape[0]:] = fresh
        return self._phone

    def _generate(self, voice: Voice, phone: np.ndarray) -> np.ndarray:
        pos = (np.arange(self.gen_total) - self.gen_total + 0.5) * self.chunk / self.scale
        idx = np.clip((self.past + pos) / 2.0, 0, phone.shape[0] - 1).astype(int)
        return self.net.generate(
            phone=phone[None, idx], pitch=coarse_pitch(self._f0)[None],
            noise=LATENT_NOISE * self._noise[None],
            source=self._source[None, None].astype(np.float32),
            voice=self.identity(voice).reshape(1, -1, 1))

    def _shape_level(self, body: np.ndarray) -> np.ndarray:
        """Konuşma dışını susturur, konuşanın vurgusunu (bağırma/kısık) kısmen geri verir."""
        ahead = int(round((FADE + MARGIN_RIGHT) * self.chunk / self.scale))
        end = self.window - ahead
        span = slice(end - self.chunk, end)
        active = self._open_frames()[span]
        kernel = np.ones(5) / 5.0
        source = np.convolve(self._level, kernel, "same")[span]
        made = np.convolve(np.sqrt(np.mean(body.reshape(self.chunk, FRAME) ** 2, axis=1)), kernel,
                           "same") + 1e-4
        ratio = np.log((source + 1e-4) / made)
        if active.any():      # iki sesin olağan seviye farkı; sadece bundan sapma düzeltilir
            typical = float(np.median(ratio[active]))
            self._ratio = typical if self._ratio is None else (
                self._ratio + 0.15 * (typical - self._ratio))
        accent = np.exp(np.clip(0.5 * (ratio - (self._ratio or 0.0)), -0.9, 0.35))
        accent *= np.minimum(1.0, (LOUD_FRAME / made) ** 0.7)     # tek tük patlayan heceler
        targets = np.where(active, accent, 0.0)
        gains = np.empty(self.chunk + 1)
        gains[0] = self._gain
        for i, target in enumerate(targets):     # hızlı açılış, yumuşak kapanış
            gains[i + 1] = gains[i] + (target - gains[i]) * (0.65 if target > gains[i] else 0.22)
        self._gain = float(gains[-1])
        curve = np.interp(np.arange(body.size) / FRAME, np.arange(self.chunk + 1), gains)
        return (body * curve).astype(np.float32)

