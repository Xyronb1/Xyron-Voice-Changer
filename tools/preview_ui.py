"""Arayüzü tarayıcıda açar (geliştirme aracı): gerçek denetleyici ve motor, sahte ses aygıtı.

Mikrofona, hoparlöre ve kullanıcının ayarlarına dokunmaz.
    .venv\\Scripts\\python.exe tools\\preview_ui.py [--port 8765] [--lang en] [--wave ses.wav]
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from xyrox_voice import controller as controller_module  # noqa: E402
from xyrox_voice.audio_io import Device  # noqa: E402
from xyrox_voice.hotkeys import GlobalHotkeys  # noqa: E402
from xyrox_voice.ui import Bridge, PanelBridge, web_dir  # noqa: E402

ASSUMED_DEVICE_MS = 40        # gerçek ses kartının ekleyeceği gecikme yaklaşık budur
SHIM = """<script>window.pywebview={api:new Proxy({},{get:(_, name)=>(...args)=>
fetch('/api/'+name,{method:'POST',body:JSON.stringify(args)}).then(async r=>{
const v=await r.json(); if(!r.ok) throw Error(v.error); return v;})})};</script>"""


class FakeRouter:
    """Aygıt açmaz: verilen dosyayı gerçek hızda motordan geçirir, çıkanı sadece ekranda gösterir."""

    def __init__(self, processor, _notify, wave: np.ndarray) -> None:
        self.processor, self.wave = processor, wave
        self.running = self.monitor_enabled = False
        self.out_level = 0.0
        self.queue: collections.deque[np.ndarray] = collections.deque(maxlen=400)
        self.recent = np.zeros(2560, dtype=np.float32)

    @property
    def total_latency_ms(self) -> float:
        return self.processor.latency_ms + ASSUMED_DEVICE_MS

    def _run(self) -> None:
        at, started = 0, time.monotonic()
        while self.running:
            block = np.take(self.wave, np.arange(at, at + 480), mode="wrap")
            out = self.processor.process(block)
            self.queue.extend(out[i:i + 480] for i in range(0, out.size, 480))
            if self.queue:
                self.recent = np.concatenate((self.recent, self.queue.popleft()))[-2560:]
            at += 480
            time.sleep(max(0.0, started + at / 48000 - time.monotonic()))

    def start(self, _mic, _cable, _phones, monitor: bool) -> None:
        self.running, self.monitor_enabled = True, monitor
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self) -> None:
        self.running = False

    def set_monitor(self, on: bool) -> None:
        self.monitor_enabled = on

    def scope(self, points: int) -> np.ndarray:
        self.out_level = float(np.abs(self.recent).max())
        return self.recent.reshape(points, -1).mean(axis=1)

    def streams_alive(self) -> bool:
        return True

    def health(self) -> str:
        return "iyi"

    def start_capture(self, _seconds: float) -> None:
        pass

    def take_capture(self) -> None:
        return None


def fake_devices(_api: str) -> tuple[list[Device], list[Device]]:
    return ([Device(0, "Microphone (USB Audio)", "Windows WASAPI", 1, 0, 48000.0)],
            [Device(1, "CABLE Input (VB-Audio Virtual Cable)", "Windows WASAPI", 0, 2, 48000.0),
             Device(2, "Headphones (USB Audio)", "Windows WASAPI", 0, 2, 48000.0)])


class PreviewBackground:
    """Tarayıcıda simge yok: panel hep açık sayılır, pencere işleri boşa gider."""

    panel_open = True
    open_window = quit = close_panel = None

    def panel_ready(self) -> None:
        pass

    def run(self, _job: None) -> None:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--lang", choices=("tr", "en"))
    parser.add_argument("--wave", type=Path, help="motora verilecek konuşma kaydı")
    args = parser.parse_args()
    if args.wave:
        from xyrox_voice.render import load_mono
        wave = load_mono(args.wave)
    else:
        wave = np.zeros(48000, dtype=np.float32)

    controller_module.list_hostapis = lambda: ["Windows WASAPI"]
    controller_module.list_devices = fake_devices
    controller_module.default_devices = lambda api: (fake_devices(api)[0][0], *fake_devices(api)[1])
    GlobalHotkeys.start = lambda self: None
    controller = controller_module.Controller(
        args.lang, Path(tempfile.mkdtemp(prefix="xyron-ui-")),
        lambda processor, notify: FakeRouter(processor, notify, wave))
    bridge = Bridge(controller)
    panel = PanelBridge(controller, PreviewBackground())
    threading.Thread(target=controller.open, daemon=True).start()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **k) -> None:
            super().__init__(*a, directory=str(web_dir()), **k)

        def log_message(self, *_args) -> None:
            pass

        def _send(self, status: int, kind: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html", "/tray.html"):
                name = self.path.strip("/") or "index.html"
                page = (web_dir() / name).read_text(encoding="utf-8")
                shim = SHIM.replace("/api/", "/panel/") if name == "tray.html" else SHIM
                page = page.replace('<script src="common.js">', shim + '<script src="common.js">')
                self._send(200, "text/html; charset=utf-8", page.encode())
            else:
                super().do_GET()

        def do_POST(self) -> None:
            args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            kind, name = self.path.strip("/").split("/")
            try:
                if name not in ("state", "tick", "act", "page_ready", "painted", "panel_ready",
                                "open_window", "dismiss", "quit"):
                    raise ValueError(f"not available in preview: {name}")
                status, value = 200, getattr(panel if kind == "panel" else bridge, name)(*args)
            except Exception as exc:
                status, value = 500, {"error": str(exc)}
            self._send(status, "application/json", json.dumps(value).encode())

    print(f"http://localhost:{args.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
