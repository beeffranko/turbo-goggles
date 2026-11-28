/* GM P59 Workbench — vanilla JS front end */
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtSize = n => n >= 1048576 ? (n / 1048576).toFixed(2) + " MB" : n >= 1024 ? (n / 1024).toFixed(0) + " KB" : n + " B";
const store = { get(k, d) { try { return JSON.parse(localStorage.getItem("p59." + k)) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem("p59." + k, JSON.stringify(v)); } catch {} } };
let STATUS = null, PORTS = null, FILES = { bins: [], xdfs: [] };

function toast(msg, ms = 3500) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), ms); }
async function api(url, body, method) {
  const opt = body instanceof FormData ? { method: "POST", body } : body !== undefined ? { method: method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
async function streamNDJSON(url, onEvent) {
  const r = await fetch(url, { method: "POST" });
  const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { value, done } = await rd.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let i; while ((i = buf.indexOf("\n")) >= 0) { const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (line) onEvent(JSON.parse(line)); }
  }
}

/* ---------------- tabs ---------------- */
function showTab(id) {
  $$("#nav button").forEach(b => b.classList.toggle("active", b.dataset.tab === id));
  $$(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-" + id));
  store.set("tab", id); if (location.hash !== "#" + id) history.replaceState(null, "", "#" + id);
}
$$("#nav button").forEach(b => b.onclick = () => showTab(b.dataset.tab));
$$("[data-go]").forEach(a => a.onclick = () => showTab(a.dataset.go));

/* ---------------- checklists ---------------- */
const STEPS = {
  wiring: [
    ["Build the bench harness", "Blue C1 pins 1 & 40 → GND, 20 & 57 → +12 V constant, 19 → +12 V via toggle switch, 58 → OBD2 pin 2. OBD2 pins 4 & 5 → GND, 16 → +12 V."],
    ["Check with a meter before connecting the PCM", "Continuity C1-58 ↔ OBD2-2; no short between +12 V and GND; ignition pin reads 0 V switch-off, ≥ 12.5 V switch-on."],
    ["Power up with ignition OFF, then ON", "The PCM should draw ~0.2–0.5 A with ignition on. More than 1 A → power down and recheck the harness."],
    ["Plug in the J1850 VPW adapter", "Dashboard shows it as Recommended (OBDLink SX/EX/MX+ or AllPro) — not an ELM327 clone."],
  ],
  read: [
    ["Launch PCM Hammer", "Click 'Launch PCM Hammer' above (Windows native; Linux/macOS via wine or mono)."],
    ["Select the interface", "Settings / Select Device → device type from the Adapter card above, COM port from the COM port card. Click 'Test' — it must report the adapter firmware."],
    ["Read Properties", "Confirms VIN, OS ID (12587603 / 12592618), calibration IDs and hardware number. Write them down — the OS ID picks the XDF."],
    ["Read Entire PCM", "Keeps ignition ON and supply ≥ 12.5 V for the whole read (~2–6 min at 4x VPW). Save to the backups/ folder."],
    ["Import & verify the backup", "Drop the saved file in the box on the right → must show SAFE (1,048,576 bytes, OS ID found)."],
    ["Copy the backup off this PC", "USB stick / cloud. This file is the only way back if a write fails."],
  ],
};
function renderSteps(el, key, list) {
  const st = store.get("steps." + key, {});
  el.innerHTML = list.map(([t, d], i) => `<div class="step ${st[i] ? "done" : ""}"><input type="checkbox" data-i="${i}" ${st[i] ? "checked" : ""}><div><div class="t"><b>${i + 1}.</b> ${t}</div><div class="d">${d}</div></div></div>`).join("") +
    `<div class="progress"><div style="width:${Object.values(st).filter(Boolean).length / list.length * 100}%"></div></div>`;
  el.onchange = e => { const i = e.target.dataset.i; if (i == null) return; st[i] = e.target.checked; store.set("steps." + key, st); renderSteps(el, key, list); };
}
$$("[data-steps]").forEach(el => renderSteps(el, el.dataset.steps, STEPS[el.dataset.steps]));

/* ---------------- status / tools ---------------- */
async function loadStatus() {
  STATUS = await api("/api/status");
  const t = STATUS.tools, r = STATUS.releases || {};
  const row = (n, ok, d) => `<tr><td>${n}</td><td>${ok ? '<span class="tag ok">ready</span>' : '<span class="tag warn">missing</span>'}</td><td class="muted">${esc(d)}</td></tr>`;
  $("#toolTbl").innerHTML =
    row("PCM Hammer", t.pcmhammer, t.pcmhammer ? (r.pcmhammer?.tag || "") + " · " + t.pcmhammer : "tools/PcmHammer/") +
    row("Universal Patcher", t.universalpatcher, t.universalpatcher ? (r.universalpatcher?.tag || "") + " · " + t.universalpatcher : "tools/UniversalPatcher/") +
    row("XDF / OS-patch library", STATUS.xdf_count > 0, STATUS.xdf_count + " .xdf files in xdf-os-patches/") +
    row("TunerPro RT", t.tunerpro, t.tunerpro || "not linked — Tools & Files tab") +
    row("git", t.git, t.git ? "found" : "install Git to clone XDF repos");
  const c = STATUS.config;
  $("#cfgTunerpro").value = c.tunerpro || ""; $("#cfgTpArgs").value = c.tunerpro_args || ""; $("#cfgPcmhammer").value = c.pcmhammer || ""; $("#cfgUp").value = c.universalpatcher || "";
  return STATUS;
}

/* ---------------- setup ---------------- */
async function runSetup() {
  const m = $("#setupModal"), steps = $("#setupSteps"); m.hidden = false; steps.innerHTML = ""; $("#setupBar").style.width = "0%";
  const rows = {};
  const ic = { ok: "✓", warn: "!", error: "✗", running: "…" };
  try {
    await streamNDJSON("/api/setup", e => {
      if (e.pct != null) { $("#setupBar").style.width = e.pct + "%"; $("#setupPct").textContent = Math.round(e.pct) + "%"; }
      if (e.step) {
        let r = rows[e.step];
        if (!r) { r = rows[e.step] = document.createElement("div"); steps.appendChild(r); }
        r.className = "s " + e.status; r.innerHTML = `<span class="ic">${ic[e.status] || "·"}</span><b>${esc(e.step)}</b><span>${esc(e.msg || "")}</span>`;
      }
      if (e.done) { $("#setupBar").style.width = "100%"; $("#setupPct").textContent = e.ok ? "Done" : "Done (some items skipped — see warnings)"; toast(e.ok ? "Setup complete" : "Setup finished with warnings"); loadStatus(); loadFiles(); }
    });
  } catch (err) { toast("setup error: " + err.message); }
}
$("#runSetup").onclick = runSetup;
$("#setupClose").onclick = () => $("#setupModal").hidden = true;

/* ---------------- adapters (every 3 s) ---------------- */
async function scanPorts() {
  try {
    PORTS = await api("/api/ports");
    $("#scanAge").textContent = "scanned " + new Date().toLocaleTimeString();
    $("#elmWarn").textContent = PORTS.elm_warning || "";
    const g = { recommended: "ok", ok: "acc", unknown: "", avoid: "bad" };
    $("#ports").innerHTML = PORTS.ports.map(p => `<div class="port ${p.grade}">
      <div class="row between"><span class="dev">${esc(p.device)}</span><span class="tag ${g[p.grade]}">${p.grade}</span></div>
      <div>${esc(p.adapter)}</div>
      <div class="muted">${esc(p.description)} ${p.vid_pid ? "· " + p.vid_pid : ""} ${p.chip ? "· " + esc(p.chip) : ""}</div>
      <div class="muted">Baud: ${p.baud.map(b => `<code>${b}</code>`).join(" ")} · PCM Hammer: ${esc(p.pcmhammer_device)}</div>
      <div class="muted">${esc(p.note)}</div></div>`).join("") || `<div class="muted">No serial ports found. Plug in the OBDLink / AllPro adapter (and install its FTDI driver on Windows).</div>`;
    const b = PORTS.best;
    $("#portBest").innerHTML = b ? `<div class="callout">Use <b>${esc(b.device)}</b> — ${esc(b.adapter)} @ <code>${b.baud[0]}</code> bps</div>` : "";
    $("#rdAdapter").textContent = b ? b.pcmhammer_device : "none detected";
    $("#rdPort").textContent = b ? b.device : "—";
    $("#rdBaud").textContent = b ? b.baud[0] : "—";
  } catch (e) { $("#scanAge").textContent = "scan failed: " + e.message; }
}

/* ---------------- step 1 diagrams ---------------- */
let PIN = null;
function renderBench() { $("#svgBench").innerHTML = DIAG.bench($("#ignToggle").checked); DIAG.hover($("#svgBench")); }
$("#ignToggle").onchange = renderBench;
function wid(from) { const m = from.match(/C1-(\d+)/); if (m) return "w" + m[1]; if (/OBD2 pin (4|5)/.test(from)) return "wo45"; if (/OBD2 pin 16/.test(from)) return "wo16"; return ""; }
async function loadPins() {
  PIN = await api("/api/pinouts");
  $("#benchTbl").innerHTML = `<tr><th>From</th><th>To</th><th>Function</th><th>Wire</th><th>Source</th></tr>` + PIN.bench.map(r =>
    `<tr data-w="${wid(r.from)}"><td><code>${esc(r.from)}</code></td><td>${esc(r.to)}</td><td>${esc(r.fn)}</td><td><span class="tag" style="background:${r.color};color:${r.color === "#1b1b1b" ? "#fff" : "#000"};border:1px solid #8b96a8">${esc(r.label)}</span></td><td class="muted">${esc(r.src)}</td></tr>`).join("");
  $("#flexTbl").innerHTML = `<tr><th>From</th><th>Sensor</th><th>Function</th></tr>` + PIN.flex.map(r => `<tr><td><code>${esc(r.from)}</code></td><td>${esc(r.to)}</td><td>${esc(r.fn)}</td></tr>`).join("");
  $("#pinNote").textContent = PIN._note;
  renderPinTbl();
}

/* ---------------- step 2 backup import ---------------- */
function dropZone(el, onFile) {
  el.onclick = () => { const f = $("#filePick"); f.value = ""; f.onchange = () => f.files[0] && onFile(f.files[0]); f.click(); };
  el.ondragover = e => { e.preventDefault(); el.classList.add("over"); };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = e => { e.preventDefault(); el.classList.remove("over"); e.dataTransfer.files[0] && onFile(e.dataTransfer.files[0]); };
}
async function validateFile(file, saveTo) {
  const fd = new FormData(); fd.append("file", file); fd.append("save_to", saveTo || "");
  return api("/api/validate-bin", fd);
}
function reportHTML(r) {
  const kv = [["File", r.filename], ["Size", r.size != null ? `${r.size.toLocaleString()} bytes (${r.size_hex || ""}) — expected 1,048,576` : ""], ["PCM", r.pcm_guess],
    ["OS ID", r.os_id ? `${r.os_id} <span class="muted">@ ${esc(r.os_id_source)}</span><br><span class="muted">${esc(r.os_desc || "")}</span>` : "not found"],
    ["Hardware", (r.hardware || []).map(h => `${h.hw} <span class="muted">@ ${h.offset} — ${esc(h.desc)}</span>`).join("<br>") || '<span class="muted">not in image</span>'],
    ["VIN", (r.vin_candidates || []).map(v => `<code>${esc(v.vin)}</code> <span class="muted">@ 0x${v.offset.toString(16).toUpperCase()}</span> ${v.check_digit_ok ? '<span class="tag ok">check digit ok</span>' : '<span class="tag warn">check digit ✗</span>'}`).join("<br>") || '<span class="muted">none found</span>'],
    ["Segments", (r.segments || []).map(s => `${esc(s.name)} <code>${s.id}</code> <span class="muted">@ ${s.base}</span>`).join("<br>") || '<span class="muted">—</span>'],
    ["SHA-256", r.sha256 ? `<code>${r.sha256}</code>` : ""]];
  const msgs = [...(r.errors || []).map(m => `<li class="e">✗ ${esc(m)}</li>`), ...(r.warnings || []).map(m => `<li class="w">! ${esc(m)}</li>`), ...(r.info || []).map(m => `<li class="i">i ${esc(m)}</li>`)];
  return `<div class="verdict ${r.ok ? "ok" : "bad"}">${r.ok ? "✓" : "✗"} ${esc(r.verdict)}</div>` +
    (r.saved ? `<div class="callout">Stored as <code>${esc(r.saved)}</code> (+ .sha256)</div>` : "") + (r.save_error ? `<div class="callout bad">${esc(r.save_error)}</div>` : "") +
    (msgs.length ? `<ul class="msgs">${msgs.join("")}</ul>` : "") +
    `<table class="tbl">${kv.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join("")}</table>` +
    (r.xdf_hint ? `<p class="muted">${esc(r.xdf_hint)} — see Tools &amp; Files → Open in TunerPro.</p>` : "");
}
dropZone($("#dropBackup"), async f => { $("#backupResult").innerHTML = '<p class="muted">validating…</p>'; try { const r = await validateFile(f, "backups"); $("#backupResult").innerHTML = reportHTML(r); loadFiles(); } catch (e) { toast(e.message); } });
dropZone($("#dropValidate"), async f => { $("#valResult").innerHTML = '<p class="muted">validating…</p>'; try { const r = await validateFile(f, $("#valSave").checked ? "stock-bins" : ""); $("#valResult").innerHTML = reportHTML(r); if (r.saved) loadFiles(); } catch (e) { toast(e.message); } });

/* ---------------- launchers ---------------- */
async function launch(tool, bin, xdf) {
  try { const r = await api("/api/launch", { tool, bin: bin || null, xdf: xdf || null }); toast("Launched: " + r.launched.join(" ")); }
  catch (e) { toast(e.message, 7000); }
}
$$("[data-launch]").forEach(b => b.onclick = () => launch(b.dataset.launch));
$$("[data-folder]").forEach(b => b.onclick = async () => { try { await api("/api/open-folder", { folder: b.dataset.folder }); } catch (e) { toast(e.message); } });

/* ---------------- step 3 standalone ---------------- */
const SP = [
  { k: "vats", t: "VATS / Passlock anti-theft delete", s: [
    ["Open a copy of the backup", "Pick the verified backup in the selector above → 'Open in Universal Patcher'. UP auto-detects the P59 OS from the image."],
    ["Find the anti-theft parameter", "In the tuner / table list search 'VATS', 'Theft' or 'Passlock' (G1201 in some parameter lists)."],
    ["Set it to Disabled / None", "The PCM then fuels without waiting for the BCM Passlock password over Class 2."],
    ["Disable the theft DTCs", "P1626 / P1630 / P1631 (theft deterrent) → no MIL / not reported."]] },
  { k: "trans", t: "Transmission segment swap / standalone mode", s: [
    ["Need a donor bin with the SAME OS", "Segment swaps only work between images with an identical OS ID (e.g. both 12592618). Donor = a 4L80E or manual (T56) calibration."],
    ["Swap the transmission segments", "Use Universal Patcher's segment swap tool: import 'Transmission calibration' (and 'Transmission diagnostics') from the donor into your bin."],
    ["Manual / standalone-TCU / ZF 8HP", "Set transmission type to manual (if the OS supports it) and disable trans DTCs: P0700-series, P0705, P0711-P0713 (TFT), P0716/P0717, P0740-P0742 (TCC), P0751-P0758 (shift solenoids), P1870."],
    ["Keep / fake VSS", "Disable P0502/P0503 if there is no VSS, or feed a VSS signal so speed-based logic (fans, idle) keeps working."]] },
  { k: "sd", t: "2-bar / 3-bar speed-density boost OS patch", s: [
    ["Pick the patch for your OS", "Use the 2-/3-bar speed-density patch for 12587603 or 12592618 from Universal Patcher's patch list or xdf-os-patches/. It must match the OS ID the validator shows — a patch for another OS corrupts the image."],
    ["Apply the patch in Universal Patcher", "Patcher → load patch → apply. Load the patched-OS XDF afterwards — table addresses can move."],
    ["Configure SD", "MAF → fail permanently (or set MAF frequency fail high/low to force SD); fill the boost VE table; set max MAP 200 kPa (2-bar) / 300 kPa (3-bar)."],
    ["Enter MAP scalar & offset", "Use Step 4's MAP calculator values for your 2-/3-bar sensor; disable P0101-P0103 MAF DTCs."]] },
  { k: "emis", t: "Emissions & rear O2 delete", s: [
    ["AIR", "Disable secondary AIR: P0410, P0411, P0412, P0418, P1415/P1416."],
    ["EGR", "Disable EGR (if equipped): P0400-P0406."],
    ["EVAP", "Disable EVAP: P0440-P0449, P0452-P0455, P0496."],
    ["Post-cat O2 & cat monitor", "Disable B1S2/B2S2: P0136-P0141, P0156-P0161; cat efficiency P0420/P0430. Then depin those circuits (Harness Pinout tab)."],
    ["Save & re-validate", "File → Save BIN (UP fixes checksums) → drop the result on the Bin Validator before writing with PCM Hammer."]] },
];
function renderSP() {
  $("#spCards").innerHTML = SP.map((c, i) => `<div class="card sp"><h2><span class="n">3.${i + 1}</span>${c.t}</h2><div class="steps" id="sp-${c.k}"></div></div>`).join("");
  SP.forEach(c => renderSteps($("#sp-" + c.k), "sp." + c.k, c.s));
}
$("#spLaunch").onclick = () => launch("universalpatcher", $("#spBin").value);

/* ---------------- step 4 calculators ---------------- */
const INJ = [["25 lb/hr — LS1/Vortec truck", 25.2], ["36 lb/hr — flex-fuel truck", 36], ["42 lb/hr", 42], ["60 lb/hr", 60], ["80 lb/hr — Siemens Deka", 80], ["custom", null]];
$("#injPreset").innerHTML = INJ.map(([n], i) => `<option value="${i}">${n}</option>`).join("");
$("#injPreset").value = 1;
$("#injPreset").onchange = () => { const v = INJ[$("#injPreset").value][1]; if (v) $("#injFlow").value = v; calcIFR(); };
$$("#railMode button").forEach(b => b.onclick = () => { $$("#railMode button").forEach(x => x.classList.toggle("on", x === b)); $("#railPsi").value = b.dataset.v === "vac" ? 43.5 : 58; calcIFR(); });
["#injFlow", "#injRated", "#railPsi"].forEach(s => $(s).oninput = calcIFR);
const LBHR_GS = 453.59237 / 3600, KPA_PSI = 0.1450377;
let IFR_ROWS = [];
function calcIFR() {
  const q0 = +$("#injFlow").value, pr = +$("#injRated").value, rail = +$("#railPsi").value;
  const ret = $("#railMode .on").dataset.v === "returnless";
  IFR_ROWS = [];
  for (let vac = 0; vac <= 80; vac += 5) {
    const dp = ret ? rail + vac * KPA_PSI : rail;
    const lb = q0 * Math.sqrt(dp / pr);
    IFR_ROWS.push([vac, dp, lb, lb * LBHR_GS]);
  }
  $("#ifrTbl").innerHTML = `<tr><th>Vacuum kPa</th><th>ΔP psi</th><th>lb/hr</th><th>g/s</th></tr>` + IFR_ROWS.map(r => `<tr><td>${r[0]}</td><td>${r[1].toFixed(2)}</td><td>${r[2].toFixed(2)}</td><td><b>${r[3].toFixed(3)}</b></td></tr>`).join("");
}
$("#copyIfr").onclick = async () => { const t = IFR_ROWS.map(r => r[3].toFixed(3)).join("\n"); try { await navigator.clipboard.writeText(t); toast("Copied 17 g/s values"); } catch { prompt("Copy:", t.replace(/\n/g, "\t")); } };
$("#csvIfr").onclick = () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["vacuum_kpa,dp_psi,lb_hr,g_s\n" + IFR_ROWS.map(r => [r[0], r[1].toFixed(3), r[2].toFixed(3), r[3].toFixed(4)].join(",")).join("\n")], { type: "text/csv" })); a.download = `IFR_${$("#injFlow").value}lb_${$("#railPsi").value}psi.csv`; a.click(); };

