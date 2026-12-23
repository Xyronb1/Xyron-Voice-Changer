"""Hafif spektral gürültü azaltma (fan, uğultu, elektrik sesi). Konuşmayı asla tamamen kesmez."""

from __future__ import annotations

import numpy as np

N_FFT, HOP = 1024, 256
SMOOTH_PRIOR = 0.96
MAX_REDUCTION_DB = 18.0


class Denoiser:
    """48 kHz mono akış, giriş ve çıkış uzunluğu eşittir (gecikme 1024 örnek, ~21 ms).

    Gürültü tabanı her frekansın son ~1.5 sn'deki en düşük seviyesinden öğrenilir. Kazanç
    `MAX_REDUCTION_DB`'nin altına inmediği için zayıf sesli harfler yutulmaz.
    """

    LATENCY = N_FFT

    def __init__(self) -> None:
        self._window = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT))
        self._norm = 1.0 / (np.sum(self._window ** 2) / HOP)
        self.reset()

    def reset(self) -> None:
        self._frame = np.zeros(N_FFT)
        self._ola = np.zeros(N_FFT)
        self._pending = np.zeros(0, dtype=np.float32)
        self._queue = np.zeros(HOP, dtype=np.float32)
        self._smooth: np.ndarray | None = None
        self._minima = np.full((6, N_FFT // 2 + 1), np.inf)
        self._count = 0
        self._clean = np.zeros(N_FFT // 2 + 1)

    def process(self, x: np.ndarray, strength: float) -> np.ndarray:
        data = np.concatenate((self._pending, x))
        out = [self._queue]
        for start in range(0, data.size - HOP + 1, HOP):
            out.append(self._hop(data[start:start + HOP], strength))
        self._pending = data[data.size // HOP * HOP:]
        joined = np.concatenate(out)
        self._queue = joined[x.size:]
        return joined[:x.size].astype(np.float32)

    def _hop(self, chunk: np.ndarray, strength: float) -> np.ndarray:
        self._frame = np.concatenate((self._frame[HOP:], chunk))
        spec = np.fft.rfft(self._frame * self._window)
        spec *= self._gain(np.abs(spec) ** 2, strength)
        self._ola += np.fft.irfft(spec, N_FFT) * self._window * self._norm
        out = self._ola[:HOP].astype(np.float32)
        self._ola = np.concatenate((self._ola[HOP:], np.zeros(HOP)))
        return out

    def _gain(self, power: np.ndarray, strength: float) -> np.ndarray | float:
        self._smooth = power if self._smooth is None else 0.85 * self._smooth + 0.15 * power
        # Kayan minimum: 6 alt pencere (~0.25 sn'lik); sürekli konuşma tabanı yükseltemez.
        if self._count % 48 == 0:
            self._minima = np.roll(self._minima, 1, axis=0)
            self._minima[0] = np.inf
        self._minima[0] = np.minimum(self._minima[0], self._smooth)
        self._count += 1
        noise = 1.8 * self._minima.min(axis=0) + 1e-9
        if strength < 0.01:
            return 1.0
        prior = SMOOTH_PRIOR * self._clean / noise + (1 - SMOOTH_PRIOR) * np.maximum(
            power / noise - 1.0, 0.0)
        floor = 10.0 ** (-MAX_REDUCTION_DB * strength / 20.0)
        gain = np.maximum(prior / (0.6 + prior), floor)
        self._clean = gain * gain * power
        padded = np.pad(gain, 1, mode="edge")
        return 0.25 * padded[:-2] + 0.5 * gain + 0.25 * padded[2:]
