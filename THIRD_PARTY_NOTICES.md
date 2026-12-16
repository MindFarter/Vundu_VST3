# Third-party notices

Vundu_VST3 is MIT licensed (see [LICENSE](LICENSE)). It uses the following third-party software.

## DPF - DISTRHO Plugin Framework

- Project: <https://github.com/DISTRHO/DPF>
- Licence: ISC (<https://github.com/DISTRHO/DPF?tab=ISC-1-ov-file>)
- Used for: building the LV2 and VST3 plugins. DPF is included as a git submodule in `plugin/dpf`, and its code is compiled into every plugin Vundu_VST3 builds. Each exported `.lv2` and `.vst3` folder carries this licence as `LICENSE-DPF.txt`.

```
Copyright (C) 2012-2025 Filipe Coelho <falktx@falktx.com>

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM
LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR
OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
```

## Python packages

Installed with pip from `requirements.txt`, under their own licences: FastAPI (MIT), Uvicorn (BSD-3-Clause), python-multipart (Apache-2.0), NumPy (BSD-3-Clause).

## ffmpeg

Vundu_VST3 runs the `ffmpeg` and `ffprobe` programs installed on your system to read and convert audio. ffmpeg is not included in this project; it is licensed under the LGPL/GPL by its authors (<https://ffmpeg.org/legal.html>).
