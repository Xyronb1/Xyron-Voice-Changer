"""Tüm ses parametreleri: tek kaynak, sınırlar ve kaydırıcı tanımları burada."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from typing import Any

from .i18n import tr
from .neural import VOICES, NeuralParams


@dataclass(frozen=True)
class VoiceParams:
    # --- Ses kimliği (neural motor). Boş = kendi sesin, dönüştürme yapılmaz.
    voice: str = ""
    pitch: float = 0.0
    size: float = 0.0
    intonation: float = 1.0
    whisper: float = 0.0
    vibrato: float = 0.0
    vibrato_rate: float = 5.5
    clean: float = 0.5
    # --- Ton / EQ
    hpf: float = 70.0
    lpf: float = 20000.0
    bass: float = 0.0
    body: float = 0.0
    presence: float = 0.0
    air: float = 0.0
    # --- Karakter efektleri
    drive: float = 0.0
    bitcrush: float = 0.0
    chorus: float = 0.0
    phaser: float = 0.0
    delay: float = 0.0
    delay_time: float = 0.25
    delay_feedback: float = 0.3
    reverb: float = 0.0
    room: float = 0.4
    # --- Dinamik / çıkış
    comp: float = 0.35
    volume: float = 0.0

    def neural_params(self) -> NeuralParams:
        return NeuralParams(**{f.name: getattr(self, f.name) for f in fields(NeuralParams)})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> VoiceParams:
        """Bilinmeyen anahtarları atar, değerleri sınırlara kırpar (bozuk JSON'a dayanıklı)."""
        if not isinstance(data, dict) or not data:
            return cls()
        data = upgrade_legacy(data)
        values: dict[str, Any] = {}
        if data.get("voice") in VOICES:
            values["voice"] = data["voice"]
        for name in PARAM_SPECS:
            try:
                value = float(data[name])
                if value == value:  # NaN değil
                    values[name] = clamp_param(name, value)
            except (KeyError, TypeError, ValueError):
                continue
        return cls(**values)

    def with_value(self, name: str, value: float) -> VoiceParams:
        if name not in PARAM_SPECS:
            raise KeyError(name)
        return replace(self, **{name: clamp_param(name, float(value))})


def upgrade_legacy(data: dict[str, Any]) -> dict[str, Any]:
    """1.x profillerini çevirir: perde/formant kaydırma yerine en yakın gerçek ses seçilir."""
    if "formant" not in data:
        return data
    upgraded = {k: v for k, v in data.items() if k not in ("pitch", "formant", "vibrato")}
    try:
        formant, pitch = float(data["formant"]), float(data.get("pitch", 0.0))
    except (TypeError, ValueError):
        return upgraded
    if formant >= 6.0:
        upgraded["voice"] = "minik"
    elif formant >= 4.0:
        upgraded["voice"] = "kiz_cocuk"
    elif formant >= 1.5:
        upgraded["voice"] = "dogal_kadin"
    elif formant <= -1.0 or pitch <= -2.0:
        upgraded["voice"] = "kalin_erkek"
    return upgraded


# ad: (min, max, adım, etiket, birim)
PARAM_SPECS: dict[str, tuple[float, float, float, str, str]] = {
    "pitch": (-12.0, 12.0, 0.5, "Perde", "st"),
    "size": (-0.3, 0.4, 0.05, "Beden", "%±"),
    "intonation": (0.0, 2.0, 0.05, "Tonlama", "x"),
    "whisper": (0.0, 1.0, 1.0, "Fısıltı", "aç"),
    "vibrato": (0.0, 1.5, 0.05, "Titreme", "st"),
    "vibrato_rate": (1.0, 12.0, 0.1, "Titreme hızı", "Hz"),
    "clean": (0.0, 1.0, 0.01, "Gürültü engelleme", "%"),
    "hpf": (20.0, 1000.0, 1.0, "Alçak kesici", "Hz"),
    "lpf": (1000.0, 20000.0, 10.0, "Tiz kesici", "Hz"),
    "bass": (-12.0, 12.0, 0.1, "Bas", "dB"),
    "body": (-12.0, 12.0, 0.1, "Gövde", "dB"),
    "presence": (-12.0, 12.0, 0.1, "Netlik", "dB"),
    "air": (-12.0, 12.0, 0.1, "Parlaklık", "dB"),
    "drive": (0.0, 30.0, 0.1, "Distorsiyon", "dB"),
    "bitcrush": (0.0, 16.0, 1.0, "Dijital bozulma", "bit"),
    "chorus": (0.0, 1.0, 0.01, "Koro", "%"),
    "phaser": (0.0, 1.0, 0.01, "Dalgalanma", "%"),
    "delay": (0.0, 1.0, 0.01, "Eko", "%"),
    "delay_time": (0.02, 1.0, 0.01, "Eko süresi", "sn"),
    "delay_feedback": (0.0, 0.9, 0.01, "Eko tekrarı", "%"),
    "reverb": (0.0, 1.0, 0.01, "Yankı", "%"),
    "room": (0.0, 1.0, 0.01, "Oda boyutu", "%"),
    "comp": (0.0, 1.0, 0.01, "Kompresör", "%"),
    "volume": (-24.0, 12.0, 0.1, "Çıkış seviyesi", "dB"),
}


def clamp_param(name: str, value: float) -> float:
    lo, hi = PARAM_SPECS[name][:2]
    return min(hi, max(lo, value))


def format_param(name: str, value: float) -> str:
    """Kaydırıcı değerini birimiyle, arayüz dilinde yazar."""
    unit = PARAM_SPECS[name][4]
    if unit == "%":
        return f"{value * 100:.0f}%"
    if unit == "%±":
        return f"{value * 100:+.0f}%"
    if unit == "aç":
        return tr("Açık") if value >= 0.5 else tr("Kapalı")
    if unit == "st":
        return f"{value:+.1f} st"
    if unit == "dB":
        return f"{value:+.1f} dB"
    if unit == "Hz":
        return f"{value / 1000:.1f} kHz" if value >= 1000 else f"{value:.0f} Hz"
    if unit == "bit":
        return tr("Kapalı") if value < 1 else f"{value:.0f} bit"
    if unit == "sn":
        return f"{value * 1000:.0f} ms"
    return f"{value:.2f}×"
