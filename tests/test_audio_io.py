import numpy as np

from xyrox_voice.audio_io import BurstReader, RingBuffer, db_to_meter


def test_ring_buffer_wraps_and_preserves_order():
    rb = RingBuffer(10)
    rb.write(np.arange(7))
    np.testing.assert_array_equal(rb.read(5), np.arange(5))
    rb.write(np.arange(7, 14))  # sona taşıp başa sarar
    np.testing.assert_array_equal(rb.read(100), np.arange(5, 14))
    assert rb.available == 0


def test_ring_buffer_drops_oldest_on_overflow():
    rb = RingBuffer(5)
    rb.write(np.arange(8))
    assert rb.available == 5
    np.testing.assert_array_equal(rb.read(5), np.arange(3, 8))
    assert rb.dropped == 0  # tek seferde kapasiteden büyük yazımda kırpılır
    rb.write(np.arange(4))
    rb.write(np.arange(4))
    assert rb.dropped == 3


def test_burst_reader_plays_without_gaps_and_absorbs_drift():
    """Üretici 200 ms'lik parçalar verir ve %0.2 hızlıdır: kesinti yok, birikme yok."""
    ring = RingBuffer(96000)
    reader = BurstReader(ring, margin=960)
    reader.burst = 9600
    fills = []
    for i in range(6000):
        if i % 20 == 0:
            ring.write(np.full(9619, 0.5, np.float32))
        out = reader.read(480)
        fills.append(ring.available)
    assert reader.underruns == 0
    assert out[-1] == 0.5
    assert max(fills[-500:]) < 9619 + 4 * 960


def test_burst_reader_underrun_fades_and_grows_margin():
    ring = RingBuffer(48000)
    reader = BurstReader(ring, margin=480)
    ring.write(np.ones(1500, np.float32))
    while not reader.read(480).any():
        pass
    out = reader.read(4800)
    assert reader.underruns == 1 and out[-1] == 0.0
    assert reader.margin > 480


def test_excess_delay_is_dropped_only_from_silence():
    """Takılmadan sonra biriken ses atılırken konuşmanın içinden kesilmez."""
    ring = RingBuffer(96000)
    reader = BurstReader(ring, margin=960)
    speech = np.linspace(0.1, 0.9, 40000, dtype=np.float32)
    ring.write(np.concatenate((speech, np.zeros(24000, np.float32))))
    reader._playing, played = True, []
    for _ in range(100):
        played.append(reader.read(480))
        ring.write(np.zeros(480, np.float32))
    out = np.concatenate(played)
    heard = out[out > 0.05][:-1]              # son örnek sessizlikle ara değerlenir
    assert np.all(np.diff(heard) > 0) and np.diff(heard).max() < 1e-4 and heard[-1] > 0.899
    assert ring.available < 12000


def test_scope_has_requested_length():
    ring = RingBuffer(48000)
    assert BurstReader(ring).recent(128).shape == (128,)


def test_config_language_field_roundtrip(tmp_path):
    from xyrox_voice.config import AppConfig
    path = tmp_path / "s.json"
    AppConfig(language="en").save(path)
    assert AppConfig.load(path).language == "en"
    assert AppConfig().language == ""  # boş = ilk açılışta sistem dili


def test_db_to_meter_range():
    assert db_to_meter(0.0) == 0.0
    assert db_to_meter(1.0) == 1.0
    assert 0.45 < db_to_meter(10 ** (-30 / 20)) < 0.55
