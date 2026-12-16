// Vundu_VST3 web UI. Plain JS, no build step.
const $ = (s, el = document) => el.querySelector(s);
const NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const noteName = n => NOTES[n % 12] + (Math.floor(n / 12) - 1);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const secs = s => s >= 60 ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : `${(+s).toFixed(2)} s`;
const enc = encodeURIComponent;

let library = [], pack = null, maxSounds = 100;
const MODE_LABEL = { oneshot: "One-shot", hold: "Hold", loop: "Loop", toggle: "Toggle" };
const player = new Audio();

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "show" + (err ? " err" : "");
  clearTimeout(t._h); t._h = setTimeout(() => t.className = "", err ? 7000 : 3000);
}

async function api(path, opts = {}) {
  if (opts.json !== undefined) {
    opts.body = JSON.stringify(opts.json);
    opts.headers = { "Content-Type": "application/json" };
  }
  const r = await fetch("/api/v1" + path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r;
}

async function busy(btn, fn) {
  const old = btn.textContent;
  btn.disabled = true; btn.textContent = "Working…";
  try { await fn(); } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; btn.textContent = old; }
}

function play(file) {
  player.src = `/api/v1/library/${enc(file)}/audio`;
  player.play().catch(e => toast(e.message, true));
}

// ---------- tabs ----------
function showTab(name) {
  document.querySelectorAll("nav button").forEach(x => x.setAttribute("aria-selected", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === name));
  if (name !== "editortab") stopAudio();
  return ({ record: loadMics, boards: loadBoards, library: loadLibrary, editortab: loadLibrary, packs: loadPacks })[name]()
    ?.catch?.(e => toast(e.message, true));
}
document.querySelectorAll("nav button").forEach(b => b.onclick = () => showTab(b.dataset.tab));

// ---------- status ----------
async function loadStatus() {
  const s = await api("/status");
  maxSounds = s.max_sounds;
  $("#version").textContent = "v" + s.version;
  const bad = [];
  if (!s.ffmpeg) bad.push("ffmpeg missing: install it to convert MP3");
  if (!s.plugin_builder) bad.push("DPF missing: run git submodule update --init --recursive");
  $("#health").innerHTML = bad.length ? bad.map(b => `<span class="bad">${esc(b)}</span>`).join(" · ") : "Ready";
}

// ---------- boards ----------
async function loadSettings() {
  const st = await api("/settings");
  $("#settingsForm").max_seconds.value = st.max_seconds;
}
$("#settingsForm").onsubmit = e => {
  e.preventDefault();
  busy(e.submitter, async () => {
    const st = await api("/settings", { method: "PUT", json: { max_seconds: +e.target.max_seconds.value || 0 } });
    toast(st.max_seconds ? `Live recordings stop at ${st.max_seconds} s` : "No time limit on live recordings");
  });
};

async function loadBoards() {
  const [devs, live] = await Promise.all([api("/devices"), api("/live")]);
  const now = Date.now() / 1000;
  $("#deviceList").innerHTML = devs.length ? devs.map(d => {
    const online = now - (d.last_seen || 0) < 120;
    return `<div class="item">
      <span class="dot ${d.recording ? "rec" : online ? "on" : ""}" title="${d.recording ? "Recording" : online ? "Seen in the last 2 minutes" : "Not seen lately"}"></span>
      <div class="grow"><b>${esc(d.name || d.id)}</b>
        <div class="meta">${esc(d.ip || "")} · ${d.mode === "pull" ? "server pulls" : "board pushes"}
        ${d.board ? " · " + esc(d.board) : ""}${d.mic ? " · " + esc(d.mic) : ""}${d.has_sd ? " · SD card" : ""}
        ${d.last_file ? " · last: " + esc(d.last_file) : ""}</div></div>
      <button class="small" data-cmd="record_start" data-id="${esc(d.id)}">● Record</button>
      <button class="small" data-cmd="record_stop" data-id="${esc(d.id)}">■ Stop</button>
      <button class="small" data-cmd="upload_all" data-id="${esc(d.id)}">${d.mode === "pull" ? "Fetch recordings" : "Ask to upload SD"}</button>
      <button class="small danger" data-del="${esc(d.id)}" aria-label="Remove ${esc(d.name || d.id)}">✕</button>
    </div>`;
  }).join("") : `<p class="muted">No boards yet. See docs/BOARD.md for the firmware side.</p>`;
  $("#liveList").innerHTML = live.length ? live.map(l =>
    `<div class="item"><span class="dot rec"></span><div class="grow">${esc(l.name)}<div class="meta">${esc(l.device || "")} · ${l.seconds} s</div></div></div>`
  ).join("") : `<p class="muted">None</p>`;
}

