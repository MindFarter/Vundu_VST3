# Making a board work with Vundu_VST3

Any ESP32 board from LCD Wizard can be a sampler: a bare DevKit with a separate screen, or a dev board with a built-in screen and SD card. Any microphone works if the firmware can read it: PDM mics (SPM1423, MP34DT01), I2S mics (INMP441, ICS-43434, SPH0645), or an I2S audio codec board.

The server doesn't care which board or mic it is. It only needs audio in one of these forms:

| How the board records | How it reaches the server | API |
|---|---|---|
| Streams while recording | push, chunk by chunk | `/live/start`, `/live/{id}/chunk`, `/live/{id}/stop` |
| Records a WAV to its SD card or flash | push, one file at a time | `/upload` |
| Records a WAV into the web server widget's site folder | pull, the server downloads it | the board's list route (`/api/samples`) |

See [API.md](API.md) for the exact requests.

## Time limit

The user sets the longest live recording in the UI (Boards → Recording time limit; 0 = no limit). The board gets it in the `hello` answer (`max_seconds`) and with each `record_start` command (`seconds`). During live streaming, the chunk answer says `"stop":true` when the limit is reached. Boards that record to an SD card should stop there themselves; files uploaded afterwards are never cut.

## Recording format

16 kHz, 16-bit mono is a good start for small boards (32 KB per second). Boards with a better mic and more memory can send up to 192 kHz, 32-bit, stereo. The server keeps whatever it receives; plugins resample to the DAW's rate.

## Memory

Boards without PSRAM (e.g. the ESP32-WROOM-32 DevKit) only hold a few seconds of audio in RAM, so either stream live or write to an SD card as you record. Boards with PSRAM can buffer longer clips.

## Pins on the classic ESP32

Don't use GPIO 6-11 (header labels CLK, SD0, SD1, SD2, SD3, CMD on most DevKits): they connect to the flash chip.

## Testing without the LCD Wizard design

`examples/esp32_push_test/esp32_push_test.ino` is a small Arduino sketch (Arduino-ESP32 core 3.x) that streams a PDM mic to the server when you press Record in the UI. Set the Wi-Fi details, the server address and the two mic pins at the top.

## Pull mode with the LCD Wizard web server widget

1. In the web server widget, use the SD card (or flash) as storage and save recordings in a folder inside the site folder, e.g. `/www/rec/`. Files in the site folder can be downloaded by path.
2. Add a GET route `/api/samples` that returns the JSON list described in API.md.
3. Optional: add a POST route `/api/record` that reads the `action` field (`start` / `stop`) and starts or stops recording.
4. In Vundu_VST3, go to Boards → Add a board by IP. If you ticked the routes for a password, enter the widget's user and password.
