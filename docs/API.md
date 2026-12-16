# Vundu_VST3 API (v1)

Base address: `http://<computer-ip>:8765/api/v1`. All JSON unless stated.
If the server was started with `VUNDU_TOKEN=...`, board requests must send the header `X-Vundu-Token: <token>`.

A board can talk to the server in either of two ways, or both.

## 1. Push mode: the board sends to the server

The web UI's Record tab uses the same live API for microphones on the computer (`"device":"computer"`).

For boards whose firmware can make HTTP requests (Arduino `HTTPClient`, ESP-IDF `esp_http_client`).

| Method | Path | Body | Answer |
|---|---|---|---|
| POST | `/devices/hello` | `{"id":"esp32-1","name":"Desk sampler","board":"ESP32 DevKit","mic":"SPM1423","has_sd":true,"ip":"192.168.1.50"}` (only `id` is required) | `{"ok":true,"device":"esp32-1","server_version":"0.0.2","max_seconds":0}` |
| GET | `/devices/{id}/command` | none | `{"command":"none"}`, or `record_start` / `record_stop` / `upload_all`, with optional `name` and `seconds` (the time limit; 0 = none). Each command is handed out once. Poll every 1-2 s. |
| POST | `/upload?name=kick.wav&device=esp32-1` | the file itself as the raw body (WAV, or MP3/FLAC/OGG...) | `{"file":"kick.wav","rate":16000,"channels":1,"bits":16,"duration":0.42,...}` |
| POST | `/live/start` | `{"device":"esp32-1","rate":16000,"bits":16,"channels":1,"name":"snare"}` | `{"session":"a1b2c3d4e5"}` |
| POST | `/live/{session}/chunk` | raw little-endian signed PCM, any length | `{"ok":true,"seconds":1.28,"stop":false}`. `"stop":true` means the time limit is reached: audio past it is dropped, so call `stop`. |
| POST | `/live/{session}/stop` | none | the saved file, as for `/upload` |

Formats: rate 8000-192000, bits 8/16/24/32, 1 or 2 channels. There is no size or length limit, except the
live time limit the user sets in the UI (`max_seconds`, 0 = none). Uploaded files are never cut.

Typical flows:
- **Live:** `hello` → poll `command` → on `record_start`: `live/start`, send chunks, keep polling every few chunks → on `record_stop`: `live/stop`.
- **SD card:** record to the card on the board → on `upload_all` (or when the user presses a button on the screen): `POST /upload` once per file.

## 2. Pull mode: the server fetches from the board

For boards running only the LCD Wizard **web server widget** (the board serves, the server asks).
Add the board in the UI (Boards → Add a board by IP). The board needs two routes:

| Route on the board | Method | Must return |
|---|---|---|
| list route, default `/api/samples` | GET | `{"files":[{"name":"kick.wav","path":"/rec/kick.wav","size":12345}]}`. `path` is where the file can be downloaded; files in the site folder are served as-is. A plain list of paths also works. |
| record route, default `/api/record` | POST | Gets `action=start` or `action=stop` as a form field. Optional: only needed for the Record/Stop buttons. |

The server sends `X-LW: 1` on every request, and HTTP Basic auth if a user and password are set for the board.
Files already fetched (same path and size) are not fetched again.

## 3. Used by the web UI

| Method | Path | What |
|---|---|---|
| GET | `/status` | version, whether ffmpeg and the plugin builder are present |
| GET/PUT | `/settings` | `{"max_seconds": 0}`: longest live recording, 0 = no limit |
| GET/POST | `/devices` | list boards / add a pull-mode board `{"name","ip","list_route","record_route","user","password","board","mic","has_sd"}` |
| DELETE | `/devices/{id}` | forget a board |
| POST | `/devices/{id}/send` | `{"command":"record_start" \| "record_stop" \| "upload_all"}` |
| POST | `/devices/{id}/pull` | fetch new recordings from a pull-mode board |
| GET | `/live` | live recordings in progress |
| GET | `/library` | all sounds with rate, bits, channels, length |
| POST | `/library/upload` | multipart, field `files` (several allowed) |
| GET | `/library/{file}/audio` | the WAV, as recorded |
| GET/PUT | `/library/{file}/edit` | `{"start":0.8,"end":7.4,"loopStart":2,"loopEnd":6,"crossfade":0.01,"normalize":false,"mode":"loop"}`. Seconds in the original file; `null` = start/end of the sound. The WAV itself is never changed. |
| GET | `/library/{file}/peaks?start=&end=&n=` | `n` min/max pairs for the waveform between two times |
| GET | `/library/{file}/rendered?mode=` | the sound with its edit applied, exactly as exports use it |
| POST | `/library/{file}/capture` | `{"start":30,"end":32.5,"name":"bird bit","normalize":false}`: saves that part as a new 24-bit WAV at the original rate; the source stays as it is |
| POST | `/library/{file}/rename` | `{"to":"new name"}` |
| DELETE | `/library/{file}` | refused (409) while a pack uses it |
| GET/POST | `/packs` | list / create `{"name","author"}` |
| GET/PUT/DELETE | `/packs/{id}` | read / update `{"name","author","sounds":[{"file","note","mode","name"}]}` (max 100 sounds, one per MIDI note; `mode` is `oneshot`, `hold`, `loop` or `toggle` and defaults to the sound's own) / delete |
| POST | `/packs/{id}/export/plugin` | zip with `<name>.lv2` and `<name>.vst3` |
| POST | `/packs/{id}/export/sfz` | zip with `.sfz` + `samples/` |
| POST | `/packs/{id}/export/audio` | zip with numbered WAVs for Audacity |
| POST | `/packs/{id}/install` | builds the plugin and copies it to `~/.lv2` and `~/.vst3` |

Interactive docs while the server runs: `http://localhost:8765/docs`.