$("#deviceList").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.del) {
    if (!confirm("Remove this board from the list? Its recordings stay in Sounds.")) return;
    return busy(b, async () => { await api(`/devices/${enc(b.dataset.del)}`, { method: "DELETE" }); loadBoards(); });
  }
  busy(b, async () => {
    const r = await api(`/devices/${enc(b.dataset.id)}/send`, { method: "POST", json: { command: b.dataset.cmd } });
    toast(r.downloaded ? `Fetched ${r.downloaded.length} file(s)` : r.queued ? `Sent: ${r.queued} (board picks it up on its next check)` : "Done");
    loadBoards();
  });
};

$("#addDevice").onsubmit = e => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  f.has_sd = !!f.has_sd;
  busy(e.submitter, async () => { await api("/devices", { method: "POST", json: f }); e.target.reset(); toast("Board added"); loadBoards(); });
};

// ---------- library ----------
async function loadLibrary() {
  library = await api("/library");
  renderLibrary();
}

function renderLibrary() {
  $("#libCount").textContent = library.length;
  const pick = $("#edPick");
  pick.innerHTML = `<option value="">Choose a sound…</option>` + library.filter(s => !s.error).map(s =>
    `<option value="${esc(s.file)}">${esc(s.file)} (${secs(s.duration)})</option>`).join("");
  pick.value = ed.file || "";
  const q = $("#libSearch").value.toLowerCase(), m = $("#libMode").value;
  const shown = library.filter(s => s.file.toLowerCase().includes(q) && (!m || s.mode === m));
  $("#libRows").innerHTML = shown.length ? shown.map(s => `<tr>
    <td>${esc(s.file)}</td>
    <td>${s.error ? "—" : secs(s.duration)}</td>
    <td class="muted">${s.error ? esc(s.error) : `${s.rate} Hz · ${s.bits || "?"}-bit · ${s.channels === 1 ? "mono" : "stereo"}`}</td>
    <td><span class="badge ${s.mode}">${MODE_LABEL[s.mode] || ""}</span> ${s.edited ? `<span class="badge edited">edited</span>` : ""}</td>
    <td style="text-align:right;white-space:nowrap">
      <button class="small" data-play="${esc(s.file)}" aria-label="Play ${esc(s.file)}">▶</button>
      ${s.error ? "" : `<button class="small accent" data-edit="${esc(s.file)}">Edit</button>`}
      <button class="small" data-rename="${esc(s.file)}">Rename</button>
      <button class="small danger" data-del="${esc(s.file)}" aria-label="Delete ${esc(s.file)}">✕</button></td></tr>`).join("")
    : `<tr><td colspan="5" class="muted">${library.length ? "No sounds match." : "No sounds yet. Record on a board or add files."}</td></tr>`;
}
$("#libSearch").oninput = renderLibrary;
$("#libMode").onchange = renderLibrary;

$("#libRows").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.play) return play(b.dataset.play);
  if (b.dataset.edit) { showTab("editortab"); return openEditor(b.dataset.edit).catch(e => toast(e.message, true)); }
  if (b.dataset.rename) {
    const to = prompt("New name", b.dataset.rename.replace(/\.wav$/i, ""));
    if (to) busy(b, async () => { await api(`/library/${enc(b.dataset.rename)}/rename`, { method: "POST", json: { to } }); loadLibrary(); });
  }
  if (b.dataset.del && confirm(`Delete ${b.dataset.del}? This can't be undone.`))
    busy(b, async () => { await api(`/library/${enc(b.dataset.del)}`, { method: "DELETE" }); loadLibrary(); });
};

async function uploadFiles(files) {
  if (!files.length) return;
  const fd = new FormData();
  [...files].forEach(f => fd.append("files", f));
  toast(`Adding ${files.length} file(s)…`);
  try {
    const r = await api("/library/upload", { method: "POST", body: fd });
    toast(`Added ${r.added.length}` + (r.failed.length ? `\nFailed: ${r.failed.map(f => `${f.file} (${f.error})`).join(", ")}` : ""), !!r.failed.length);
    await loadLibrary(); if (pack) renderPick();
  } catch (e) { toast(e.message, true); }
}
$("#uploadFiles").onchange = e => { uploadFiles(e.target.files); e.target.value = ""; };
document.addEventListener("dragover", e => { e.preventDefault(); document.body.classList.add("drag"); });
document.addEventListener("dragleave", e => { if (!e.relatedTarget) document.body.classList.remove("drag"); });
document.addEventListener("drop", e => { e.preventDefault(); document.body.classList.remove("drag"); uploadFiles(e.dataTransfer.files); });