// Typical transfer functions (kPa = linear·V + offset), expressed as two points so any datasheet can be typed in.
const MAPS = [["GM 1-bar (12592525) — stock", 18.98, 10.33], ["GM 2-bar (16040749)", 40.6, 8.4], ["GM 3-bar (12223861)", 63.0, 1.5], ["custom (enter two points)", null]];
$("#mapPreset").innerHTML = MAPS.map(([n], i) => `<option value="${i}">${n}</option>`).join("");
$("#mapPreset").value = 2;
function setMapPreset() { const [, lin, off] = MAPS[$("#mapPreset").value]; if (lin == null) return; $("#mapV1").value = 0.5; $("#mapP1").value = (lin * 0.5 + off).toFixed(1); $("#mapV2").value = 4.5; $("#mapP2").value = (lin * 4.5 + off).toFixed(1); calcMAP(); }
$("#mapPreset").onchange = setMapPreset;
["#mapV1", "#mapP1", "#mapV2", "#mapP2"].forEach(s => $(s).oninput = () => { $("#mapPreset").value = 3; calcMAP(); });
function calcMAP() {
  const v1 = +$("#mapV1").value, p1 = +$("#mapP1").value, v2 = +$("#mapV2").value, p2 = +$("#mapP2").value;
  if (v1 === v2) return;
  const lin = (p2 - p1) / (v2 - v1), off = p1 - lin * v1;
  $("#mapLin").textContent = lin.toFixed(2); $("#mapOff").textContent = off.toFixed(2); $("#mapMax").textContent = (lin * 5 + off).toFixed(0);
  let rows = ""; for (let v = 0.5; v <= 4.751; v += 0.25) { const k = lin * v + off; rows += `<tr><td>${v.toFixed(2)} V</td><td>${k.toFixed(1)} kPa</td><td>${((k - 101.3) * KPA_PSI).toFixed(1)} psi ${k > 101.3 ? "boost" : "vac"}</td></tr>`; }
  $("#mapTbl").innerHTML = `<tr><th>Sensor V</th><th>Absolute</th><th>Gauge</th></tr>` + rows;
}

