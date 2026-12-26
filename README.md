<div align="center">

<img src="docs/assets/icon.png" width="104" alt="Xyron Voice Changer icon">

# Xyron Voice Changer

**Speak, and someone else's voice comes out. Live, on your own computer.**

[![Release](https://img.shields.io/github/v/release/Xyronb1/Xyron-Voice-Changer?style=flat-square&color=000000)](https://github.com/Xyronb1/Xyron-Voice-Changer/releases/latest)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-000000?style=flat-square)](LICENSE)

[**Listen to the voices**](https://xyronb1.github.io/Xyron-Voice-Changer/) · [**Download**](https://github.com/Xyronb1/Xyron-Voice-Changer/releases/latest) · [**Setup**](#setup) · [**Troubleshooting**](#troubleshooting)

<img src="docs/assets/screenshot-main.png" alt="Xyron Voice Changer: voice list, the chosen voice as a signature, live sound line and controls" width="900">

</div>

Version 2 is a rewrite. Earlier versions bent your own voice up or down. This one recognises *what* you say and
*how* you say it, then speaks it again with another voice, using small neural networks that run locally.

- **34 voices** (women, men, children, characters, effects) plus a studio mode for your own voice
- **24 live controls**, and any mix can be saved under your own name
- Works with **Discord, OBS, games and calls** through a virtual microphone
- **Nothing is uploaded.** No account, no telemetry, no networking code
- **Stays next to the clock** when you close the window, with a small panel for switching voices
- Interface in **English and Turkish**, global hotkeys, audio file conversion, command line

## Setup

| | |
|---|---|
| **System** | Windows 10 or 11, 64-bit, about 400 MB of disk space |
| **Processor** | A recent 6-core or better is recommended, see [Delay](#delay) |
| **Virtual microphone** | [VB-CABLE](https://vb-audio.com/Cable/), free donationware by VB-Audio |

1. **Install VB-CABLE once.** Get it from the [official site](https://vb-audio.com/Cable/), or use the unmodified
   `VBCABLE_Driver_Pack.zip` in the [latest release](https://github.com/Xyronb1/Xyron-Voice-Changer/releases/latest). Run `VBCABLE_Setup_x64.exe` as
   administrator, then restart the computer.
2. **Install Xyron Voice Changer.**

   | File | |
   |---|---|
   | [`Xyron-Voice-Changer-Setup.exe`](https://github.com/Xyronb1/Xyron-Voice-Changer/releases/latest/download/Xyron-Voice-Changer-Setup.exe) | Recommended. Installs for your account, no administrator rights |
   | [`Xyron-Voice-Changer-win64-portable.zip`](https://github.com/Xyronb1/Xyron-Voice-Changer/releases/latest/download/Xyron-Voice-Changer-win64-portable.zip) | Unpack anywhere and run |

3. **Press Start.** Open *Connection* first if you need another microphone. The virtual microphone should be a `CABLE` device.
4. Use **Record and listen** to hear five seconds exactly as others hear you.

> [!NOTE]
> The files are not code-signed. If SmartScreen appears, choose **More info**, then **Run anyway**. Verify your
> download with `SHA256SUMS.txt`. If Microsoft WebView2 is missing, the app opens its download page.

## Using it with Discord, OBS, games and calls

In every app the rule is the same: **use `CABLE Output (VB-Audio Virtual Cable)` as the microphone.**

<details>
<summary><b>Discord</b></summary>

1. **User Settings → Voice & Video → Input Device** → `CABLE Output (VB-Audio Virtual Cable)`.
2. Turn **off** *Noise Suppression (Krisp)* and *Echo Cancellation*: Xyron already cleans your voice,
   and Krisp can damage converted voices.
3. Keep using Push-to-Talk or voice activity as usual.
</details>

<details>
<summary><b>OBS Studio</b></summary>

1. **Sources → + → Audio Input Capture** → Device: `CABLE Output (VB-Audio Virtual Cable)`.
2. Mute or remove your original *Mic/Aux* source so viewers don't hear both voices.
3. Toggle between your real and changed voice live with <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>B</kbd>.
</details>

<details>
<summary><b>Games</b></summary>

1. In the game's audio / voice-chat settings, set the microphone to `CABLE Output`.
2. No device selector? Set `CABLE Output` as the **default input device** in Windows *Sound settings*.
3. Global hotkeys keep working while the game is full-screen.
</details>

<details>
<summary><b>Zoom, Microsoft Teams, Google Meet</b></summary>

1. **Settings → Audio → Microphone** → `CABLE Output (VB-Audio Virtual Cable)`.
2. Disable the app's own aggressive noise suppression for the cleanest sound.
3. For work calls try **My Own Voice** (`m_clean`): no conversion, just cleaner and fuller.
</details>

## Delay

A new voice has to be computed, so it arrives later than your own. In *Automatic* mode the app measures your
computer and picks the shortest delay it can sustain; if it falls behind it moves to a longer one, and
back to a shorter one once the computer is free again.

| Measured on a Core i7-13650HX laptop, processor only | Total delay |
|---|---|
| Converted voices, everyday programs open | about 0.5 s |
| Converted voices, a game running (Counter-Strike 2) | about 0.6 s |
| *My Own Voice*, no conversion | about 0.1 s |

*My Own Voice* and *Raw voice* skip the networks. *Fast*, *Balanced* and *Safe* under
*Connection* fix the delay by hand.

**Use graphics card** (DirectML) is an experimental option and off by default. It has **not been properly tested**, and
a driver froze during development. If the computer locks up while it is on, the app returns to the processor on the next start.

## Voices

| Voice | Group | | Key |
|---|---|---|---|
| **Natural Female** | Female | A warm, ordinary woman in everyday talk | `f_natural` |
| **Young Woman** | Female | In her twenties, lively and bright | `f_young` |
| **Mature Female** | Female | Full, calm and reassuring | `f_mature` |
| **Velvet** | Female | A soft night voice, close to the microphone | `f_velvet` |
| **Female Announcer** | Female | Clear, measured, ready for air | `f_announcer` |
| **Female Whisper** | Female | Vocal cords off, a real whisper | `f_whisper` |
| **Natural Male** | Male | An ordinary man in everyday talk | `m_natural` |
| **Young Male** | Male | In his twenties, energetic and open | `m_young` |
| **Deep Male** | Male | A full baritone from the chest | `m_deep` |
| **Deep Bass** | Male | A very deep voice from the ground up | `m_bass` |
| **Radio DJ** | Male | Late-night show: close, warm, tight | `m_radio` |
| **Trailer Voice** | Male | The movie trailer narrator | `m_trailer` |
| **Old Man** | Male | A tired grandfather with a slight tremble | `m_old` |
| **Little Girl** | Child | A girl of six or seven | `k_girl` |
| **Little Boy** | Child | A boy from the schoolyard | `k_boy` |
| **Toddler** | Child | Only just learned to talk | `k_toddler` |
| **Teenager** | Child | Fourteen, with a voice that just broke | `k_teen` |
| **Anime Girl** | Character | Exaggerated, sweet and full of life | `c_anime` |
| **Assistant** | Character | Perfectly calm, slightly glassy | `c_ai` |
| **Robot** | Character | A metal box speaking on one note | `c_robot` |
| **Demon** | Character | From the throat, dark and scorched | `c_demon` |
| **Giant** | Character | A huge creature speaking from a cave mouth | `c_giant` |
| **Dark Lord** | Character | Authority from behind a mask | `c_dark_lord` |
| **Alien** | Character | Like a human, but not one | `c_alien` |
| **Ghost** | Character | Distant, pale and made of breath | `c_ghost` |
| **Chipmunk** | Character | As if on helium | `c_chipmunk` |
| **Anonymous** | Character | The hidden witness in an interview | `c_hacker` |
| **My Own Voice** | Effect | No conversion, just studio polish at the lowest delay | `m_clean` |
| **Telephone** | Effect | An old landline | `e_phone` |
| **Walkie-Talkie** | Effect | A crackling, squeezed field radio | `e_radio` |
| **Megaphone** | Effect | A harsh megaphone shouting in the street | `e_megaphone` |
| **Cave** | Effect | Echo bouncing off stone walls | `e_cave` |
| **Concert Hall** | Effect | A wide, grand hall | `e_hall` |
| **Underwater** | Effect | A muffled voice from under the water | `e_underwater` |
| **Old Radio** | Effect | A broadcast from the 1940s | `e_old_radio` |

Each converted voice is a blend of speakers from the network's training data, not a copy of one person.

## Controls

Double-click a slider to return it to its starting value.

| Tab | Control | Range | |
|---|---|---|---|
| Voice | **Pitch** | -12.0 st to +12.0 st | Moves the target voice higher or lower |
| Voice | **Body size** | -30% to +40% | Length of the throat: smaller is childlike, larger is a giant |
| Voice | **Intonation** | 0.00× to 2.00× | Melody of your speech: 0 is monotone, above 1 is livelier |
| Voice | **Vibrato** | +0.0 st to +1.5 st | Depth of a trembling voice |
| Voice | **Vibrato rate** | 1 Hz to 12 Hz | Speed of the tremble |
| Voice | **Whisper** | Off to On | Replaces the vocal cords with air |
| Voice | **Noise blocking** | 0% to 100% | How firmly everything except speech is silenced |
| Tone | **Bass** | -12.0 dB to +12.0 dB | Warmth and weight |
| Tone | **Body** | -12.0 dB to +12.0 dB | Fullness |
| Tone | **Clarity** | -12.0 dB to +12.0 dB | Intelligibility |
| Tone | **Brightness** | -12.0 dB to +12.0 dB | Sparkle |
| Tone | **Low cut** | 20 Hz to 1.0 kHz | Removes everything below |
| Tone | **High cut** | 1.0 kHz to 20.0 kHz | Removes everything above |
| Effect | **Reverb** | 0% to 100% | Room reverb level |
| Effect | **Room size** | 0% to 100% | Size of that room |
| Effect | **Echo** | 0% to 100% | Echo level |
| Effect | **Echo time** | 20 ms to 1000 ms | Time between echoes |
| Effect | **Echo repeats** | 0% to 90% | How often the echo repeats |
| Effect | **Choir** | 0% to 100% | Doubles the voice |
| Effect | **Phaser** | 0% to 100% | Sweeping phase effect |
| Effect | **Distortion** | +0.0 dB to +30.0 dB | Overdrive |
| Effect | **Bit crush** | Off to 16 bit | Digital grit, 0 is off |
| Output | **Output level** | -24.0 dB to +12.0 dB | Final level before the limiter |
| Output | **Compressor** | 0% to 100% | Evens out loud and quiet parts |

## Next to the clock

Closing the window does not stop the program. It moves to the notification area (the **^** arrow near the clock)
and your voice keeps working.

- **Left-click** the icon: change the voice, start or stop, mute, hear yourself, raw voice.
- **Right-click** the icon: open the window or quit.

## Hotkeys

| Keys | |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>B</kbd> | Raw voice on or off |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>M</kbd> | Mute |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>V</kbd> | Start or stop |

They work while a game is in front. To disable them set `"hotkey_enabled": false` in `settings.json`.

## Command line

```powershell
python main.py --list-presets --lang en
python main.py --list-devices
python main.py --render in.mp3 out.wav --preset m_deep
python main.py --render in.wav out.wav --preset f_natural --pitch 2 --size 0.1
```

`--render` reads WAV, MP3, FLAC, OGG, M4A and AIFF and writes 24-bit, 48 kHz WAV. Exit codes: `0` success, `1` error,
`2` wrong usage. `--help` lists everything. The installed `Xyron Voice Changer.exe` accepts the same arguments.

## How it works

```mermaid
flowchart LR
  M[Microphone] --> G[Speech gate]
  G --> C[Content network<br>what is said]
  G --> P[Pitch network<br>how it is said]
  C --> V[Voice generator]
  P --> V
  S[Voice identity<br>blended speakers] --> V
  V --> E[Effects and limiter] --> O[Virtual microphone]
```

| File | Role |
|---|---|
| [`neural.py`](xyrox_voice/neural.py) | Streaming engine: windows, context, seamless joins, pitch mapping |
| [`processor.py`](xyrox_voice/processor.py) | Chooses the path and the delay; stays silent until the model is ready, so your real voice never slips out |
| [`audio_io.py`](xyrox_voice/audio_io.py) | Devices, buffers, clock drift between sound cards |
| [`effects.py`](xyrox_voice/effects.py), [`whisper.py`](xyrox_voice/whisper.py), [`denoise.py`](xyrox_voice/denoise.py) | Effects, whisper synthesis, noise reduction for your own voice |
| [`controller.py`](xyrox_voice/controller.py), [`web/`](xyrox_voice/web) | Application logic and the interface (WebView2) |

## Build from source

Requires [Python 3.12](https://www.python.org/downloads/) on Windows. The networks are too large for the repository:
copy `_internal\xyrox_voice\models` from the portable zip to `xyrox_voice\models`.

```powershell
git clone https://github.com/Xyronb1/Xyron-Voice-Changer.git
cd Xyron-Voice-Changer
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt pytest pyinstaller
.venv\Scripts\python.exe main.py                     # run
.venv\Scripts\python.exe -m pytest                   # test
.venv\Scripts\python.exe tools\build_release.py      # installer and zip in release\
.venv\Scripts\python.exe tools\preview_ui.py         # interface in a browser, no audio devices
```

[`tools/export_models.py`](tools/export_models.py) converts the original weights to ONNX and names its sources.

Settings and your own voices are in `%APPDATA%\Xyron_Voice_Changer`. Uninstalling keeps them.

## Troubleshooting

**Others can't hear the new voice.** In Xyron the virtual microphone must be a `CABLE` input and the app must be
running. In the other program the microphone must be `CABLE Output`. Restart after installing VB-CABLE.

**It crackles or drops out.** Choose *Safe* under *Connection*, close heavy programs, or try another audio system.

**The delay is too long.** Close heavy programs and choose *Fast*. *Hear myself* feels worse than it is, because you
also hear your real voice; *Record and listen* gives a fair impression.

**Words come out unclear.** Speak at a normal level close to the microphone, turn off music, and switch off noise
suppression in the other program. Heavy accents, singing and several people talking at once are hard cases.

**Antivirus blocks the program.** Unsigned programs are sometimes flagged on reputation alone. Compare the checksum
first, then add an exception or run from source.

## Developers

<table>
  <tr>
    <td align="center" width="33%">
      <a href="https://github.com/Xyronb1"><img src="https://github.com/Xyronb1.png?size=160" width="96" alt="Xyron"><br><b>Xyron</b></a><br>
      <sub>Creator · Lead developer</sub><br>
      <sub>Product vision, voice design &amp; preset tuning, hardware testing, releases</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://github.com/claude"><img src="https://github.com/claude.png?size=160" width="96" alt="Claude"><br><b>Claude</b></a><br>
      <sub>AI co-developer · by Anthropic</sub><br>
      <sub>Voice engine &amp; audio routing, internationalisation, test suite, code review, documentation</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://github.com/mirac221"><img src="https://github.com/mirac221.png?size=160" width="96" alt="mirac221"><br><b>mirac221</b></a><br>
      <sub>Developer</sub><br>
      <sub>Development, testing &amp; feedback</sub>
    </td>
  </tr>
</table>

## Contributing

Issues and pull requests are welcome. Keep changes focused, add tests, run `python -m pytest`, and for sound changes say
how you listened. New voices go in [`presets.py`](xyrox_voice/presets.py) with their English text in
[`i18n.py`](xyrox_voice/i18n.py); a test lists anything missing.

## Credits

- [RVC](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) (MIT): voice generator architecture and base weights
- [ContentVec](https://github.com/auspicious3000/contentvec) (MIT): content network
- [SwiftF0](https://github.com/lars76/swift-f0) (MIT): pitch network
- [ONNX Runtime](https://onnxruntime.ai/), [Pedalboard](https://github.com/spotify/pedalboard), [sounddevice](https://python-sounddevice.readthedocs.io/), [pywebview](https://pywebview.flowrl.com/), [NumPy](https://numpy.org/)
- Typefaces [Oooh Baby](https://github.com/googlefonts/oooh-baby) and [Hanken Grotesk](https://github.com/marcologous/hanken-grotesk) (SIL Open Font License 1.1)
- [VB-CABLE](https://vb-audio.com/Cable/) by VB-Audio: donationware, distributed unmodified and separately, origin www.vb-cable.com

## Responsible use

Do not use it to impersonate real people, deceive, or harass anyone.

## License

[Apache License 2.0](LICENSE). Third-party notices are in [NOTICE](NOTICE).
