"""Neural motorun testleri: gerçek ağlarla, kısa sentetik konuşma üzerinde (sadece işlemci)."""

import numpy as np
import pytest
from conftest import SR, speech_like

from xyrox_voice import neural
from xyrox_voice.neural import (
    FRAME,
    VOICES,
    Decimator,
    ModelError,
    Networks,
    NeuralEngine,
    NeuralParams,
    RatioResampler,
    SpeakerPitch,
    SpeechGate,
    coarse_pitch,
)
from xyrox_voice.processor import models_dir

needs_models = pytest.mark.skipif(not (models_dir() / "generator.onnx").is_file(),
                                  reason="models are not exported (tools/export_models.py)")


@pytest.fixture(scope="module")
def networks() -> Networks:
    return Networks(models_dir(), threads=4)


def convert(networks: Networks, audio: np.ndarray, block: int = 480, **params) -> np.ndarray:
    engine = NeuralEngine(networks, chunk=20)
    engine.set_params(NeuralParams(**params))
    padded = np.concatenate((audio, np.zeros(2 * 20 * FRAME, np.float32)))
    out = np.concatenate([engine.push(padded[i:i + block]) for i in range(0, padded.size, block)])
    skip = engine.latency_samples - 20 * FRAME
    return out[skip:skip + audio.size]


