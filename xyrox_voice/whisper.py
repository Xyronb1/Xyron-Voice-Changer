"""Fısıltı: üretilen sesin ağız şeklini korur, ses tellerinin titreşimini hava gürültüsüyle değiştirir."""

from __future__ import annotations

import numpy as np

N_FFT, HOP = 1024, 256
ENVELOPE_COEFS = 44         # ~0.9 ms: formantları izler, tek tek harmonikleri izlemez


class Whisperer:
    """48 kHz mono akış; giriş ve çıkış uzunluğu eşittir (gecikme 1024 örnek)."""

    LATENCY = N_FFT

    def __init__(self, seed: int = 3) -> None:
        self._window = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT))
        self._norm = 1.0 / (np.sum(self._window ** 2) / HOP)
        freqs = np.fft.rfftfreq(N_FFT, 1 / 48000)
        # Fısıltıda ses teli enerjisi yoktur: 500 Hz altı zayıf, 2-6 kHz belirgindir.
        self._tilt = (freqs ** 2 / (freqs ** 2 + 550.0 ** 2)) * (1.0 + 0.9 * np.clip(
            (freqs - 1200.0) / 2500.0, 0.0, 1.0))
        self._lifter = 0.5 + 0.5 * np.cos(np.pi * np.arange(ENVELOPE_COEFS) / ENVELOPE_COEFS)
        self._rng = np.random.default_rng(seed)
        self.reset()

    def reset(self) -> None:
        self._frame, self._ola = np.zeros(N_FFT), np.zeros(N_FFT)
        self._pending = np.zeros(0, dtype=np.float32)
        self._queue = np.zeros(HOP, dtype=np.float32)

    def process(self, x: np.ndarray) -> np.ndarray:
        data = np.concatenate((self._pending, x))
        out = [self._queue]
        for start in range(0, data.size - HOP + 1, HOP):
            out.append(self._hop(data[start:start + HOP]))
        self._pending = data[data.size // HOP * HOP:]
        joined = np.concatenate(out)
        self._queue = joined[x.size:]
        return joined[:x.size].astype(np.float32)

    def _hop(self, chunk: np.ndarray) -> np.ndarray:
        self._frame = np.concatenate((self._frame[HOP:], chunk))
        mag = np.abs(np.fft.rfft(self._frame * self._window))
        if mag.max() > 1e-6:
            cep = np.fft.irfft(np.log(mag + 1e-6))
            cep[:ENVELOPE_COEFS] *= self._lifter
            cep[ENVELOPE_COEFS:N_FFT - ENVELOPE_COEFS + 1] = 0.0
            cep[N_FFT - ENVELOPE_COEFS + 1:] *= self._lifter[1:][::-1]
            envelope = np.exp(np.fft.rfft(cep).real) * self._tilt
            air = np.fft.rfft(self._rng.standard_normal(N_FFT) * self._window) / np.sqrt(N_FFT / 2)
            self._ola += np.fft.irfft(envelope * air, N_FFT) * self._window * self._norm
        out = self._ola[:HOP].astype(np.float32)
        self._ola = np.concatenate((self._ola[HOP:], np.zeros(HOP)))
        return out
