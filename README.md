# Vundu_VST3     [![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/MindFarter/Vundu_VST3)

**Record sounds with an ESP32 and a microphone, then turn them into real LV2 and VST3 instrument plugins.**

Vundu_VST3 is a local server with a web UI. It records from any microphone on your computer or from any ESP32 board made with [LCD Wizard](https://lcdwizard.com), lets you cut out the parts you want, trim them and set loops, build packs of up to 100 sounds, and export them as:

- **LV2 + VST3 instrument plugins**: real plugins, with the sounds inside. Each sound plays on its own MIDI note. Sounds can be any length (a drum hit, a car passing, a 2-minute bird song): long ones stream from disk. They work in Ardour, Carla, REAPER, Bitwig, Qtractor and other LV2 or VST3 hosts.
- **SFZ**: an open sampler format (sfizz, sforzando, Carla, TX16Wx and others).
- **Audio folder**: numbered WAV files for Audacity or any audio editor.

openDAW export is planned.

![status](https://img.shields.io/badge/version-0.0.3-ff8a00) ![license](https://img.shields.io/badge/license-MIT-ffc61a)

> ## 🏠 Made for your private home network
> Vundu_VST3 is a **home and studio tool**. It runs on your own computer and talks to your own ESP32 boards on your **private home Wi-Fi/LAN**.
> It has no user accounts. Anyone who can reach the computer on that network can use it.
> - Use it on a network you trust (your home, your own studio).
> - **Do not** run it on public, shared or work Wi-Fi, and **never** expose it to the internet (no port forwarding, no public hosting).
> - Only using the computer's own microphone, no boards? Start it with `VUNDU_HOST=127.0.0.1` and nothing else can reach it.

## Features

- **Record from any microphone connected to your computer** (built-in, USB, audio interface, headset): choose the device, mono or stereo, with a level meter. No board needed.
- Works with **any ESP32 LCD Wizard board** and any mic: push live audio, upload files from the board's SD card, or let the server pull recordings from the board's web server widget.
- Record/Stop buttons in the UI that control the board.
- Recordings of any length. You set the longest live recording yourself (or no limit).
- Import WAV, MP3, FLAC, OGG, M4A, AIFF and Opus files. Anything that isn't WAV is converted to 24-bit WAV at its original sample rate.
- **Editor tab** with a waveform editor: open any sound or a file from your computer, drag markers to pick the part you want and **save it as a new sound** (as many parts as you like from one recording), set the trim and loop, zoom right in for exact points, play the trim, the loop or the final result. Loop crossfade and normalise. Your original recording is never changed.
- Four ways to play a sound:

  | Mode | What the key does |
  |---|---|
  | One-shot | plays the whole sound, whatever you do with the key |
  | Hold | plays while the key is held, stops when you let go |
  | Loop | loops the loop section while the key is held |
  | Toggle | press once to start looping, press again to stop |

- Packs of up to 100 sounds: set each sound's MIDI note, name and mode.
- One click builds the plugins, or installs them straight into `~/.lv2` and `~/.vst3`.
- Plugins have Volume and Velocity controls and 32 voices, play at any sample rate, and export correctly when the DAW renders faster than real time.

## Install (Ubuntu / Debian)

```bash
sudo apt install git python3-venv ffmpeg build-essential pkg-config
git clone --recursive https://github.com/MindFarter/Vundu_VST3.git
cd Vundu_VST3
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

If you cloned without `--recursive`, run `git submodule update --init --recursive` to fetch [DPF](https://github.com/DISTRHO/DPF), which builds the plugins.

## Run

```bash
source .venv/bin/activate
python3 vundu_vst3.py
```

Open <http://localhost:8765>. Use `localhost`, not `0.0.0.0`: browsers only allow the microphone on localhost. Boards on your network reach the server at `http://<this computer's IP>:8765`.

Settings, as environment variables:

| Variable | Default | What |
|---|---|---|
| `VUNDU_PORT` | `8765` | port |
| `VUNDU_HOST` | `0.0.0.0` | address to listen on. `0.0.0.0` lets boards on your home network reach it; `127.0.0.1` = this computer only |
| `VUNDU_DATA` | `./data` | where recordings, packs and exports are kept |
| `VUNDU_TOKEN` | empty | if set, boards must send it in the `X-Vundu-Token` header (an extra check for board requests; it is not a login for the web UI) |

Board passwords (for boards the server pulls from) are saved as plain text in `data/devices.json`, because the server needs them to log in to the board. Keep your `data/` folder private.

## Using it

1. **Record**: choose a microphone on this computer, mono or stereo, give it a name and press Record. When you stop, it opens in the Editor.
2. **Boards**: boards that say hello appear by themselves; add web-server-widget boards by IP. Press Record and Stop, or fetch their recordings. Set the recording time limit here (it applies to the Record tab too).
3. **Sounds**: everything recorded or added. Play, rename, delete; drop files on the page to add them. **Edit** opens a sound in the Editor.
4. **Editor**: open a sound, or **Open from computer** to bring in any audio file. Then:
   - drag the orange **S** and **E** markers around the part you want, or type exact times;
   - **Save selection as new sound** keeps that part as its own sound; repeat for as many parts as you want;
   - or **Save** to keep the trim on this sound, and set the yellow **L** loop markers for Loop and Toggle modes;
   - scroll on the waveform to zoom, drag an empty part to move, click to set the play position;
   - **Play trimmed**, **Play loop**, **From position**, and **Preview result** (saves, then plays it exactly as it will be exported).
5. **Packs**: create a pack, add up to 100 sounds, set their notes and modes, then press **Build LV2 + VST3**, **Install on this computer**, **Export SFZ** or **Audio folder**.

In your DAW, rescan plugins, then load the pack (named after it) as an instrument on a MIDI track. Notes start at C2 (MIDI 36) by default.

The **audio folder** export is for Audacity and other editors: one WAV per sound with plain names (`001 Car passing.wav`), trimmed and normalised as you set them. Loops are saved once, with their loop points inside the file.

## Boards

See [docs/BOARD.md](docs/BOARD.md) for the firmware side and [docs/API.md](docs/API.md) for every request. `examples/esp32_push_test/` has an Arduino sketch to test with an ESP32 and a PDM mic.

## Project layout

```
vundu_vst3.py      start here
server/vundu/      local server (FastAPI): app.py (API), audio.py, export.py, store.py, static/ (UI)
plugin/
  template/        sampler plugin source (disk streaming); built for each pack, sounds go in its resources folder
  dpf/             DPF plugin framework (git submodule)
docs/              API and board guides
examples/          ESP32 test sketch
tests/             end-to-end tests
.github/workflows/ runs the tests on every push
```

## Tests

```bash
pip install -r requirements-dev.txt
python3 -m pytest tests -q
```

The tests run the whole API, including a fake LCD Wizard board, a 3-minute live recording and the time limit, build a real plugin, and play it through an LV2 host, including a long looped sound that has to stream from disk.

## Platform support

The server runs anywhere Python and ffmpeg run. Plugin building is tested on Linux (x86_64); building plugins on macOS and Windows is not tested yet.

## Licence

MIT © 2026 [MindFarter](https://github.com/MindFarter). See [LICENSE](LICENSE).

The sounds in a pack belong to whoever recorded them.

## Attribution

The LV2 and VST3 plugins are built with **[DPF - DISTRHO Plugin Framework](https://github.com/DISTRHO/DPF)** by Filipe Coelho (falkTX), Copyright (C) 2012-2025 Filipe Coelho, used under the [ISC licence](https://github.com/DISTRHO/DPF?tab=ISC-1-ov-file). DPF is included as a git submodule in `plugin/dpf`, and its code is part of every plugin Vundu_VST3 builds, so each exported `.lv2` and `.vst3` folder includes DPF's licence as `LICENSE-DPF.txt`.

The full licence texts and the other software Vundu_VST3 uses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
