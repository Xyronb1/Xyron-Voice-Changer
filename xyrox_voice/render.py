"""Ses dosyasını canlı yolla aynı motordan geçirir (wav/flac/mp3 -> wav)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
from pedalboard.io import AudioFile

from .params import VoiceParams
from .processor import DryPath, VoiceProcessor

RENDER_RATE = 48000
RENDER_QUALITY = "quality"
BLOCK = 480
TARGET_PEAK = 0.5


def load_mono(path: Path, sample_rate: int = RENDER_RATE) -> np.ndarray:
    with AudioFile(str(path)).resampled_to(sample_rate) as f:
        audio = f.read(f.frames)
    return audio.mean(axis=0).astype(np.float32) if audio.ndim == 2 else audio.astype(np.float32)


def process_array(audio: np.ndarray, params: VoiceParams, processor: VoiceProcessor | None = None,
                  progress: Callable[[float], None] | None = None) -> np.ndarray:
    """Diziyi baştan sona işler, gecikmeyi telafi eder. Uzunluk: girdi + efekt kuyruğu."""
    proc = processor or VoiceProcessor(RENDER_QUALITY)
    if params.voice and not proc.ready:
        proc.load_models()
    proc.set_params(params)
    proc.reset()
    # Kısık kayıtlar da ağın alıştığı seviyede girsin.
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    source = audio * (TARGET_PEAK / peak) if params.voice and peak > 1e-4 else audio
    tail = int(RENDER_RATE * (0.4 + 1.5 * params.reverb + 2.0 * params.delay))
    if proc.neural_active and proc.engine:
        guess = 2 * proc.engine.chunk * BLOCK
    else:
        guess = DryPath.LATENCY
    padded = np.concatenate((source.astype(np.float32), np.zeros(guess + tail, np.float32)))
    parts = []
    for start in range(0, padded.size, BLOCK):
        parts.append(proc.process(padded[start:start + BLOCK]))
        if progress and start % (BLOCK * 25) == 0:
            progress(start / padded.size)
    out = np.concatenate(parts)
    skip = (proc.engine.latency_samples - proc.engine.chunk * BLOCK
            if proc.neural_active and proc.engine else DryPath.LATENCY - BLOCK)
    return out[skip:skip + audio.size + tail]


def render_file(src: Path, dst: Path, params: VoiceParams,
                processor: VoiceProcessor | None = None,
                progress: Callable[[float], None] | None = None) -> float:
    """Dosyayı işler ve 24-bit WAV yazar. Süreyi (sn) döndürür."""
    audio = load_mono(src)
    out = process_array(audio, params, processor, progress)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with AudioFile(str(dst), "w", RENDER_RATE, 1, bit_depth=24) as f:
        f.write(out.reshape(1, -1))
    return audio.size / RENDER_RATE