def median_pitch(networks: Networks, audio: np.ndarray) -> float:
    hz, confidence = networks.pitch(Decimator().process(audio[:audio.size // 3 * 3]))
    return float(np.median(hz[confidence > 0.5]))


# ------------------------------------------------------------------ parçalar
def test_decimator_keeps_speech_and_removes_aliases():
    t = np.arange(SR) / SR
    low = Decimator().process(np.sin(2 * np.pi * 1000 * t).astype(np.float32))
    high = Decimator().process(np.sin(2 * np.pi * 11000 * t).astype(np.float32))
    assert low.size == SR // 3
    assert np.std(low[500:]) == pytest.approx(np.sqrt(0.5), rel=0.01)
    assert np.std(high[500:]) < 1e-3


@pytest.mark.parametrize("up,down", [(20, 27), (10, 13), (4, 3)])
def test_resampler_changes_pitch_exactly_and_streams_seamlessly(up, down):
    t = np.arange(down * 2400) / SR
    x = np.sin(2 * np.pi * 440 * t)
    whole = RatioResampler(up, down).process(x)
    parts = RatioResampler(up, down)
    pieces = np.concatenate([parts.process(x[i:i + down * 100]) for i in range(0, x.size, down * 100)])
    assert whole.size == x.size * up // down
    np.testing.assert_allclose(whole, pieces, atol=1e-12)
    peak = np.argmax(np.abs(np.fft.rfft(whole * np.hanning(whole.size)))) * SR / whole.size
    assert peak == pytest.approx(440 * down / up, abs=2 * SR / whole.size)


def test_coarse_pitch_range():
    classes = coarse_pitch(np.array([0.0, 50.0, 200.0, 1100.0, 5000.0]))
    assert classes.tolist()[0] == 1 and classes[1] == 1 and classes[3] == 255 and classes[4] == 255
    assert 1 < classes[2] < 255


def test_gate_opens_for_quiet_word_and_ignores_steady_noise():
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 0.002, (400, 160))
    gate = SpeechGate()
    assert not gate.push(noise, 0.5)[100:].any()
    word = rng.normal(0, 0.02, (12, 160))       # konuşmaya göre kısık ama gürültünün 20 dB üstü
    active = gate.push(np.concatenate((word, noise[:60])), 0.5)
    assert active[1:12].all()                   # kelimenin kendisi kesilmez
    assert active[12:30].all()                  # sonu da kesilmez
    assert not active[-1]


def test_speaker_pitch_learns_voice_and_survives_outliers():
    speaker = SpeakerPitch()
    for _ in range(30):
        speaker.update(np.log(np.full(20, 210.0)))
    assert speaker.hz == pytest.approx(210, rel=0.02)
    speaker.update(np.log(np.full(30, 500.0)))
    assert speaker.hz == pytest.approx(210, rel=0.05)


def test_missing_models_give_clear_error(tmp_path):
    with pytest.raises(ModelError, match="content.onnx"):
        Networks(tmp_path)


def test_voice_table_is_sane():
    for key, voice in VOICES.items():
        assert sum(w for _, w in voice.blend) == pytest.approx(1.0), key
        assert all(0 <= i < 109 for i, _ in voice.blend), key
        assert 55 <= voice.f0 <= 450 and 0.6 <= voice.size <= 1.6, key


# ------------------------------------------------------------------ gerçek ağlarla
@needs_models
@pytest.mark.parametrize("voice", ["dogal_kadin", "kalin_erkek", "kiz_cocuk", "minik"])
def test_output_lands_on_the_target_voice_pitch(networks, voice):
    out = convert(networks, speech_like(110.0, 2.0), voice=voice)
    assert median_pitch(networks, out) == pytest.approx(VOICES[voice].f0, rel=0.12)
    assert np.sqrt(np.mean(out[SR // 2:] ** 2)) > 0.02


@needs_models
def test_stream_is_independent_of_block_size(networks):
    audio = speech_like(130.0, 1.2)
    a = convert(networks, audio, 480, voice="dogal_kadin")
    b = convert(networks, audio, 1777, voice="dogal_kadin")
    np.testing.assert_allclose(a, b, atol=1e-5)


@needs_models
def test_no_clicks_at_chunk_seams(networks):
    out = convert(networks, speech_like(110.0, 3.0), voice="dogal_kadin")[SR // 2:]
    jump = np.abs(np.diff(out, 2))
    frames = jump[:jump.size // FRAME * FRAME].reshape(-1, FRAME).max(axis=1)
    assert frames.max() < 6 * np.percentile(frames, 90)


@needs_models
def test_generator_sees_two_seconds_of_real_history(networks, monkeypatch):
    """Geçmiş kısalınca kelimeler bozuluyordu: saklanan içerik ağa eksiksiz ve sırayla gitmeli."""
    engine = NeuralEngine(networks, chunk=20)
    engine.set_params(NeuralParams(voice="dogal_kadin"))
    seen, real = [], networks.generate
    monkeypatch.setattr(networks, "generate",
                        lambda **kw: seen.append(kw["phone"][0].copy()) or real(**kw))
    engine.push(speech_like(130.0, 3.2))
    assert seen[-1].shape[0] >= neural.HISTORY
    settled = seen[-1].shape[0] - engine.live - 20       # iki adımda da kesinleşmiş kareler
    np.testing.assert_array_equal(seen[-1][:settled], seen[-2][20:20 + settled])


@needs_models
@pytest.mark.parametrize("voice,chunks", [("dogal_kadin", (16, 26)), ("genc_kadin", (16, 26)),
                                          ("genc_kadin", (34, 18))])
def test_switching_chunk_length_keeps_the_speech(networks, voice, chunks):
    audio = speech_like(130.0, 3.0)
    old = NeuralEngine(networks, chunk=chunks[0])
    old.set_params(NeuralParams(voice=voice))
    half = SR * 3 // 2 + 777
    first = old.push(audio[:half])
    new = NeuralEngine(networks, chunk=chunks[1])
    new.continue_from(old)
    second = new.push(audio[half:])
    whole = np.concatenate((first, second))
    assert whole.size + new._pending.size == audio.size        # tek örnek bile kaybolmaz
    control = NeuralEngine(networks, chunk=chunks[0])
    control.set_params(NeuralParams(voice=voice))
    steady = control.push(audio)
    n = min(whole.size, steady.size) // FRAME
    level, usual = (np.sqrt(np.mean(x[:n * FRAME].reshape(-1, FRAME) ** 2, axis=1))
                    for x in (whole, steady))
    seam = first.size // FRAME
    for i in range(seam - 5, seam + 30):       # geçişsiz akışta ses olan yerde boşluk oluşmaz
        assert level[i - 1:i + 2].max() > 0.3 * usual[i - 3:i + 4].min()
    jump = np.abs(np.diff(whole, 2))
    assert jump[first.size - 480:first.size + 960].max() < 3 * np.percentile(jump, 99.9)


@needs_models
def test_silence_stays_silent_and_skips_the_networks(networks, monkeypatch):
    engine = NeuralEngine(networks, chunk=20)
    engine.set_params(NeuralParams(voice="dogal_kadin"))
    calls = []
    monkeypatch.setattr(networks, "content", lambda audio: calls.append(1))
    noise = np.random.default_rng(1).normal(0, 1e-4, SR * 2).astype(np.float32)
    assert np.abs(engine.push(noise)).max() < 1e-4
    assert not calls


@needs_models
def test_whisper_has_no_voice_pitch(networks):
    audio = speech_like(110.0, 2.0)
    spoken = convert(networks, audio, voice="dogal_kadin")
    whispered = convert(networks, audio, voice="dogal_kadin", whisper=1.0)
    voiced = [np.mean(networks.pitch(Decimator().process(x[:x.size // 3 * 3]))[1] > 0.5)
              for x in (spoken, whispered)]
    assert voiced[0] > 0.6 and voiced[1] < 0.15


@needs_models
def test_broken_device_raises_model_error(networks, monkeypatch):
    class Dead:
        def run(self, *_):
            raise RuntimeError("887A0005 device removed")
    monkeypatch.setattr(networks, "_content", Dead())
    engine = NeuralEngine(networks, chunk=20)
    engine.set_params(NeuralParams(voice="dogal_kadin"))
    monkeypatch.setattr(networks, "_content", Dead())
    with pytest.raises(neural.ModelError, match="device removed"):
        engine.push(speech_like(110.0, 0.6))
