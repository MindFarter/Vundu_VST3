"""Vundu_VST3 local server: web UI + the API that ESP32 LCD Wizard boards talk to."""
import base64, json, os, shutil, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from . import __version__, audio, export, store

app = FastAPI(title="Vundu_VST3", version=__version__)
STATIC = Path(__file__).parent / "static"
TOKEN = os.environ.get("VUNDU_TOKEN", "")          # optional shared key for boards
AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac", ".aif", ".aiff", ".opus", ".wma"}
LIVE: dict = {}                                     # live recording sessions in progress


def _check_token(token: str | None):
    if TOKEN and token != TOKEN:
        raise HTTPException(401, "Wrong or missing X-Vundu-Token")


def _err(fn, *a):
    try:
        return fn(*a)
    except FileNotFoundError as e:
        raise HTTPException(404, f"Not found: {e}")
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, f"Bad input: {e}")
    except RuntimeError as e:
        raise HTTPException(500, str(e))


def _add_to_library(tmp: Path, original_name: str, device: str | None = None) -> dict:
    """Stores an uploaded file in the library. WAV stays as it is, anything else becomes 24-bit WAV."""
    try:
        audio.probe(tmp)
        dst = store.unique_path(store.LIBRARY, store.safe_name(original_name, ".wav"))
        if Path(original_name).suffix.lower() == ".wav" and audio.probe(tmp)["codec"].startswith("pcm"):
            shutil.move(tmp, dst)
        else:
            audio.to_wav(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    if device:
        store.update_device(device, last_file=dst.name, last_seen=int(time.time()))
    return {"file": dst.name, **audio.probe(dst)}


async def _save_body(request: Request, dst: Path):
    size = 0
    with open(dst, "wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            f.write(chunk)
    if size == 0:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, "Empty body")


# ======================= status ============================================
@app.get("/api/v1/status")
def status():
    return {"name": "Vundu_VST3", "version": __version__, "ffmpeg": audio.have_ffmpeg(),
            "plugin_builder": (export.DPF / "Makefile.plugins.mk").exists(),
            "max_sounds": store.MAX_SOUNDS, "token_required": bool(TOKEN), "modes": store.MODES}


@app.get("/api/v1/settings")
def settings_get():
    return store.get_settings()


@app.put("/api/v1/settings")
def settings_put(body: dict):
    try:
        secs = float(body.get("max_seconds", 0) or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "max_seconds must be a number")
    if secs < 0:
        raise HTTPException(400, "max_seconds can't be negative")
    return store.set_settings(max_seconds=secs)


# ======================= boards: push (board -> server) ====================
@app.post("/api/v1/devices/hello")
def device_hello(request: Request, info: dict, x_vundu_token: str | None = Header(None)):
    _check_token(x_vundu_token)
    dev_id = store.safe_name(str(info.get("id", "")))
    if not dev_id or dev_id == "sound":
        raise HTTPException(400, "id is required")
    d = store.update_device(dev_id, name=info.get("name"), board=info.get("board"), mic=info.get("mic"),
                            has_sd=info.get("has_sd"), ip=info.get("ip") or request.client.host,
                            mode="push", last_seen=int(time.time()))
    return {"ok": True, "device": d["id"], "server_version": __version__,
            "max_seconds": store.get_settings()["max_seconds"]}


@app.get("/api/v1/devices/{dev_id}/command")
def device_command(dev_id: str, x_vundu_token: str | None = Header(None)):
    """Boards poll this. A command is handed out once, then cleared."""
    _check_token(x_vundu_token)
    d = store.load_devices().get(dev_id)
    if not d:
        raise HTTPException(404, "Say hello first")
    cmd = d.get("command") or {"command": "none"}
    store.update_device(dev_id, command={"command": "none"}, last_seen=int(time.time()))
    return cmd


@app.post("/api/v1/upload")
async def device_upload(request: Request, name: str = "recording.wav", device: str | None = None,
                        x_vundu_token: str | None = Header(None)):
    """A board sends one file (e.g. from its SD card) as the raw request body."""
    _check_token(x_vundu_token)
    tmp = store.TMP / f"up_{store.new_id()}{Path(name).suffix.lower() or '.wav'}"
    await _save_body(request, tmp)
    return _err(_add_to_library, tmp, name, device)


@app.post("/api/v1/live/start")
def live_start(info: dict, x_vundu_token: str | None = Header(None)):
    _check_token(x_vundu_token)
    try:
        rate, bits, ch = int(info.get("rate", 16000)), int(info.get("bits", 16)), int(info.get("channels", 1))
    except (TypeError, ValueError):
        raise HTTPException(400, "rate, bits and channels must be numbers")
    if not (8000 <= rate <= 192000 and bits in (8, 16, 24, 32) and ch in (1, 2)):
        raise HTTPException(400, "rate 8000-192000, bits 8/16/24/32, channels 1/2")
    sid = store.new_id()
    LIVE[sid] = {"rate": rate, "bits": bits, "channels": ch, "device": info.get("device"),
                 "name": info.get("name") or f"live_{time.strftime('%Y%m%d_%H%M%S')}",
                 "path": store.TMP / f"live_{sid}.pcm", "bytes": 0, "started": time.time()}
    LIVE[sid]["path"].touch()
    if info.get("device"):
        store.update_device(store.safe_name(info["device"]), recording=True, last_seen=int(time.time()))
    return {"session": sid}


@app.post("/api/v1/live/{sid}/chunk")
async def live_chunk(sid: str, request: Request, x_vundu_token: str | None = Header(None)):
    _check_token(x_vundu_token)
    s = LIVE.get(sid)
    if not s:
        raise HTTPException(404, "No such session")
    body = await request.body()
    bps = s["rate"] * s["channels"] * s["bits"] // 8
    limit = store.get_settings()["max_seconds"]
    if limit:                                  # the user's time limit: keep up to it, then tell the board to stop
        room = int(limit * bps) - s["bytes"]
        body = body[:max(0, room)]
    with open(s["path"], "ab") as f:
        f.write(body)
    s["bytes"] += len(body)
    secs = s["bytes"] / bps
    return {"ok": True, "seconds": round(secs, 2), "stop": bool(limit) and secs >= limit}


@app.post("/api/v1/live/{sid}/stop")
def live_stop(sid: str, x_vundu_token: str | None = Header(None)):
    _check_token(x_vundu_token)
    s = LIVE.pop(sid, None)
    if not s:
        raise HTTPException(404, "No such session")
    frame = s["channels"] * s["bits"] // 8
    with open(s["path"], "r+b") as f:          # drop a half frame at the end, if any
        f.truncate(s["bytes"] - s["bytes"] % frame)
    if s["device"]:
        store.update_device(store.safe_name(s["device"]), recording=False)
    if s["bytes"] < frame:
        s["path"].unlink(missing_ok=True)
        raise HTTPException(400, "Nothing was recorded")
    dst = store.unique_path(store.LIBRARY, store.safe_name(s["name"], ".wav"))
    audio.pcm_to_wav(s["path"], dst, s["rate"], s["bits"], s["channels"])
    s["path"].unlink(missing_ok=True)
    return {"file": dst.name, **audio.probe(dst)}


@app.get("/api/v1/live")
def live_list():
    return [{"session": k, "device": v["device"], "name": v["name"],
             "seconds": round(v["bytes"] / (v["rate"] * v["channels"] * v["bits"] // 8), 1)}
            for k, v in LIVE.items()]


# ======================= boards: managed from the UI =======================
@app.get("/api/v1/devices")
def devices():
    return [{k: v for k, v in d.items() if k != "password"} | {"has_password": bool(d.get("password"))}
            for d in store.load_devices().values()]


@app.post("/api/v1/devices")
def add_device(d: dict):
    """Add a board the server pulls from (the board runs the LCD Wizard web server widget)."""
    ip = str(d.get("ip", "")).strip()
    if not ip:
        raise HTTPException(400, "ip is required")
    dev_id = store.safe_name(d.get("id") or d.get("name") or ip.replace(".", "_"))
    return store.update_device(dev_id, name=d.get("name") or dev_id, ip=ip, mode="pull",
                               board=d.get("board"), mic=d.get("mic"), has_sd=d.get("has_sd"),
                               list_route=d.get("list_route") or "/api/samples",
                               record_route=d.get("record_route") or "/api/record",
                               user=d.get("user") or None, password=d.get("password") or None)


@app.delete("/api/v1/devices/{dev_id}")
def remove_device(dev_id: str):
    store.delete_device(dev_id)
    return {"ok": True}


@app.post("/api/v1/devices/{dev_id}/send")
def send_command(dev_id: str, cmd: dict):
    """record_start / record_stop / upload_all. Push boards get it on their next poll;
    pull boards get it straight away on their record route."""
    d = store.load_devices().get(dev_id) or {}
    if not d:
        raise HTTPException(404, "No such board")
    c = cmd.get("command")
    if c not in ("record_start", "record_stop", "upload_all"):
        raise HTTPException(400, "command must be record_start, record_stop or upload_all")
    if d.get("mode") == "pull":
        if c == "upload_all":
            return pull_from_board(dev_id)
        action = "start" if c == "record_start" else "stop"
        body = _board_request(d, d["record_route"], urllib.parse.urlencode({"action": action}).encode())
        return {"ok": True, "board": body[:500].decode(errors="replace")}
    store.update_device(dev_id, command={"command": c, "name": cmd.get("name"),
                                         "seconds": cmd.get("seconds") or store.get_settings()["max_seconds"],
                                         "issued": int(time.time())})
    return {"ok": True, "queued": c}


def _board_request(d: dict, path: str, data: bytes | None = None) -> bytes:
    url = f"http://{d['ip']}{path if path.startswith('/') else '/' + path}"
    req = urllib.request.Request(url, data=data, headers={"X-LW": "1"})
    if d.get("user") and d.get("password"):
        tok = base64.b64encode(f"{d['user']}:{d['password']}".encode()).decode()
        req.add_header("Authorization", f"Basic {tok}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except Exception as e:
        raise HTTPException(502, f"Board at {d['ip']} did not answer {path}: {e}")


@app.post("/api/v1/devices/{dev_id}/pull")
def pull_from_board(dev_id: str):
    """Fetch the board's list of recordings and download any the library doesn't have yet."""
    d = store.load_devices().get(dev_id)
    if not d or not d.get("ip"):
        raise HTTPException(404, "No such board")
    try:
        listing = json.loads(_board_request(d, d.get("list_route") or "/api/samples"))
    except json.JSONDecodeError:
        raise HTTPException(502, "Board's list route did not return JSON")
    files = listing.get("files", listing) if isinstance(listing, dict) else listing
    got, skipped = [], []
    pulled = set(d.get("pulled", []))
    for f in files:
        path = f.get("path") or f"/{f.get('name', '')}" if isinstance(f, dict) else str(f)
        key = f"{path}:{f.get('size', '') if isinstance(f, dict) else ''}"
        if key in pulled or not path.strip("/"):
            skipped.append(path); continue
        data = _board_request(d, urllib.parse.quote(path))
        tmp = store.TMP / f"pull_{store.new_id()}{Path(path).suffix.lower() or '.wav'}"
        tmp.write_bytes(data)
        try:
            got.append(_add_to_library(tmp, Path(path).name, dev_id)["file"])
            pulled.add(key)
        except ValueError as e:
            skipped.append(f"{path} ({e})")
    store.update_device(dev_id, pulled=sorted(pulled), last_seen=int(time.time()))
    return {"downloaded": got, "skipped": skipped}


# ======================= library ===========================================
@app.get("/api/v1/library")
def library():
    out = []
    for p in sorted(store.LIBRARY.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            e = store.get_edit(p.name)
            out.append({"file": p.name, "size": p.stat().st_size, "added": int(p.stat().st_mtime), **audio.probe(p),
                        "mode": e["mode"], "edited": e != store.EDIT_DEFAULTS})
        except ValueError:
            out.append({"file": p.name, "error": "unreadable"})
    return out


@app.post("/api/v1/library/upload")
async def library_upload(files: list[UploadFile] = File(...)):
    done, failed = [], []
    for uf in files:
        ext = Path(uf.filename or "").suffix.lower()
        if ext not in AUDIO_EXT:
            failed.append({"file": uf.filename, "error": "not an audio file"}); continue
        tmp = store.TMP / f"ui_{store.new_id()}{ext}"
        with open(tmp, "wb") as f:
            shutil.copyfileobj(uf.file, f)
        try:
            done.append(_add_to_library(tmp, uf.filename))
        except ValueError as e:
            failed.append({"file": uf.filename, "error": str(e)})
    return {"added": done, "failed": failed}


@app.get("/api/v1/library/{name}/audio")
def library_audio(name: str):
    return FileResponse(_err(store.library_file, name), media_type="audio/wav")


@app.post("/api/v1/library/{name}/rename")
def library_rename(name: str, body: dict):
    src = _err(store.library_file, name)
    dst = store.unique_path(store.LIBRARY, store.safe_name(body.get("to", ""), ".wav"))
    src.rename(dst)
    store.move_edit(name, dst.name)
    for p in store.list_packs():                     # keep packs pointing at it
        if any(s["file"] == name for s in p["sounds"]):
            for s in p["sounds"]:
                if s["file"] == name:
                    s["file"] = dst.name
            store.save_pack(p)
    return {"file": dst.name}


@app.delete("/api/v1/library/{name}")
def library_delete(name: str):
    used = [p["name"] for p in store.list_packs() if any(s["file"] == name for s in p["sounds"])]
    if used:
        raise HTTPException(409, f"Used in pack(s): {', '.join(used)}. Remove it there first.")
    _err(store.library_file, name).unlink()
    store.set_edit(name, None)
    return {"ok": True}


@app.get("/api/v1/library/{name}/edit")
def edit_get(name: str):
    _err(store.library_file, name)
    return store.get_edit(name)


@app.put("/api/v1/library/{name}/edit")
def edit_put(name: str, body: dict):
    """Trim, loop points (seconds in the original file), crossfade (s), normalise, default mode."""
    dur = _err(audio.probe, _err(store.library_file, name))["duration"]
    e = {**store.get_edit(name), **{k: body[k] for k in store.EDIT_DEFAULTS if k in body}}
    try:
        for k in ("start", "end", "loopStart", "loopEnd"):
            e[k] = None if e[k] in (None, "") else min(max(0.0, float(e[k])), dur)
        e["start"] = e["start"] or 0.0
        e["crossfade"] = min(max(0.0, float(e["crossfade"] or 0)), 5.0)
        e["normalize"] = bool(e["normalize"])
    except (TypeError, ValueError):
        raise HTTPException(400, "Times must be numbers of seconds")
    end = dur if e["end"] is None else e["end"]
    if end - e["start"] < 0.001:
        raise HTTPException(400, "End must be after start")
    for k in ("loopStart", "loopEnd"):
        if e[k] is not None and not e["start"] <= e[k] <= end:
            raise HTTPException(400, "Loop points must be inside the trimmed part")
    if e["loopStart"] is not None and e["loopEnd"] is not None and e["loopEnd"] <= e["loopStart"]:
        raise HTTPException(400, "Loop end must be after loop start")
    if e["mode"] not in store.MODES:
        raise HTTPException(400, f"mode must be one of {', '.join(store.MODES)}")
    store.set_edit(name, e)
    return e


@app.get("/api/v1/library/{name}/peaks")
def library_peaks(name: str, start: float = 0, end: float | None = None, n: int = 1000):
    return _err(audio.peaks, _err(store.library_file, name), start, end, n)


@app.post("/api/v1/library/{name}/capture")
def library_capture(name: str, body: dict):
    """Save the part between start and end (seconds) as a new sound. The original stays as it is."""
    src = _err(store.library_file, name)
    dur = _err(audio.probe, src)["duration"]
    try:
        start = min(max(0.0, float(body.get("start") or 0)), dur)
        end = dur if body.get("end") in (None, "") else min(max(0.0, float(body["end"])), dur)
    except (TypeError, ValueError):
        raise HTTPException(400, "start and end must be seconds")
    if end - start < 0.001:
        raise HTTPException(400, "Select a part first: end must be after start")
    data, rate, _ = _err(audio.render, src, {"start": start, "end": end, "normalize": bool(body.get("normalize"))}, "oneshot")
    dst = store.unique_path(store.LIBRARY, store.safe_name(body.get("name") or f"{Path(name).stem} part", ".wav"))
    audio.write_wav24(dst, data, rate)
    return {"file": dst.name, **audio.probe(dst)}


@app.get("/api/v1/library/{name}/rendered")
def library_rendered(name: str, mode: str | None = None):
    """The sound with its edits applied, as it will be exported (loops once)."""
    e = store.get_edit(name)
    data, rate, loop = _err(audio.render, _err(store.library_file, name), e, mode or e["mode"])
    tmp = Path(tempfile.mkstemp(suffix=".wav", dir=store.TMP)[1])
    audio.write_wav24(tmp, data, rate, loop)
    return FileResponse(tmp, media_type="audio/wav", background=BackgroundTask(tmp.unlink, missing_ok=True))


# ======================= packs =============================================
@app.get("/api/v1/packs")
def packs():
    return store.list_packs()


@app.post("/api/v1/packs")
def pack_create(body: dict):
    name = str(body.get("name", "")).strip()[:60]
    if not name:
        raise HTTPException(400, "Give the pack a name")
    return _err(store.save_pack, {"id": store.new_id(), "name": name, "author": body.get("author", "")[:60],
                                  "sounds": [], "created": int(time.time())})


@app.get("/api/v1/packs/{pid}")
def pack_get(pid: str):
    return _err(store.load_pack, pid)


def _clean_sounds(sounds: list) -> list:
    return [{"file": str(s["file"]), "note": int(s["note"]),
             "mode": s.get("mode") or store.get_edit(str(s["file"]))["mode"],
             "name": str(s.get("name") or Path(s["file"]).stem)[:60]} for s in sounds]


@app.put("/api/v1/packs/{pid}")
def pack_update(pid: str, body: dict):
    p = _err(store.load_pack, pid)
    p["name"] = str(body.get("name", p["name"])).strip()[:60] or p["name"]
    p["author"] = str(body.get("author", p.get("author", "")))[:60]
    if "sounds" in body:
        p["sounds"] = _err(_clean_sounds, body["sounds"])
    return _err(store.save_pack, p)


@app.delete("/api/v1/packs/{pid}")
def pack_delete(pid: str):
    _err(store.pack_path, pid).unlink(missing_ok=True)
    shutil.rmtree(store.EXPORTS / pid, ignore_errors=True)
    return {"ok": True}


EXPORTERS = {"sfz": export.export_sfz, "audio": export.export_audio_folder, "plugin": export.export_plugin}


@app.post("/api/v1/packs/{pid}/export/{kind}")
def pack_export(pid: str, kind: str):
    if kind not in EXPORTERS:
        raise HTTPException(404, "kind must be plugin, sfz or audio")
    p = _err(store.load_pack, pid)
    if not p["sounds"]:
        raise HTTPException(400, "Add at least one sound first")
    z = _err(EXPORTERS[kind], p)
    return FileResponse(z, filename=z.name, media_type="application/zip")


@app.post("/api/v1/packs/{pid}/install")
def pack_install(pid: str):
    return {"installed": _err(export.install_plugin, _err(store.load_pack, pid))}


# ======================= web UI ============================================
app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
