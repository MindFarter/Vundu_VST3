"""End-to-end check of the server: board push, live stream, pull from an LCD Wizard board,
MP3 conversion, packs and all exports. Needs ffmpeg, and DPF for the plugin test.
Run from the repo root:  python3 -m pytest tests -q"""
import io, json, math, os, struct, subprocess, sys, tempfile, threading, wave, zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["VUNDU_DATA"] = tempfile.mkdtemp(prefix="vundu_test_")
sys.path.insert(0, str(ROOT / "server"))

from fastapi.testclient import TestClient  # noqa: E402
from vundu.app import app                   # noqa: E402

c = TestClient(app)


def tone(freq=440, secs=0.3, rate=16000):
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(rate * secs)))


def wav_bytes(pcm, rate=16000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return b.getvalue()


def test_board_push_and_live():
    assert c.post("/api/v1/devices/hello", json={"id": "desk1", "board": "ESP32 DevKit", "has_sd": True}).json()["ok"]
    # SD-card file upload
    r = c.post("/api/v1/upload?name=kick.wav&device=desk1", content=wav_bytes(tone(60)))
    assert r.status_code == 200 and r.json()["rate"] == 16000
    # live stream in 3 chunks, the last with a stray half frame
    sid = c.post("/api/v1/live/start", json={"device": "desk1", "rate": 16000, "bits": 16, "name": "snare"}).json()["session"]
    pcm = tone(200, 0.5)
    for part in (pcm[:4000], pcm[4000:9000], pcm[9000:] + b"\x01"):
        assert c.post(f"/api/v1/live/{sid}/chunk", content=part).status_code == 200
    r = c.post(f"/api/v1/live/{sid}/stop").json()
    assert r["file"] == "snare.wav" and abs(r["duration"] - 0.5) < 0.01
    # command queue: UI sends, board gets it once
    c.post("/api/v1/devices/desk1/send", json={"command": "record_start"})
    assert c.get("/api/v1/devices/desk1/command").json()["command"] == "record_start"
    assert c.get("/api/v1/devices/desk1/command").json()["command"] == "none"
    # the user's time limit stops a live recording; 0 means no limit
    assert c.put("/api/v1/settings", json={"max_seconds": 1}).json()["max_seconds"] == 1
    assert c.post("/api/v1/devices/hello", json={"id": "desk1"}).json()["max_seconds"] == 1
    sid = c.post("/api/v1/live/start", json={"rate": 16000, "bits": 16, "name": "capped"}).json()["session"]
    r = c.post(f"/api/v1/live/{sid}/chunk", content=tone(100, 1.5)).json()
    assert r["stop"] and r["seconds"] == 1.0
    assert abs(c.post(f"/api/v1/live/{sid}/stop").json()["duration"] - 1.0) < 0.01
    c.put("/api/v1/settings", json={"max_seconds": 0})
    # no size cap: a long recording (3 minutes) goes through
    sid = c.post("/api/v1/live/start", json={"rate": 16000, "bits": 16, "name": "long"}).json()["session"]
    chunk = tone(300, 10)
    for _ in range(18):
        assert not c.post(f"/api/v1/live/{sid}/chunk", content=chunk).json()["stop"]
    assert abs(c.post(f"/api/v1/live/{sid}/stop").json()["duration"] - 180) < 0.01
    # bad input is refused
    assert c.post("/api/v1/live/start", json={"rate": 5, "bits": 16}).status_code == 400
    assert c.post("/api/v1/live/start", json={"rate": "abc"}).status_code == 400
    pid = c.post("/api/v1/packs", json={"name": "bad"}).json()["id"]
    assert c.put(f"/api/v1/packs/{pid}", json={"sounds": [{"file": "snare.wav"}]}).status_code == 400   # no note
    assert c.post("/api/v1/upload?name=x.wav", content=b"not audio").status_code == 400


def test_pull_from_lcd_wizard_board():
    hat = wav_bytes(tone(3000, 0.2))

    class Board(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if self.path == "/api/samples":
                body, ctype = json.dumps({"files": [{"name": "hat.wav", "path": "/rec/hat.wav", "size": len(hat)}]}).encode(), "application/json"
            elif self.path == "/rec/hat.wav":
                body, ctype = hat, "audio/wav"
            else:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body)

    srv = HTTPServer(("127.0.0.1", 0), Board)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c.post("/api/v1/devices", json={"name": "wiz", "ip": f"127.0.0.1:{srv.server_port}"})
    assert c.post("/api/v1/devices/wiz/pull").json()["downloaded"] == ["hat.wav"]
    assert c.post("/api/v1/devices/wiz/pull").json()["downloaded"] == []   # not fetched twice
    srv.shutdown()


def test_mp3_to_wav_and_exports():
    mp3 = Path(os.environ["VUNDU_DATA"]) / "bass.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=110:d=0.4", "-b:a", "320k", str(mp3)], check=True)
    r = c.post("/api/v1/library/upload", files=[("files", ("bass.mp3", mp3.read_bytes(), "audio/mpeg"))]).json()
    assert r["added"][0]["file"] == "bass.wav" and r["added"][0]["bits"] == 24

    p = c.post("/api/v1/packs", json={"name": "Test Kit", "author": "MindFarter"}).json()
    # trim + loop edit on the 3-minute recording
    e = c.put("/api/v1/library/long.wav/edit", json={"start": 10, "end": 70, "loopStart": 20, "loopEnd": 50,
                                                     "crossfade": 0.02, "mode": "loop"})
    assert e.status_code == 200, e.text
    assert c.put("/api/v1/library/long.wav/edit", json={"loopStart": 80}).status_code == 400   # outside the trim
    pk = c.get("/api/v1/library/long.wav/peaks?start=0&end=180&n=100").json()
    assert len(pk["peaks"]) == 100 and abs(pk["duration"] - 180) < 0.01
    ren = c.get("/api/v1/library/long.wav/rendered")
    with wave.open(io.BytesIO(ren.content)) as w:      # loop mode: trimmed 10-70, cut at loop end (50) -> 40 s
        assert abs(w.getnframes() / w.getframerate() - 40) < 0.01
    assert b"smpl" in ren.content
    # save a selection as a new sound (24-bit, original rate); the source is untouched
    cap = c.post("/api/v1/library/long.wav/capture", json={"start": 30, "end": 32.5, "name": "bird bit"}).json()
    assert cap["file"] == "bird bit.wav" and abs(cap["duration"] - 2.5) < 0.001 and cap["bits"] == 24
    assert c.post("/api/v1/library/long.wav/capture", json={"start": 5, "end": 5}).status_code == 400

    sounds = [{"file": f, "note": 36 + i} for i, f in enumerate(["kick.wav", "snare.wav", "hat.wav", "bass.wav", "long.wav"])]
    r = c.put(f"/api/v1/packs/{p['id']}", json={"sounds": sounds})
    assert r.status_code == 200 and r.json()["sounds"][4]["mode"] == "loop"   # took the sound's own mode
    # duplicate notes and over-100 packs are refused
    assert c.put(f"/api/v1/packs/{p['id']}", json={"sounds": sounds + [{"file": "kick.wav", "note": 36}]}).status_code == 400
    assert c.put(f"/api/v1/packs/{p['id']}", json={"sounds": [{"file": "kick.wav", "note": i % 128} for i in range(101)]}).status_code == 400
    # a sound in a pack can't be deleted
    assert c.delete("/api/v1/library/kick.wav").status_code == 409

    z = zipfile.ZipFile(io.BytesIO(c.post(f"/api/v1/packs/{p['id']}/export/sfz").content))
    sfz = next(n for n in z.namelist() if n.endswith(".sfz"))
    text = z.read(sfz).decode()
    assert "key=39" in text and "loop_start=160000 loop_end=639999" in text      # 10 s and 40 s into the trim, 16 kHz
    assert len([n for n in z.namelist() if n.endswith(".wav")]) == 5
    z = zipfile.ZipFile(io.BytesIO(c.post(f"/api/v1/packs/{p['id']}/export/audio").content))
    wavs = sorted(n for n in z.namelist() if n.endswith(".wav"))
    assert len(wavs) == 5 and wavs[0].endswith("001 kick.wav")             # plain names, no notes

    if not (ROOT / "plugin" / "dpf" / "Makefile.plugins.mk").exists():
        return
    r = c.post(f"/api/v1/packs/{p['id']}/export/plugin")
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert any(n.endswith(".lv2/manifest.ttl") for n in names)
    assert any(".vst3/Contents/" in n and n.endswith(".so") for n in names)
    assert any(n.endswith(".lv2/resources/pack.txt") for n in names)
    assert any(n.endswith(".vst3/Contents/Resources/pack.txt") for n in names)
    assert any(n.endswith(".lv2/LICENSE-DPF.txt") for n in names) and any(n.endswith(".vst3/LICENSE-DPF.txt") for n in names)
    # play notes through the built LV2 and check the level of each second
    out = Path(os.environ["VUNDU_DATA"]) / "exports" / p["id"] / "plugin" / "vundu_test_kit"
    lv2 = out / "vundu_test_kit.lv2"
    host = Path(os.environ["VUNDU_DATA"]) / "lv2_play_test"
    subprocess.run(["cc", f"-I{ROOT}/plugin/dpf/distrho/src", str(ROOT / "tests" / "lv2_play_test.c"), "-ldl", "-lm", "-o", str(host)], check=True)
    uri = next(l for l in (lv2 / "manifest.ttl").read_text().split() if l.startswith("<https")).strip("<>")

    def levels(secs, *events):
        r = subprocess.run([str(host), str(lv2 / "vundu_test_kit_dsp.so"), f"{lv2}/", uri, str(secs), *events],
                           capture_output=True, text=True, check=True)
        return [float(l.split()[1]) for l in r.stdout.split("\n") if l]

    for n in (36, 37, 38, 39):                      # short sounds, held in memory
        assert levels(1, f"on:{n}@0")[0] > 0.01
    assert max(levels(1, "on:60@0")) == 0           # no sound on that note
    # the long recording loops (loop 20-50 s of the original = 30 s) while held: still playing at 45 s,
    # which needs disk streaming, and silent right after the note-off
    lv = levels(48, "on:40@0", "off:40@46")
    assert all(x > 0.01 for x in lv[:45]), lv
    assert lv[-1] == 0
