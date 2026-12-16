# Changelog

All notable changes to Vundu_VST3 are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- Bad input (a non-numeric `rate`, a pack sound without a `note`) now gives a clear 400 error instead of a 500.
- Leftover files from recordings that never finished are cleared from `data/tmp` at start-up.
- Two plugin builds at the same time no longer wipe each other's folders.

### Changed
- README and the start-up message say clearly that Vundu_VST3 is made for a private home network.
- Dependencies have upper version limits.
- Tests run on every push (GitHub Actions), including the plugin build.

## [0.0.3] - 2026-12-12

### Added
- **Record** tab: record from any microphone connected to the computer. Choose the device, mono or stereo, see a level meter. Recorded raw (no echo cancelling, noise removal or automatic volume) as 24-bit WAV at the sound card's rate, through the same live API as boards, so the time limit applies.
- **Editor** tab: the waveform editor now has its own tab. Open any sound from a list, or open an audio file from the computer.
- **Save selection as new sound**: keep the part between the S and E markers as a new sound, as many times as you like from one recording (`POST /library/{file}/capture`).
- Attribution for DPF (ISC licence) in the README, and `THIRD_PARTY_NOTICES.md` with the full licence texts.
- Every exported `.lv2` and `.vst3` folder includes `LICENSE.txt` (Vundu_VST3, MIT) and `LICENSE-DPF.txt` (DPF, ISC).
- The start script prints the `http://localhost:8765` address, since browsers only allow the microphone on localhost.

### Changed
- Sounds tab: **Edit** now opens the sound in the Editor tab.

## [0.0.2] - 2026-12-12

### Added
- Start with `python3 vundu_vst3.py` from the project folder.
- Waveform editor in Sounds: drag markers to trim and set loop points, zoom and move, play the trim, the loop, from a position, or the exported result. Loop crossfade (equal-power) and normalise to -1 dB. Edits are saved per sound; the original recording is never changed.
- Four playback modes per sound: one-shot, hold, loop and toggle (press to start, press again to stop).
- Recording time limit set by the user (Boards tab; 0 = no limit). Boards get it in the hello answer and with Record commands; live chunks answer `"stop":true` when it's reached.
- Sounds tab: search and filter by mode; mode and "edited" badges.
- Exported WAVs carry loop points in a `smpl` chunk; SFZ export writes `loop_start`/`loop_end` and the mode.
- Settings API (`/settings`), edit, waveform peaks and rendered-preview APIs.

### Changed
- Plugins no longer build the sounds into the plugin file. Each `.lv2` and `.vst3` folder holds the sounds as WAV files with a `pack.txt`; short sounds load into memory and long ones stream from disk, so there is no length limit.
- Plugins wait for the disk when a DAW renders faster than real time, so exports are complete.
- Audio folder export (Audacity) uses plain names like `001 Car passing.wav`, without MIDI notes.
- Packs store a `mode` per sound; v0.0.1 packs are upgraded on load.
- The 200 MB upload limit is gone.
- The server package moved from `server/vundu_vst3/` to `server/vundu/`; `server/run.py` is replaced by `vundu_vst3.py`.

### Requirements
- `numpy` added.

## [0.0.1] - 2026-12-12

### Added
- Local server (FastAPI) with a dark black/orange/yellow web UI on port 8765.
- Board API for any ESP32 LCD Wizard design:
  - push mode: hello, command polling, file upload from SD card, live PCM streaming;
  - pull mode: the server fetches recordings from a board running the LCD Wizard web server widget.
- Sound library: upload WAV, MP3, FLAC, OGG, M4A, AIFF, Opus; non-WAV files are converted to 24-bit WAV at their original sample rate.
- Packs of up to 100 sounds, each on its own MIDI note, one-shot or note-off.
- Exports: real LV2 and VST3 instrument plugins (built with DPF, sounds embedded), SFZ, and an audio folder for Audacity.
- "Install on this computer" copies the plugins to `~/.lv2` and `~/.vst3`.
- Tests: end-to-end API test, plus an LV2 host check that every pad of a built plugin makes sound.
- Arduino test sketch for pushing recordings from an ESP32 with a PDM microphone.
