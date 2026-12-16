"""Where everything lives on disk: the sound library, packs and boards."""
import json, os, re, shutil, threading, time, uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                     # repo root
DATA = Path(os.environ.get("VUNDU_DATA", ROOT / "data"))
LIBRARY = DATA / "library"
PACKS = DATA / "packs"
EXPORTS = DATA / "exports"
TMP = DATA / "tmp"
DEVICES_FILE = DATA / "devices.json"
SOUNDS_FILE = DATA / "sounds.json"      # trim / loop / mode settings per sound (the WAVs stay untouched)
SETTINGS_FILE = DATA / "settings.json"
MAX_SOUNDS = 100
MODES = ("oneshot", "hold", "loop", "toggle")
EDIT_DEFAULTS = {"start": 0.0, "end": None, "loopStart": None, "loopEnd": None,
                 "crossfade": 0.01, "normalize": False, "mode": "oneshot"}
SETTINGS_DEFAULTS = {"max_seconds": 0}  # 0 = no limit on live recordings

for d in (LIBRARY, PACKS, EXPORTS, TMP):
    d.mkdir(parents=True, exist_ok=True)

for f in TMP.iterdir():     # leftovers of recordings that never finished (e.g. a board lost power)
    f.unlink(missing_ok=True) if f.is_file() else shutil.rmtree(f, ignore_errors=True)

_lock = threading.Lock()


def safe_name(name: str, ext: str = "") -> str:
    """File name with no folders or odd characters, so uploads can't escape the library."""
    stem = Path(name or "sound").stem
    stem = re.sub(r"[^A-Za-z0-9 _.-]+", "_", stem).strip(" ._") or "sound"
    return stem[:80] + ext


def unique_path(folder: Path, name: str) -> Path:
    p = folder / name
    n = 2
    while p.exists():
        p = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return p


def library_file(name: str) -> Path:
    p = LIBRARY / Path(name).name
    if not p.is_file():
        raise FileNotFoundError(name)
    return p


# ---- packs ---------------------------------------------------------------
def new_id() -> str:
    return uuid.uuid4().hex[:10]


def pack_path(pid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{10}", pid):
        raise FileNotFoundError(pid)
    return PACKS / f"{pid}.json"


def load_pack(pid: str) -> dict:
    p = pack_path(pid)
    if not p.exists():
        raise FileNotFoundError(pid)
    return _upgrade(json.loads(p.read_text()))


def _upgrade(pack: dict) -> dict:
    for snd in pack.get("sounds", []):          # v0.0.1 packs had oneShot true/false
        if "mode" not in snd:
            snd["mode"] = "oneshot" if snd.pop("oneShot", True) else "hold"
    return pack


def save_pack(pack: dict) -> dict:
    for snd in pack.get("sounds", []):
        if snd.get("mode") not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
    if len(pack.get("sounds", [])) > MAX_SOUNDS:
        raise ValueError(f"A pack holds at most {MAX_SOUNDS} sounds")
    notes = [s["note"] for s in pack["sounds"]]
    if len(notes) != len(set(notes)):
        raise ValueError("Two sounds use the same MIDI note")
    for s in pack["sounds"]:
        if not 0 <= int(s["note"]) <= 127:
            raise ValueError("MIDI notes go from 0 to 127")
        library_file(s["file"])
    pack["updated"] = int(time.time())
    pack_path(pack["id"]).write_text(json.dumps(pack, indent=2))
    return pack


def list_packs() -> list:
    return sorted((_upgrade(json.loads(p.read_text())) for p in PACKS.glob("*.json")),
                  key=lambda p: p.get("updated", 0), reverse=True)


# ---- boards --------------------------------------------------------------
def load_devices() -> dict:
    with _lock:
        return json.loads(DEVICES_FILE.read_text()) if DEVICES_FILE.exists() else {}


def update_device(dev_id: str, **fields) -> dict:
    with _lock:
        devs = json.loads(DEVICES_FILE.read_text()) if DEVICES_FILE.exists() else {}
        d = devs.setdefault(dev_id, {"id": dev_id, "command": {"command": "none"}})
        d.update({k: v for k, v in fields.items() if v is not None})
        DEVICES_FILE.write_text(json.dumps(devs, indent=2))
        return d


def delete_device(dev_id: str):
    with _lock:
        devs = json.loads(DEVICES_FILE.read_text()) if DEVICES_FILE.exists() else {}
        devs.pop(dev_id, None)
        DEVICES_FILE.write_text(json.dumps(devs, indent=2))


# ---- per-sound edits and settings ------------------------------------------
def _read(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def get_edit(name: str) -> dict:
    with _lock:
        return {**EDIT_DEFAULTS, **_read(SOUNDS_FILE).get(name, {})}


def set_edit(name: str, edit: dict | None):
    """None removes it (sound deleted). Renames call move_edit."""
    with _lock:
        all_ = _read(SOUNDS_FILE)
        if edit is None:
            all_.pop(name, None)
        else:
            all_[name] = edit
        SOUNDS_FILE.write_text(json.dumps(all_, indent=2))


def move_edit(old: str, new: str):
    with _lock:
        all_ = _read(SOUNDS_FILE)
        if old in all_:
            all_[new] = all_.pop(old)
            SOUNDS_FILE.write_text(json.dumps(all_, indent=2))


def get_settings() -> dict:
    with _lock:
        return {**SETTINGS_DEFAULTS, **_read(SETTINGS_FILE)}


def set_settings(**kw) -> dict:
    with _lock:
        s = {**SETTINGS_DEFAULTS, **_read(SETTINGS_FILE), **kw}
        SETTINGS_FILE.write_text(json.dumps(s, indent=2))
        return s
