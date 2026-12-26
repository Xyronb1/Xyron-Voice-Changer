"""Arayüzün arkasındaki mantık; ses aygıtı yerine sahte yönlendirici kullanılır."""

import time

import numpy as np
import pytest

from xyrox_voice import controller as module
from xyrox_voice.audio_io import Device
from xyrox_voice.config import AppConfig
from xyrox_voice.controller import Controller, GpuGuard
from xyrox_voice.neural import ModelError

MIC = Device(0, "Mic", "WASAPI", 1, 0, 48000.0)
CABLE = Device(1, "CABLE Input", "WASAPI", 0, 2, 48000.0)
PHONES = Device(2, "Phones", "WASAPI", 0, 2, 48000.0)


class FakeRouter:
    def __init__(self, processor, notify):
        self.running = self.monitor_enabled = False
        self.alive, self.out_level, self.total_latency_ms = True, 0.0, 100.0
        self.starts = 0

    def start(self, mic, cable, phones, monitor):
        self.running, self.monitor_enabled = True, monitor
        self.starts += 1

    def stop(self):
        self.running = False

    def scope(self, points):
        return np.zeros(points)

    def health(self):
        return "iyi"

    def streams_alive(self):
        return self.alive


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "SOUNDDEVICE_ERROR", "")
    monkeypatch.setattr(module, "list_hostapis", lambda: ["WASAPI"])
    monkeypatch.setattr(module, "list_devices", lambda api: ([MIC], [CABLE, PHONES]))
    monkeypatch.setattr(module, "default_devices", lambda api: (MIC, CABLE, PHONES))
    monkeypatch.setattr(module.GlobalHotkeys, "start", lambda self: None)
    monkeypatch.setattr(module.VoiceProcessor, "load_models",
                        lambda self, device=None: setattr(self, "loading", False))
    app = Controller("tr", tmp_path, FakeRouter)
    app.open()
    wait_loaded(app)
    return app


def wait_loaded(app):
    deadline = time.monotonic() + 5
    while app.processor.loading and time.monotonic() < deadline:
        time.sleep(0.01)


def texts(app):
    return [e["text"] for e in app.tick()["events"]]


def test_state_is_json_serialisable(app):
    import json
    state = json.loads(json.dumps(app.state()))
    assert state["devices"]["chosen"] == {"mic": "Mic", "cable": "CABLE Input", "monitor": "Phones"}
    assert state["devices"]["has_cable"] and len(state["presets"]) > 30


def test_neural_voice_does_not_start_without_models(app):
    app.do_select("f_natural")
    assert not app.do_power()["running"]
    assert texts(app)


def test_own_voice_starts_and_stops(app):
    app.do_select("m_clean")
    assert app.do_power()["running"]
    assert len(app.tick()["wave"]) == module.WAVE_POINTS
    assert not app.do_power()["running"]


def test_edit_save_reload_and_delete_own_voice(app, tmp_path):
    app.do_select("m_clean")          # ağ gerektirmeyen ses
    assert app.do_param("pitch", 3)["modified"]
    state = app.do_save_preset("  Benim  ")
    assert state["active"] == "u_benim" and not state["modified"]
    app.close()
    again = Controller("tr", tmp_path, FakeRouter)
    assert again.preset.key == "u_benim" and again.params.pitch == 3
    assert again.do_delete_preset("u_benim")["active"] == module.DEFAULT_PRESET_KEY


def test_builtin_voice_cannot_be_deleted(app):
    app.do_delete_preset("m_deep")
    assert app.store.get("m_deep") is not None


def test_unsaved_changes_survive_restart(app, tmp_path):
    app.do_select("m_clean")          # ağ gerektirmeyen ses
    app.do_param("bass", 5)
    app.close()
    again = Controller("tr", tmp_path, FakeRouter)
    assert again.params.bass == 5 and again.modified


def test_settings_of_the_old_engine_are_ignored(tmp_path):
    AppConfig(preset="f_natural", quality="studio", params={"pitch": 9.0, "formant": 3.0}).save(
        tmp_path / "settings.json")
    app = Controller("tr", tmp_path, FakeRouter)
    assert app.params == app.preset.params
    assert app.processor.quality == "auto"


def test_lost_device_reconnects_then_gives_up(app):
    app.do_select("m_clean")
    app.do_power()
    app.router.alive = False
    for _ in range(module.RECONNECT_LIMIT + 1):
        app._last_check = 0.0
        app.tick()
    assert app.router.starts == 1 + module.RECONNECT_LIMIT
    assert not app.running


def test_unexpected_load_error_does_not_hang_the_loading_state(app, monkeypatch):
    def broken(self, device=None):
        raise RuntimeError("boom")
    monkeypatch.setattr(module.VoiceProcessor, "load_models", broken)
    app._load_models()
    wait_loaded(app)
    assert not app.processor.loading
    assert "boom" in app.processor.load_error


def test_gpu_failure_falls_back_to_cpu(app, monkeypatch):
    used = []

    def load(self, device=None):
        used.append(device)
        self.loading = False
        if device == "gpu":
            raise ModelError("no device")
        self.device = device
    monkeypatch.setattr(module.VoiceProcessor, "load_models", load)
    app.do_gpu(True)
    deadline = time.monotonic() + 5
    while len(used) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert used == ["gpu", "cpu"]
    assert not app.gpu_guard.crashed_last_time()


def test_crash_during_gpu_use_disables_it_next_time(tmp_path):
    AppConfig(device="gpu").save(tmp_path / "settings.json")
    GpuGuard(tmp_path).begin()             # kapanış hiç çağrılmadı: bilgisayar kilitlendi
    app = Controller("tr", tmp_path, FakeRouter)
    assert app.processor.device == "cpu"
    assert AppConfig.load(tmp_path / "settings.json").device == "cpu"


def test_hotkeys_work_while_the_page_sleeps(app):
    """Pencere gizliyken sayfa neredeyse durur: kısayolları `pump` işler, bildirimler bekler."""
    app.tick()
    app.hotkeys.events.put("bypass")
    app.pump()
    assert app.processor.bypass
    assert app.tick(take_events=False)["events"] == []
    assert app.tick()["events"]


def test_summary_follows_voice_and_state(app):
    app.do_select("m_clean")          # ağ gerektirmeyen ses
    assert app.summary.endswith("Kendi Sesim, Kapalı")
    app.do_power()
    assert app.summary.endswith("Kendi Sesim, Açık")