// ---------- packs ----------
async function loadPacks() {
  const [packs] = await Promise.all([api("/packs"), loadLibrary()]);
  $("#packList").innerHTML = packs.length ? packs.map(p =>
    `<div class="item ${pack && pack.id === p.id ? "sel" : ""}" role="button" tabindex="0" data-open="${p.id}">
      <div class="grow"><b>${esc(p.name)}</b><div class="meta">${p.sounds.length} sound(s)</div></div></div>`
  ).join("") : `<p class="muted">No packs yet.</p>`;
}

function openPack(p) {
  pack = p;
  $("#packEditor").hidden = false;
  $("#packName").value = p.name;
  $("#packAuthor").value = p.author || "";
  renderPack(); renderPick(); loadPacks();
}

$("#packList").onclick = async e => {
  const it = e.target.closest("[data-open]"); if (!it) return;
  try { openPack(await api(`/packs/${it.dataset.open}`)); } catch (er) { toast(er.message, true); }
};
$("#packList").onkeydown = e => { if (e.key === "Enter") e.target.click(); };

$("#newPack").onsubmit = e => {
  e.preventDefault();
  busy(e.submitter, async () => {
    const p = await api("/packs", { method: "POST", json: { name: e.target.name.value } });
    e.target.reset(); openPack(p);
  });
};

function nextFreeNote() {
  const used = new Set(pack.sounds.map(s => s.note));
  for (let n = +$("#startNote").value || 36; n < 128; n++) if (!used.has(n)) return n;
  for (let n = 0; n < 128; n++) if (!used.has(n)) return n;
  return null;
}

function renderPick() {
  const q = $("#libFilter").value.toLowerCase();
  const inPack = new Set(pack.sounds.map(s => s.file));
  $("#packCount").textContent = `${pack.sounds.length} / ${maxSounds}`;
  $("#pickList").innerHTML = library.filter(s => !s.error && s.file.toLowerCase().includes(q)).map(s =>
    `<div class="item"><button class="small" data-play="${esc(s.file)}" aria-label="Play ${esc(s.file)}">▶</button>
      <div class="grow">${esc(s.file)} <span class="meta">${secs(s.duration)}</span></div>
      <button class="small" data-add="${esc(s.file)}" ${inPack.has(s.file) || pack.sounds.length >= maxSounds ? "disabled" : ""}>${inPack.has(s.file) ? "Added" : "Add"}</button></div>`
  ).join("") || `<p class="muted">No sounds match.</p>`;
}

function renderPack() {
  $("#packRows").innerHTML = pack.sounds.length ? pack.sounds.map((s, i) => `<tr>
    <td><input type="text" data-i="${i}" data-k="name" value="${esc(s.name || s.file.replace(/\.wav$/i, ""))}" aria-label="Name for sound ${i + 1}"><div class="meta">${esc(s.file)}</div></td>
    <td style="white-space:nowrap"><input type="number" min="0" max="127" data-i="${i}" data-k="note" value="${s.note}" aria-label="MIDI note for sound ${i + 1}"><span class="note">${noteName(s.note)}</span></td>
    <td><select data-i="${i}" data-k="mode" aria-label="Mode for sound ${i + 1}">${Object.entries(MODE_LABEL).map(([k, v]) =>
      `<option value="${k}" ${s.mode === k ? "selected" : ""}>${v}</option>`).join("")}</select></td>
    <td style="white-space:nowrap"><button class="small" data-play="${esc(s.file)}" aria-label="Play">▶</button>
      <button class="small" data-up="${i}" aria-label="Move up">↑</button>
      <button class="small danger" data-rm="${i}" aria-label="Remove from pack">✕</button></td></tr>`).join("")
    : `<tr><td colspan="4" class="muted">Add sounds from the list.</td></tr>`;
  $("#packCount").textContent = `${pack.sounds.length} / ${maxSounds}`;
}

$("#libFilter").oninput = renderPick;
$("#pickList").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.play) return play(b.dataset.play);
  if (b.dataset.add) {
    const note = nextFreeNote();
    if (note === null) return toast("All 128 MIDI notes are used", true);
    const lib = library.find(x => x.file === b.dataset.add);
    pack.sounds.push({ file: b.dataset.add, name: b.dataset.add.replace(/\.wav$/i, ""), note, mode: lib?.mode || "oneshot" });
    renderPack(); renderPick();
  }
};
$("#packRows").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.play) return play(b.dataset.play);
  if (b.dataset.rm) pack.sounds.splice(+b.dataset.rm, 1);
  if (b.dataset.up && +b.dataset.up > 0) {
    const i = +b.dataset.up; [pack.sounds[i - 1], pack.sounds[i]] = [pack.sounds[i], pack.sounds[i - 1]];
  }
  renderPack(); renderPick();
};
$("#packRows").onchange = e => {
  const el = e.target, s = pack.sounds[+el.dataset.i]; if (!s) return;
  if (el.dataset.k === "note") { s.note = Math.max(0, Math.min(127, +el.value || 0)); renderPack(); }
  else if (el.dataset.k === "mode") s.mode = el.value;
  else s.name = el.value;
};
$("#autoNotes").onclick = () => {
  const start = +$("#startNote").value || 0;
  if (start + pack.sounds.length > 128) return toast("Not enough notes above that start note", true);
  pack.sounds.forEach((s, i) => s.note = start + i);
  renderPack();
};

