"""Sitedeki ses örneklerini üretir: docs/assets/audio/original.mp3 -> seçili profiller (mp3).

    .venv\\Scripts\\python.exe tools\\make_demos.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from pedalboard.io import AudioFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from xyrox_voice.presets import BUILTIN_PRESETS  # noqa: E402
from xyrox_voice.processor import VoiceProcessor  # noqa: E402
from xyrox_voice.render import load_mono, process_array  # noqa: E402

AUDIO = ROOT / "docs" / "assets" / "audio"
KEYS = ("f_natural", "f_velvet", "f_whisper", "m_natural", "m_deep", "m_radio", "k_girl", "k_boy",
        "c_demon", "c_robot", "c_giant", "e_phone")
LEVEL = 0.11            # bütün örnekler aynı ortalama seviyede


def main() -> int:
    source = load_mono(AUDIO / "original.mp3")
    processor = VoiceProcessor("quality")
    processor.load_models()
    for key in KEYS:
        out = process_array(source, BUILTIN_PRESETS[key].params, processor)[:source.size + 24000]
        gain = min(LEVEL / float(np.sqrt(np.mean(out ** 2))), 0.95 / float(np.abs(out).max()))
        with AudioFile(str(AUDIO / f"{key}.mp3"), "w", 48000, 1, quality=128) as f:
            f.write((out * gain).reshape(1, -1).astype(np.float32))
        print(key, f"{out.size / 48000:.1f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
