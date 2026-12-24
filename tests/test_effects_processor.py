import time
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import SR, run_blocks, speech_like

from xyrox_voice.effects import OUTPUT_CEILING_DB, EffectChain, PeakLimiter
from xyrox_voice.neural import Networks
from xyrox_voice.params import VoiceParams
from xyrox_voice.presets import BUILTIN_PRESETS
from xyrox_voice.processor import CALM_STEPS, CEILING_MAX, VoiceProcessor, models_dir, soft_ceiling

needs_models = pytest.mark.skipif(not (models_dir() / "generator.onnx").is_file(),
                                  reason="models are not exported (tools/export_models.py)")


@pytest.fixture(scope="module")
def processor() -> VoiceProcessor:
    proc = VoiceProcessor("balanced")
    proc.load_models()
    return proc


@pytest.mark.parametrize("block", [1, 37, 480, 2048])
def test_limiter_never_exceeds_ceiling(block):
    rng = np.random.default_rng(block)
    x = (rng.normal(0, 0.6, SR) * np.repeat(rng.uniform(0.1, 4, SR // 480 + 1), 480)[:SR])
    lim = PeakLimiter(SR)
    y = run_blocks(lim.process, x.astype(np.float32), block)
    assert np.max(np.abs(y)) <= 10 ** (OUTPUT_CEILING_DB / 20) + 1e-6


def test_limiter_is_transparent_below_ceiling():
    x = (0.3 * np.sin(2 * np.pi * 440 * np.arange(SR) / SR)).astype(np.float32)
    lim = PeakLimiter(SR)
    y = run_blocks(lim.process, x)
    d = lim.latency_samples
    np.testing.assert_allclose(y[d:], x[:-d], atol=1e-6)


def test_soft_ceiling_bounds_and_passthrough():
    x = np.array([0.0, 0.5, -0.89, 1.5, -40.0], dtype=np.float32)
    y = soft_ceiling(x)
    assert np.max(np.abs(y)) <= CEILING_MAX
    np.testing.assert_allclose(y[:3], x[:3])


def test_chain_updates_in_place_when_structure_same():
    chain = EffectChain(SR)
    p = VoiceParams(reverb=0.3)
    chain.update(p)
    board_before = chain._board
    chain.update(p.with_value("reverb", 0.6))
    assert chain._board is board_before
    chain.update(p.with_value("drive", 10.0))
    assert chain._board is not board_before


@needs_models
@pytest.mark.parametrize("key", list(BUILTIN_PRESETS))
def test_every_preset_processes_cleanly(key, processor):
    processor.set_params(BUILTIN_PRESETS[key].params)
    processor.reset()
    y = run_blocks(processor.process, speech_like(120.0, 1.4))
    assert np.all(np.isfinite(y))
    assert np.max(np.abs(y)) <= 10 ** (OUTPUT_CEILING_DB / 20) + 1e-6
    assert np.sqrt(np.mean(y[SR // 2:] ** 2)) > 1e-3  # sessizleşmemeli


def test_real_voice_never_leaks_before_models_load():
    proc = VoiceProcessor()
    proc.set_params(BUILTIN_PRESETS["f_natural"].params)
    assert not run_blocks(proc.process, speech_like(120.0, 0.5)).any()


def test_mute_silences_output(voice120):
    proc = VoiceProcessor()
    proc.set_params(VoiceParams())
    proc.muted = True
    assert not run_blocks(proc.process, voice120)[480:].any()


def test_unknown_quality_is_ignored():
    proc = VoiceProcessor("bilinmeyen")
    assert proc.quality == "auto"
    proc.set_quality("fast")
    proc.set_quality("yok")
    assert proc.quality == "fast"


@needs_models
def test_overload_switches_to_a_longer_chunk_without_losing_audio():
    proc = VoiceProcessor("auto")
    networks = Networks(models_dir(), threads=4)
    proc.engine = proc._make_engine(networks, 10, 1.0)
    proc.set_params(VoiceParams(voice="dogal_kadin"))
    audio = speech_like(130.0, 4.0)
    proc.process(audio[:4800])
    proc.step_ms = 150.0                      # 100 ms'lik parça 150 ms sürüyor
    assert proc.grow_chunk() and not proc.grow_chunk()
    deadline = time.monotonic() + 30
    while proc._next_engine is None and time.monotonic() < deadline:
        time.sleep(0.05)
    out = proc.process(audio[4800:])
    assert proc.engine.chunk == 26            # %85 yükün altına indiren ilk boy
    assert out.size + proc.engine._pending.size == audio.size - 4800


@needs_models
def test_chunk_shrinks_back_once_the_computer_is_free(monkeypatch):
    proc = VoiceProcessor("auto")
    proc.engine = proc._make_engine(Networks(models_dir(), threads=4), 42, 2.0)
    engine, picked = proc.engine, []
    monkeypatch.setattr(proc, "_switch_chunk", lambda _engine, chunk: picked.append(chunk))
    proc.load, proc.step_ms = 0.4, 160.0
    for _ in range(CALM_STEPS - 1):
        proc._adapt(engine)
    assert not picked
    proc._adapt(engine)
    assert picked == [20]                      # 139 ms / 200 ms
    proc.grow_chunk()                          # yeni zorlandıysa hemen geri kısalmaz
    picked.clear()
    for _ in range(3 * CALM_STEPS):
        proc._adapt(engine)
    assert not picked


def test_idle_hold_never_exceeds_the_chunk():
    proc = VoiceProcessor()
    assert proc.idle_hold == 0.0
    proc.engine = SimpleNamespace(chunk=20)
    proc.params = VoiceParams(voice="dogal_kadin")
    proc.idle, proc.step_ms = True, 120.0
    assert proc.idle_hold == pytest.approx(0.12)
    proc.step_ms = 900.0
    assert proc.idle_hold == pytest.approx(0.16)
    proc.idle = False
    assert proc.idle_hold == 0.0