async function savePack() {
  pack.name = $("#packName").value; pack.author = $("#packAuthor").value;
  pack = await api(`/packs/${pack.id}`, { method: "PUT", json: pack });
  loadPacks();
}
$("#savePack").onclick = e => busy(e.target, async () => { await savePack(); toast("Saved"); });
$("#deletePack").onclick = e => {
  if (!confirm(`Delete pack "${pack.name}"? The sounds stay in your library.`)) return;
  busy(e.target, async () => { await api(`/packs/${pack.id}`, { method: "DELETE" }); pack = null; $("#packEditor").hidden = true; loadPacks(); });
};

document.querySelectorAll("[data-export]").forEach(b => b.onclick = () => busy(b, async () => {
  await savePack();
  const r = await api(`/packs/${pack.id}/export/${b.dataset.export}`, { method: "POST" });
  const name = (r.headers.get("content-disposition") || "").match(/filename="?([^";]+)/)?.[1] || "export.zip";
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await r.blob()), download: name });
  a.click(); URL.revokeObjectURL(a.href);
  toast(`Downloaded ${name}`);
}));
$("#installPack").onclick = e => busy(e.target, async () => {
  await savePack();
  const r = await api(`/packs/${pack.id}/install`, { method: "POST" });
  toast("Installed:\n" + r.installed.join("\n") + "\nRescan plugins in your DAW.");
});

// ---------- start ----------
loadStatus().catch(e => toast(e.message, true));
loadBoards().catch(e => toast(e.message, true));
loadSettings().catch(e => toast(e.message, true));
loadMics().catch(e => toast(e.message, true));
setInterval(() => { if ($("#boards").classList.contains("active")) loadBoards().catch(() => {}); }, 5000);

// ---------- waveform trim + loop editor ----------
const ed = { file: null, dur: 0, view: [0, 1], peaks: null, pview: [0, 1], cursor: 0,
             start: 0, end: 0, ls: null, le: null, xf: 10, norm: false, mode: "oneshot",
             buffers: {}, src: null, playing: null, drag: null };
let audioCtx = null;
const cv = $("#wave");
const MIN_GAP = 0.001;
const fmt = t => (+t).toFixed(3);

async function openEditor(file) {
  stopAudio();
  const [e, info] = await Promise.all([api(`/library/${enc(file)}/edit`), api(`/library/${enc(file)}/peaks?n=1`)]);
  Object.assign(ed, { file, dur: info.duration, rate: info.rate, view: [0, info.duration], peaks: null, cursor: e.start || 0,
    start: e.start || 0, end: e.end ?? info.duration, ls: e.loopStart, le: e.loopEnd,
    xf: Math.round((e.crossfade || 0) * 1000), norm: !!e.normalize, mode: e.mode });
  $("#edTitle").textContent = file;
  $("#edInfo").textContent = `${secs(info.duration)} · ${info.rate} Hz`;
  $("#editor").hidden = false;
  $("#edEmpty").hidden = true;
  $("#edPick").value = file;
  syncInputs();
  requestAnimationFrame(() => { sizeCanvas(); loadPeaks(); });
}

$("#edPick").onchange = e => { if (e.target.value) openEditor(e.target.value).catch(er => toast(er.message, true)); };
$("#edUpload").onchange = async e => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  const fd = new FormData(); fd.append("files", f);
  toast(`Opening ${f.name}…`);
  try {
    const r = await api("/library/upload", { method: "POST", body: fd });
    if (!r.added.length) throw new Error(r.failed[0]?.error || "Could not open that file");
    await loadLibrary();
    await openEditor(r.added[0].file);
  } catch (er) { toast(er.message, true); }
};
$("#edCapture").onclick = e => {
  const stem = ed.file.replace(/\.wav$/i, "");
  const name = prompt(`Name for the part from ${fmt(ed.start)} s to ${fmt(ed.end)} s`, `${stem} part`);
  if (!name) return;
  busy(e.target, async () => {
    const r = await api(`/library/${enc(ed.file)}/capture`, { method: "POST",
      json: { start: ed.start, end: ed.end, normalize: ed.norm, name } });
    await loadLibrary();
    toast(`Saved ${r.file} (${secs(r.duration)}). Pick the next part, or open it from the list.`);
  });
};

function sizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.max(300, cv.clientWidth * dpr);
  cv.height = 200 * dpr;
}
window.addEventListener("resize", () => { if (ed.file) { sizeCanvas(); draw(); loadPeaks(); } });

let peakTimer = null, peakSeq = 0;
function loadPeaks() {
  clearTimeout(peakTimer);
  peakTimer = setTimeout(async () => {
    const seq = ++peakSeq, [a, b] = ed.view, file = ed.file;
    const r = await api(`/library/${enc(file)}/peaks?start=${a}&end=${b}&n=${Math.round(cv.clientWidth)}`).catch(e => toast(e.message, true));
    if (r && seq === peakSeq && file === ed.file) { ed.peaks = r.peaks; ed.pview = [a, b]; draw(); }
  }, 90);
  draw();
}

const tToX = t => (t - ed.view[0]) / (ed.view[1] - ed.view[0]) * cv.width;
const xToT = x => ed.view[0] + x / cv.width * (ed.view[1] - ed.view[0]);
const loopOn = () => ed.mode === "loop" || ed.mode === "toggle";
const effLS = () => ed.ls ?? ed.start;
const effLE = () => ed.le ?? ed.end;

function niceStep(span) {
  const raw = span / 8, p = Math.pow(10, Math.floor(Math.log10(raw)));
  return [1, 2, 5, 10].map(m => m * p).find(s => s >= raw);
}

function draw() {
  if (!ed.file) return;
  const c = cv.getContext("2d"), W = cv.width, H = cv.height, dpr = window.devicePixelRatio || 1, mid = H / 2;
  c.fillStyle = "#050505"; c.fillRect(0, 0, W, H);
  // time grid
  const step = niceStep(ed.view[1] - ed.view[0]);
  c.font = `${11 * dpr}px system-ui`; c.fillStyle = "#5a554d"; c.strokeStyle = "#1a1a1a"; c.lineWidth = 1;
  for (let t = Math.ceil(ed.view[0] / step) * step; t < ed.view[1]; t += step) {
    const x = tToX(t); c.beginPath(); c.moveTo(x, 0); c.lineTo(x, H); c.stroke();
    c.fillText(step < 1 ? t.toFixed(step < 0.01 ? 3 : 2) + "s" : secs(t), x + 3 * dpr, H - 4 * dpr);
  }
  c.strokeStyle = "#2a2a2a"; c.beginPath(); c.moveTo(0, mid); c.lineTo(W, mid); c.stroke();
  // loop region
  if (loopOn()) { c.fillStyle = "rgba(255,198,26,0.13)"; c.fillRect(tToX(effLS()), 0, tToX(effLE()) - tToX(effLS()), H); }
  // waveform
  if (ed.peaks && ed.peaks.length) {
    const n = ed.peaks.length, [pa, pb] = ed.pview;
    c.fillStyle = "#ff8a00";
    ed.peaks.forEach(([mn, mx], i) => {
      const x0 = tToX(pa + i * (pb - pa) / n), x1 = tToX(pa + (i + 1) * (pb - pa) / n);
      if (x1 < 0 || x0 > W) return;
      const y0 = mid - mx * mid * 0.95, y1 = mid - mn * mid * 0.95;
      c.fillRect(x0, y0, Math.max(1, x1 - x0), Math.max(1, y1 - y0));
    });
  }
  // trimmed-off parts
  c.fillStyle = "rgba(0,0,0,0.7)";
  c.fillRect(0, 0, Math.max(0, tToX(ed.start)), H);
  c.fillRect(tToX(ed.end), 0, W, H);
  // markers
  const marker = (t, color, label, top, dim) => {
    const x = tToX(t); if (x < -20 || x > W + 20) return;
    c.globalAlpha = dim ? 0.45 : 1; c.strokeStyle = c.fillStyle = color; c.lineWidth = 2 * dpr;
    c.beginPath(); c.moveTo(x, 0); c.lineTo(x, H); c.stroke();
    const w = 22 * dpr, h = 16 * dpr, y = top ? 0 : H - h - 16 * dpr;
    c.fillRect(x - w / 2, y, w, h); c.fillStyle = "#000"; c.font = `bold ${10 * dpr}px system-ui`;
    c.fillText(label, x - c.measureText(label).width / 2, y + 12 * dpr); c.globalAlpha = 1;
  };
  marker(ed.start, "#ff8a00", "S", true); marker(ed.end, "#ff8a00", "E", true);
  marker(effLS(), "#ffc61a", "L", false, !loopOn()); marker(effLE(), "#ffc61a", "L", false, !loopOn());
  // play position and playhead
  c.fillStyle = "#f2ede4"; c.fillRect(tToX(ed.cursor) - dpr / 2, 0, dpr, H);
  if (ed.playing) { const t = playPos(); c.fillStyle = "#8fd14f"; c.fillRect(tToX(t) - dpr, 0, 2 * dpr, H); }
}