/* ---------------- pinout table ---------------- */
let pinFilter = "all";
$$("#pinFilter button").forEach(b => b.onclick = () => { pinFilter = b.dataset.v; $$("#pinFilter button").forEach(x => x.classList.toggle("on", x === b)); renderPinTbl(); });
$("#pinSearch").oninput = renderPinTbl;
function renderPinTbl() {
  if (!PIN) return;
  const q = $("#pinSearch").value.toLowerCase().trim();
  const tg = { keep: "ok", optional: "acc", depin: "bad" };
  const rows = PIN.harness.filter(r => (pinFilter === "all" || r.keep === pinFilter) && (!q || [r.group, r.fn, r.conn, r.pin, r.notes, r.keep].join(" ").toLowerCase().includes(q)));
  $("#pinTbl tbody").innerHTML = rows.map(r => `<tr data-id="${r.id}"><td class="muted">${esc(r.group)}</td><td>${esc(r.fn)}</td><td>${esc(r.conn)}</td>
    <td contenteditable data-f="pin">${r.pin === "FSM" ? '<span class="tag warn">FSM</span>' : `<code>${esc(r.pin)}</code>`}</td>
    <td><span class="tag ${tg[r.keep]}">${r.keep}</span></td><td contenteditable data-f="notes" class="muted">${esc(r.notes)}${r.edited ? ' <span class="tag acc">edited</span>' : ""}</td></tr>`).join("") ||
    `<tr><td colspan="6" class="muted">no match</td></tr>`;
}
$("#pinTbl").addEventListener("focusout", async e => {
  const td = e.target.closest("td[contenteditable]"); if (!td) return;
  const id = td.parentElement.dataset.id, row = PIN.harness.find(r => r.id === id);
  const val = td.innerText.replace(/\bedited\b/, "").trim(); const f = td.dataset.f;
  if (!row || val === row[f]) return;
  row[f] = val; row.edited = true;
  try { await api("/api/pinouts", { id, [f]: val }); toast("Saved " + id); } catch (er) { toast(er.message); }
  renderPinTbl();
});

