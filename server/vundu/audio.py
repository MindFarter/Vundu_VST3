"""Audio helpers. ffmpeg does the decoding and converting."""
import json, shutil, struct, subprocess, wave
from pathlib import Path

def have_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_name,sample_rate,channels,bits_per_sample,bits_per_raw_sample:format=duration",
         "-of", "json", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        raise ValueError("Not an audio file ffmpeg can read")
    j = json.loads(out.stdout)
    if not j.get("streams"):
        raise ValueError("No audio in that file")
    s = j["streams"][0]
    bits = int(s.get("bits_per_sample") or s.get("bits_per_raw_sample") or 0)
    return {"codec": s.get("codec_name"), "rate": int(s.get("sample_rate", 0)),
            "channels": int(s.get("channels", 0)), "bits": bits,
            "duration": round(float(j.get("format", {}).get("duration", 0) or 0), 3)}


def to_wav(src: Path, dst: Path) -> None:
    """Any format ffmpeg reads (MP3, FLAC, OGG, M4A...) to WAV.
    Keeps the original sample rate and channels and writes 24-bit PCM, so the
    decoded audio loses nothing more (an MP3 decodes to more than 16 bits of detail)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-map_metadata", "-1",
                        "-c:a", "pcm_s24le", str(dst)], capture_output=True, text=True)
    if r.returncode != 0:
        dst.unlink(missing_ok=True)
        raise ValueError("Conversion failed: " + r.stderr.strip()[-300:])


def pcm_to_wav(pcm_path: Path, dst: Path, rate: int, bits: int, channels: int) -> None:
    """Wrap raw little-endian PCM from a board into a WAV file."""
    with open(pcm_path, "rb") as f, wave.open(str(dst), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(bits // 8)
        w.setframerate(rate)
        while chunk := f.read(1 << 20):
            if bits == 8:  # WAV 8-bit is unsigned; boards send signed
                chunk = bytes((b + 128) & 0xFF for b in chunk)
            w.writeframes(chunk)


# ---- editing: trim, loop, crossfade, normalise ------------------------------
import numpy as np  # noqa: E402

_cache: dict = {}   # last few decoded files, for the waveform view


def decode(path: Path) -> tuple[np.ndarray, int]:
    """Whole file as float32 (frames, channels) at its own rate."""
    info = probe(path)
    ch = min(2, max(1, info["channels"]))     # surround files are folded down to stereo
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", str(ch), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode != 0:
        raise ValueError(f"Could not read {path.name}")
    data = np.frombuffer(r.stdout, dtype="<f4")
    return data[: len(data) // ch * ch].reshape(-1, ch), info["rate"]


def _mono(path: Path) -> tuple[np.ndarray, int]:
    key = (str(path), path.stat().st_mtime)
    if key not in _cache:
        data, rate = decode(path)
        if len(_cache) >= 3:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (data.mean(axis=1) if data.shape[1] > 1 else data[:, 0], rate)
    return _cache[key]


def peaks(path: Path, start: float, end: float | None, n: int) -> dict:
    """min/max pairs for n columns between start and end seconds."""
    mono, rate = _mono(path)
    a = max(0, int(start * rate))
    b = len(mono) if end is None else min(len(mono), int(end * rate))
    n = max(1, min(n, 4000))
    seg = mono[a:b]
    if len(seg) == 0:
        return {"rate": rate, "duration": len(mono) / rate, "peaks": []}
    edges = np.linspace(0, len(seg), n + 1).astype(int)
    out = []
    for i in range(n):
        x = seg[edges[i]:max(edges[i + 1], edges[i] + 1)]
        out.append([round(float(x.min()), 4), round(float(x.max()), 4)])
    return {"rate": rate, "duration": len(mono) / rate, "peaks": out}


def render(path: Path, edit: dict, mode: str) -> tuple[np.ndarray, int, tuple[int, int] | None]:
    """The sound as it will be used: trimmed, loop crossfaded, normalised.
    Returns audio, rate and the loop (start, end-exclusive) in frames, or None when not looping."""
    data, rate = decode(path)
    s = max(0, int(round((edit.get("start") or 0) * rate)))
    e = len(data) if edit.get("end") is None else min(len(data), int(round(edit["end"] * rate)))
    if e - s < 2:
        raise ValueError(f"{path.name}: the trimmed part is empty")
    data = data[s:e].copy()
    loop = None
    if mode in ("loop", "toggle"):
        ls = 0 if edit.get("loopStart") is None else int(round(edit["loopStart"] * rate)) - s
        le = len(data) if edit.get("loopEnd") is None else int(round(edit["loopEnd"] * rate)) - s
        ls, le = max(0, min(ls, len(data))), max(0, min(le, len(data)))
        if le - ls < 2:
            ls, le = 0, len(data)
        xf = min(int((edit.get("crossfade") or 0) * rate), ls, le - ls)
        if xf > 0:   # equal-power blend of the loop's end into what leads up to its start
            t = np.linspace(0, 1, xf, dtype=np.float32)[:, None]
            data[le - xf:le] = data[le - xf:le] * np.cos(t * np.pi / 2) + data[ls - xf:ls] * np.sin(t * np.pi / 2)
        data = data[:le]      # a loop never plays past its end, so drop the tail
        loop = (ls, le)
    if edit.get("normalize"):
        peak = float(np.abs(data).max())
        if peak > 0:
            data *= 10 ** (-1 / 20) / peak   # peak at -1 dBFS
    return data, rate, loop


def write_wav24(dst: Path, data: np.ndarray, rate: int, loop: tuple[int, int] | None = None) -> None:
    """24-bit PCM WAV. A loop goes in a 'smpl' chunk, which samplers read."""
    ch = data.shape[1]
    pcm = (np.clip(data, -1, 1) * 8388607).round().astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * ch * 3, ch * 3, 24)
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    if loop:
        smpl = struct.pack("<9I", 0, 0, int(1e9 / rate), 60, 0, 0, 0, 1, 0) + struct.pack("<6I", 0, 0, loop[0], loop[1] - 1, 0, 0)
        chunks += b"smpl" + struct.pack("<I", len(smpl)) + smpl
    chunks += b"data" + struct.pack("<I", len(pcm)) + pcm + (b"\0" if len(pcm) & 1 else b"")
    dst.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks)