function syncInputs() {
  $("#edStart").value = fmt(ed.start); $("#edEnd").value = fmt(ed.end);
  $("#edLS").value = fmt(effLS()); $("#edLE").value = fmt(effLE());
  $("#edXF").value = ed.xf; $("#edNorm").checked = ed.norm; $("#edMode").value = ed.mode;
  ["#edLS", "#edLE", "#edXF"].forEach(s => $(s).disabled = !loopOn());
}

function setMarker(which, t) {
  t = Math.max(0, Math.min(ed.dur, t));
  if (which === "start") ed.start = Math.min(t, ed.end - MIN_GAP);
  if (which === "end") ed.end = Math.max(t, ed.start + MIN_GAP);
  if (which === "ls") ed.ls = Math.max(ed.start, Math.min(t, effLE() - MIN_GAP));
  if (which === "le") ed.le = Math.min(ed.end, Math.max(t, effLS() + MIN_GAP));
  // keep the loop inside the trim
  if (ed.ls !== null) ed.ls = Math.max(ed.start, Math.min(ed.ls, ed.end - MIN_GAP));
  if (ed.le !== null) ed.le = Math.min(ed.end, Math.max(ed.le, effLS() + MIN_GAP));
  syncInputs(); draw();
}

[["#edStart", "start"], ["#edEnd", "end"], ["#edLS", "ls"], ["#edLE", "le"]].forEach(([s, k]) =>
  $(s).onchange = e => setMarker(k, +e.target.value));
$("#edXF").onchange = e => { ed.xf = Math.max(0, Math.min(5000, +e.target.value || 0)); syncInputs(); };
$("#edNorm").onchange = e => ed.norm = e.target.checked;
$("#edMode").onchange = e => { ed.mode = e.target.value; syncInputs(); draw(); };

// mouse: drag markers, drag empty space to move, click to set position, wheel to zoom
cv.addEventListener("pointerdown", e => {
  const dpr = window.devicePixelRatio || 1, x = e.offsetX * dpr;
  const cands = [["start", ed.start], ["end", ed.end]];
  if (loopOn()) cands.push(["ls", effLS()], ["le", effLE()]);
  let best = null, bd = 8 * dpr;
  cands.forEach(([k, t]) => { const d = Math.abs(tToX(t) - x); if (d <= bd) { bd = d; best = k; } });
  ed.drag = best ? { marker: best } : { pan: true, x0: x, v: [...ed.view], moved: false };
  cv.setPointerCapture(e.pointerId);
});
cv.addEventListener("pointermove", e => {
  const dpr = window.devicePixelRatio || 1, x = e.offsetX * dpr;
  if (!ed.drag) return;
  if (ed.drag.marker) return setMarker(ed.drag.marker, xToT(x));
  const dx = x - ed.drag.x0;
  if (Math.abs(dx) > 3 * dpr) ed.drag.moved = true;
  if (ed.drag.moved) {
    const span = ed.drag.v[1] - ed.drag.v[0];
    let a = ed.drag.v[0] - dx / cv.width * span;
    a = Math.max(0, Math.min(ed.dur - span, a));
    ed.view = [a, a + span]; loadPeaks();
  }
});
cv.addEventListener("pointerup", e => {
  const dpr = window.devicePixelRatio || 1;
  if (ed.drag?.pan && !ed.drag.moved) { ed.cursor = Math.max(0, Math.min(ed.dur, xToT(e.offsetX * dpr))); draw(); }
  ed.drag = null;
});
cv.addEventListener("wheel", e => {
  e.preventDefault();
  zoomAt(xToT(e.offsetX * (window.devicePixelRatio || 1)), e.deltaY > 0 ? 1.25 : 0.8);
}, { passive: false });

function zoomAt(t, f) {
  const minSpan = Math.max(0.005, 50 / (ed.rate || 44100));
  let span = Math.max(minSpan, Math.min(ed.dur, (ed.view[1] - ed.view[0]) * f));
  const k = (t - ed.view[0]) / (ed.view[1] - ed.view[0]);
  let a = Math.max(0, Math.min(ed.dur - span, t - k * span));
  ed.view = [a, a + span]; loadPeaks();
}
$("#zIn").onclick = () => zoomAt((ed.view[0] + ed.view[1]) / 2, 0.5);
$("#zOut").onclick = () => zoomAt((ed.view[0] + ed.view[1]) / 2, 2);
$("#zFit").onclick = () => { ed.view = [0, ed.dur]; loadPeaks(); };
$("#zLoop").onclick = () => {
  const a = effLS(), b = effLE(), pad = (b - a) * 0.1 + 0.01;
  ed.view = [Math.max(0, a - pad), Math.min(ed.dur, b + pad)]; loadPeaks();
};