/* ---------------- tools & files ---------------- */
$("#saveCfg").onclick = async () => {
  try { await api("/api/config", { values: { tunerpro: $("#cfgTunerpro").value, tunerpro_args: $("#cfgTpArgs").value || "{bin} {xdf}", pcmhammer: $("#cfgPcmhammer").value, universalpatcher: $("#cfgUp").value } }); toast("Saved"); loadStatus(); }
  catch (e) { toast(e.message); }
};
async function loadFiles() {
  FILES = await api("/api/files");
  const opt = b => `<option value="${esc(b.path)}">${b.ok ? "✓" : "✗"} ${b.os_id || "?"} · ${esc(b.area === "library" ? b.name : b.path)}</option>`;
  const mine = FILES.bins.filter(b => b.area !== "library"), lib = FILES.bins.filter(b => b.area === "library");
  const binOpts = (mine.length ? `<optgroup label="Your bins (backups/, stock-bins/)">${mine.map(opt).join("")}</optgroup>` : `<option value="">(no .bin in backups/ or stock-bins/ yet)</option>`) +
    (lib.length ? `<optgroup label="Community P59 stock images (donors)">${lib.map(opt).join("")}</optgroup>` : "");
  $("#tpBin").innerHTML = binOpts; $("#spBin").innerHTML = binOpts;
  $("#tpXdf").innerHTML = FILES.xdfs.map(x => `<option value="${esc(x.path)}" data-os="${x.os || ""}">${x.os ? "[" + x.os + "] " : ""}${esc(x.path.replace(/^xdf-os-patches\//, ""))}</option>`).join("") || `<option value="">(no XDFs — run Fetch / Update Tools)</option>`;
  matchXdf();
  $("#binTbl").innerHTML = `<tr><th>File</th><th>Size</th><th>OS</th><th>VIN</th><th></th></tr>` + FILES.bins.map(b => `<tr><td><span class="tag">${b.area}</span> <code>${esc(b.name)}</code></td><td>${fmtSize(b.size)}</td><td>${b.os_id || "—"}</td><td>${esc(b.vin || "—")}</td><td>${b.ok ? '<span class="tag ok">P59 ✓</span>' : '<span class="tag bad">rejected</span>'}</td></tr>`).join("");
}
function matchXdf() {
  const b = FILES.bins.find(x => x.path === $("#tpBin").value);
  const opt = b && b.os_id && [...$("#tpXdf").options].find(o => o.dataset.os === String(b.os_id));
  if (opt) $("#tpXdf").value = opt.value;
  $("#tpHint").textContent = b ? (opt ? `auto-matched XDF for OS ${b.os_id}` : b.os_id ? `no XDF with ${b.os_id} in its path — pick one manually` : "") : "";
}
$("#tpBin").onchange = matchXdf;
$("#tpOpen").onclick = () => launch("tunerpro", $("#tpBin").value, $("#tpXdf").value);

/* ---------------- peers ---------------- */
async function loadPeers() {
  try { const p = await api("/api/peers"); $("#peers").innerHTML = p.map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener" class="${x.up ? "up" : ""}" title="${x.up ? "running" : "not running"}">${esc(x.name)} ${x.up ? "●" : "○"}</a>`).join(""); } catch {}
}

/* ---------------- boot ---------------- */
(async function boot() {
  showTab(location.hash.slice(1) || store.get("tab", "home"));
  if (!$("#tab-" + (location.hash.slice(1) || store.get("tab", "home")))) showTab("home");
  renderBench(); $("#svgTac").innerHTML = DIAG.tac(); DIAG.hover($("#svgTac")); $("#svgFlex").innerHTML = DIAG.flex(); DIAG.hover($("#svgFlex"));
  renderSP(); calcIFR(); setMapPreset();
  scanPorts(); setInterval(scanPorts, 3000);
  loadPeers(); setInterval(loadPeers, 15000);
  await Promise.all([loadPins(), loadFiles()]).catch(e => toast(e.message));
  const st = await loadStatus().catch(() => null);
  if (st && st.first_run && !sessionStorage.getItem("p59.autosetup")) { sessionStorage.setItem("p59.autosetup", "1"); runSetup(); }
})();