// playback in the browser (original audio, with the trim and loop points)
async function getBuffer() {
  audioCtx ??= new AudioContext();
  if (audioCtx.state === "suspended") await audioCtx.resume();
  if (!ed.buffers[ed.file]) {
    const r = await fetch(`/api/v1/library/${enc(ed.file)}/audio`);
    ed.buffers = { [ed.file]: await audioCtx.decodeAudioData(await r.arrayBuffer()) };   // keep one: long files are big
  }
  return ed.buffers[ed.file];
}

function stopAudio() {
  if (ed.src) { try { ed.src.stop(); } catch {} ed.src = null; }
  ed.playing = null; player.pause();
  if (ed.file) draw();
}

async function playRange(from, to, loop) {
  stopAudio();
  const buf = await getBuffer(), src = audioCtx.createBufferSource();
  src.buffer = buf; src.connect(audioCtx.destination);
  if (loop) { src.loop = true; src.loopStart = effLS(); src.loopEnd = effLE(); src.start(0, from); }
  else src.start(0, from, Math.max(0, to - from));
  src.onended = () => { if (ed.src === src) { ed.src = null; ed.playing = null; draw(); } };
  ed.src = src;
  ed.playing = { t0: audioCtx.currentTime, from, to, loop };
  const tick = () => { if (ed.playing && ed.src === src) { draw(); requestAnimationFrame(tick); } };
  tick();
}

function playPos() {
  const p = ed.playing, el = audioCtx.currentTime - p.t0;
  if (!p.loop) return Math.min(p.to, p.from + el);
  const a = effLS(), b = effLE(), t = p.from + el;
  return t < b ? t : a + ((t - b) % (b - a));
}

$("#edPlay").onclick = () => playRange(ed.start, ed.end, false).catch(e => toast(e.message, true));
$("#edPlayLoop").onclick = () => playRange(effLS(), 0, true).catch(e => toast(e.message, true));
$("#edPlayCursor").onclick = () => playRange(Math.max(ed.start, ed.cursor), ed.end, false).catch(e => toast(e.message, true));
$("#edStop").onclick = stopAudio;

async function saveEdit() {
  const body = { start: ed.start, end: Math.abs(ed.end - ed.dur) < 1e-6 ? null : ed.end,
                 loopStart: ed.ls, loopEnd: ed.le, crossfade: ed.xf / 1000, normalize: ed.norm, mode: ed.mode };
  await api(`/library/${enc(ed.file)}/edit`, { method: "PUT", json: body });
  loadLibrary();
}
$("#edSave").onclick = e => busy(e.target, async () => { await saveEdit(); toast("Saved"); });
$("#edReset").onclick = () => {
  Object.assign(ed, { start: 0, end: ed.dur, ls: null, le: null, xf: 10, norm: false });
  syncInputs(); draw(); toast("Reset (press Save to keep it)");
};
$("#edPreview").onclick = e => busy(e.target, async () => {
  await saveEdit();
  stopAudio();
  player.src = `/api/v1/library/${enc(ed.file)}/rendered?mode=${ed.mode}&t=${Date.now()}`;
  await player.play();
  toast("Saved. Playing the result as it will be exported" + (loopOn() ? " (the loop plays once)" : ""));
});

// ---------- record from a microphone on this computer ----------
// Raw PCM from the browser goes to the same live API the boards use, so the time limit applies.
const mic = { stream: null, ctx: null, node: null, session: null, ch: 1, queue: Promise.resolve(),
              pending: [], pendingFrames: 0, frames: 0, recording: false, timer: null, stopping: false };

function micBlocked(msg) {
  const el = $("#micBlocked");
  el.hidden = !msg; el.innerHTML = msg || "";
  $("#micRec").disabled = !!msg;
}

async function loadMics() {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    const url = `http://localhost:${location.port || 80}`;
    return micBlocked(`Browsers only allow the microphone on <b>localhost</b>. Open <a href="${url}">${url}</a> instead of ${esc(location.host)}.`);
  }
  let devs = await navigator.mediaDevices.enumerateDevices();
  if (devs.some(d => d.kind === "audioinput" && !d.label)) {     // names only show after permission
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach(t => t.stop());
      devs = await navigator.mediaDevices.enumerateDevices();
    } catch (e) {
      return micBlocked("The microphone permission was refused. Allow it in the browser's address bar, then press ↻.");
    }
  }
  const inputs = devs.filter(d => d.kind === "audioinput");
  if (!inputs.length) return micBlocked("No microphone found. Plug one in, then press ↻.");
  micBlocked("");
  const sel = $("#micDevice"), keep = sel.value;
  sel.innerHTML = inputs.map((d, i) => `<option value="${esc(d.deviceId)}">${esc(d.label || `Microphone ${i + 1}`)}</option>`).join("");
  if (inputs.some(d => d.deviceId === keep)) sel.value = keep;
}
$("#micRefresh").onclick = () => loadMics().catch(e => toast(e.message, true));

const sendChunk = bytes => {   // chunks are sent one after another, in order
  mic.queue = mic.queue.then(async () => {
    if (!mic.session) return;
    const r = await api(`/live/${mic.session}/chunk`, { method: "POST", body: bytes,
      headers: { "Content-Type": "application/octet-stream" } });
    if (r.stop && mic.recording) { toast("Time limit reached"); stopRecording(); }
  }).catch(e => { toast(e.message, true); if (mic.recording) stopRecording(); });
};

function flushPending() {
  if (!mic.pendingFrames) return;
  const out = new Uint8Array(mic.pendingFrames * mic.ch * 3);   // 24-bit little-endian, interleaved
  let o = 0;
  for (const block of mic.pending) {
    const n = block[0].length;
    for (let i = 0; i < n; i++) for (let c = 0; c < mic.ch; c++) {
      const x = Math.max(-1, Math.min(1, (block[c] || block[0])[i]));
      const v = Math.round(x * 8388607);
      out[o++] = v & 255; out[o++] = (v >> 8) & 255; out[o++] = (v >> 16) & 255;
    }
  }
  mic.pending = []; mic.pendingFrames = 0;
  sendChunk(out);
}

async function startRecording() {
  mic.ch = +$("#micChannels").value;
  const id = $("#micDevice").value;
  mic.stream = await navigator.mediaDevices.getUserMedia({ audio: {
    deviceId: id ? { exact: id } : undefined, channelCount: { ideal: mic.ch },
    echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  mic.ctx = new AudioContext();
  await mic.ctx.audioWorklet.addModule("recorder-worklet.js");
  const r = await api("/live/start", { method: "POST", json: { device: "computer", rate: mic.ctx.sampleRate,
    bits: 24, channels: mic.ch, name: $("#micName").value.trim() || `recording ${new Date().toLocaleString("en-GB").replace(/[/:,]/g, "-")}` } });
  mic.session = r.session; mic.frames = 0; mic.recording = true; mic.stopping = false;
  const src = mic.ctx.createMediaStreamSource(mic.stream);
  mic.node = new AudioWorkletNode(mic.ctx, "vundu-recorder", { channelCount: mic.ch, channelCountMode: "explicit" });
  let peak = 0;
  mic.node.port.onmessage = ({ data }) => {
    if (!mic.recording) return;
    mic.pending.push(data); mic.pendingFrames += data[0].length; mic.frames += data[0].length;
    for (const ch of data) for (let i = 0; i < ch.length; i += 8) peak = Math.max(peak, Math.abs(ch[i]));
    if (mic.pendingFrames >= mic.ctx.sampleRate / 4) flushPending();   // about 4 posts a second
  };
  src.connect(mic.node);
  const btn = $("#micRec");
  btn.textContent = "■ Stop"; btn.classList.add("on");
  $("#micDevice").disabled = $("#micChannels").disabled = true;
  $("#micInfo").textContent = `${mic.ctx.sampleRate} Hz · 24-bit · ${mic.ch === 1 ? "mono" : "stereo"}`;
  mic.timer = setInterval(() => {
    const t = mic.frames / mic.ctx.sampleRate;
    $("#micTime").textContent = `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
    $("#micLevel").style.width = Math.min(100, peak * 100) + "%"; peak *= 0.6;
  }, 100);
}

async function stopRecording() {
  if (mic.stopping) return;
  mic.stopping = true; mic.recording = false;
  clearInterval(mic.timer);
  flushPending();
  mic.node?.disconnect(); mic.stream?.getTracks().forEach(t => t.stop()); mic.ctx?.close();
  const btn = $("#micRec");
  btn.textContent = "● Record"; btn.classList.remove("on");
  $("#micDevice").disabled = $("#micChannels").disabled = false;
  $("#micLevel").style.width = "0";
  await mic.queue;
  const sid = mic.session; mic.session = null;
  if (!sid) return;
  try {
    const r = await api(`/live/${sid}/stop`, { method: "POST" });
    toast(`Saved ${r.file} (${secs(r.duration)})`);
    await loadLibrary();
    if ($("#micOpenEditor").checked) { showTab("editortab"); await openEditor(r.file); }
  } catch (e) { toast(e.message, true); }
}

$("#micRec").onclick = e => {
  if (mic.recording) return stopRecording();
  startRecording().catch(er => {
    toast(er.name === "NotAllowedError" ? "Microphone permission refused" : er.message, true);
    mic.recording = false; mic.stream?.getTracks().forEach(t => t.stop()); mic.ctx?.close();
  });
};
