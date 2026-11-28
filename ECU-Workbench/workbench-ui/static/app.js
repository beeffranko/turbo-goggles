// ECU Workbench frontend — vanilla JS, no build step.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem("ecuwb." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("ecuwb." + k, JSON.stringify(v)); } catch { } },
};
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 2200); }
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}, ...opts });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
const post = (p, body) => api(p, { method: "POST", body: body instanceof FormData ? body : JSON.stringify(body) });
async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast("Copied"); }
  catch { const ta = document.createElement("textarea"); ta.value = text; document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove(); toast("Copied"); }
}
document.addEventListener("click", e => {
  const b = e.target.closest(".copy"); if (!b) return;
  const src = b.dataset.copy ? $(b.dataset.copy).textContent : b.closest(".cmdItem").querySelector(".cmd").textContent;
  copy(src);
});
const fmtSize = n => n >= 1048576 ? (n / 1048576).toFixed(2) + " MiB" : n >= 1024 ? (n / 1024).toFixed(0) + " KiB" : n + " B";
const IS_WIN_UI = navigator.userAgent.includes("Windows");
const sep = p => IS_WIN_UI ? p.replace(/\//g, "\\") : p.replace(/\\/g, "/");

// ---------- tabs ----------
$$("#tabs button").forEach(b => b.onclick = () => {
  $$("#tabs button").forEach(x => x.classList.toggle("active", x === b));
  $$(".tab").forEach(t => t.classList.toggle("active", t.id === b.dataset.tab));
  store.set("tab", b.dataset.tab);
  if (b.dataset.tab === "ports") scanPorts();
});
const lastTab = store.get("tab", "home"); $(`#tabs button[data-tab="${lastTab}"]`)?.click();

// ---------- overview ----------
let STATUS = null;
async function loadStatus() {
  try {
    STATUS = await api("/api/status");
    $("#sysinfo").innerHTML = `Root <code>${esc(STATUS.root)}</code> · ${esc(STATUS.os)} · Python ${esc(STATUS.python)} · me7sum: ${STATUS.me7sum ? '<span class="tag ok">found</span>' : '<span class="tag bad">missing</span>'}`;
    $("#repoTbl tbody").innerHTML = STATUS.repos.map(r => `<tr><td>${esc(r.name)}</td><td><code>${esc(r.path)}</code></td><td>${r.rev ? `<span class="tag ok">${esc(r.rev)}</span>` : '<span class="tag bad">missing</span>'}</td></tr>`).join("");
    $("#me7sumPath").textContent = STATUS.me7sum || "not found — run setup";
    const labels = { tunerpro: "TunerPro RT", ms4x_flasher: "MS4X Flasher", nefmoto: "NefMoto ME7 Flasher", me7_95040: "me7_95040", ecuxplot: "ECUxPlot", me7sum: "me7sum (blank = auto)" };
    $("#toolCfg").innerHTML = Object.keys(labels).map(k => `<label class="row">${labels[k]} ${k !== "me7sum" ? (STATUS.tools[k] ? '<span class="tag ok">ok</span>' : '<span class="tag">not found</span>') : ""}<input class="grow" data-cfg="${k}" value="${esc(STATUS.config[k] || "")}"></label>`).join("");
  } catch (e) { $("#sysinfo").textContent = "status error: " + e.message; }
}
$("#saveCfg").onclick = async () => {
  const values = {}; $$("[data-cfg]").forEach(i => values[i.dataset.cfg] = i.value.trim());
  await post("/api/config", { values }); toast("Saved"); loadStatus();
};
async function loadFiles() {
  const area = $("#fileArea").value; store.set("area", area);
  const j = await api("/api/files/" + area);
  $("#fileTbl tbody").innerHTML = j.files.length ? j.files.map(f => `<tr><td><code>${esc(f.path)}</code></td><td>${fmtSize(f.size)}</td><td>${/\.(bin|ori)$/i.test(f.path) && f.path.startsWith("ME7.5") ? `<button class="btn ghost" data-sum="${esc(f.path)}">me7sum</button>` : ""}</td></tr>`).join("") : `<tr><td colspan=3 class="muted">empty</td></tr>`;
}
$("#fileArea").value = store.get("area", "me7-backups"); $("#fileArea").onchange = loadFiles;
$("#openArea").onclick = () => openFolder({ "me7-backups": "ME7.5/backups", "me7-xdf-bins": "ME7.5/xdf-bins", hanicore: "ME7.5/firmware-hanicore", "ms43-backups": "MS43/backups", "ms43-xdf-bins": "MS43/xdf-bins", "ms43x-firmware": "MS43/flasher/MS43X-Custom-Firmware" }[$("#fileArea").value]);
$("#fileTbl").onclick = e => { const b = e.target.closest("[data-sum]"); if (!b) return; $('#tabs button[data-tab="me7"]').click(); loadMe7Files(b.dataset.sum); };
async function openFolder(p) { try { await post("/api/open-folder", { tool: "", file: p }); toast("Opened " + p); } catch (e) { toast(e.message); } }

// ---------- ports ----------
let scanTimer = null;
async function scanPorts() {
  try {
    const j = await api("/api/ports");
    const el = $("#portList");
    if (j.error) { el.innerHTML = `<div class="muted">${esc(j.error)}</div>`; return; }
    if (!j.ports.length) { el.innerHTML = `<div class="muted">No USB serial ports detected. Plug in the K+DCAN / KKL cable; on Windows check Device Manager → Ports for an FTDI driver.</div>`; return; }
    el.innerHTML = j.ports.map(p => {
      let lat = "";
      if (p.latency_ms != null) lat = p.latency_ms <= 2 ? `<span class="tag ok">latency ${p.latency_ms} ms</span>` : `<span class="tag warn">latency ${p.latency_ms} ms → set 1</span>`;
      else if (p.family === "ftdi" && j.os === "Windows") lat = `<span class="tag warn">check latency = 1 ms in Device Manager</span>`;
      const fam = p.family === "ftdi" ? '<span class="tag ftdi">FTDI</span>' : p.family === "clone" ? '<span class="tag warn">clone chip</span>' : "";
      return `<div class="port ${p.family}"><div class="dev">${esc(p.device)} ${fam}</div>
        <div>${esc(p.description || "")}</div>
        <div class="muted">${p.vid ? `VID:PID ${p.vid}:${p.pid}` : "native/virtual"} ${p.chip ? "· " + esc(p.chip) : ""} ${p.serial ? "· S/N " + esc(p.serial) : ""}</div>
        ${p.note ? `<div class="muted">${esc(p.note)}</div>` : ""}<div style="margin-top:4px">${lat}</div>
        <div class="row"><button class="btn ghost" data-useport="${esc(p.device)}">Use for commands</button></div></div>`;
    }).join("");
  } catch (e) { $("#portList").textContent = "scan error: " + e.message; }
}
$("#scan").onclick = scanPorts;
$("#portList").onclick = e => { const b = e.target.closest("[data-useport]"); if (!b) return; $("#cPort").value = b.dataset.useport; renderCmds(); toast("Port set to " + b.dataset.useport); };
setInterval(() => { if ($("#autoScan").checked && $("#ports").classList.contains("active")) scanPorts(); }, 2000);

// ---------- ME7.5 ----------
async function loadMe7Files(select) {
  const [a, b] = await Promise.all([api("/api/files/me7-backups"), api("/api/files/me7-xdf-bins")]);
  const bins = [...a.files, ...b.files].filter(f => /\.(bin|ori)$/i.test(f.path));
  $("#me7File").innerHTML = bins.length ? bins.map(f => `<option value="${esc(f.path)}">${esc(f.path)} (${fmtSize(f.size)})</option>`).join("") : `<option value="">— upload a .bin first —</option>`;
  if (select) $("#me7File").value = select;
}
$("#me7Refresh").onclick = () => loadMe7Files();
$("#me7UploadBtn").onclick = async () => {
  const f = $("#me7Upload").files[0]; if (!f) return toast("Choose a file");
  const fd = new FormData(); fd.append("file", f);
  try { const j = await post("/api/upload/me7-backups", fd); toast("Saved " + j.saved); loadMe7Files(j.saved); loadFiles(); } catch (e) { toast(e.message); }
};
async function runSum(fix) {
  const file = $("#me7File").value; if (!file) return toast("No file selected");
  $("#me7Out").textContent = "running…";
  try {
    const j = await post("/api/me7sum", { file, fix });
    $("#me7Out").textContent = `$ ${j.cmd}\n(exit ${j.returncode})\n\n${j.stdout}${j.stderr ? "\n" + j.stderr : ""}${j.output ? `\n→ corrected image: ${j.output}` : fix ? "\n→ no file written (me7sum only writes when it found correctable errors — see log above)" : ""}`;
    if (j.output) { loadMe7Files(j.output); loadFiles(); }
  } catch (e) { $("#me7Out").textContent = "error: " + e.message; }
}
$("#me7Verify").onclick = () => runSum(false);
$("#me7Fix").onclick = () => runSum(true);

const DEFAULT_CMDS = [
  { id: "eepRead", label: "95040 EEPROM — read (boot mode)", tpl: "me7_95040.exe --port {port} -r {file}" },
  { id: "eepWrite", label: "95040 EEPROM — write (boot mode)", tpl: "me7_95040.exe --port {port} -w {file}" },
  { id: "immo", label: "Immo-Off — PLACEHOLDER flags, set from your 95040sum usage; run on a COPY, then write it back", tpl: "95040sum.exe {file} {fileNoExt}_immooff.bin" },
  { id: "hcRead", label: "Full 29F800 flash read — HaniCore me7boot (verified syntax)", tpl: "py ME7.5/firmware-hanicore/HaniCore/tools/flash/me7boot/hanicore_me7boot.py --port {port} --baud {baud} read ME7.5/backups/flash_backup.bin" },
  { id: "hcWrite", label: "Full flash write + readback verify — HaniCore me7boot", tpl: "py ME7.5/firmware-hanicore/HaniCore/tools/flash/me7boot/hanicore_me7boot.py --port {port} --baud {baud} write {flash} --verify" },
  { id: "sumChk", label: "ME7Sum — check", tpl: "me7sum {flash}" },
  { id: "sumFix", label: "ME7Sum — write corrected copy", tpl: "me7sum {flash} {flashNoExt}_csfixed.bin" },
];
let cmds = store.get("cmds", null) || structuredClone(DEFAULT_CMDS);
function fill(tpl) {
  const file = sep($("#cFile").value.trim()), flash = sep($("#me7File").value || "ME7.5/backups/flash_backup.bin");
  return sep(tpl).replace(/\{port\}/g, $("#cPort").value.trim()).replace(/\{baud\}/g, $("#cBaud").value.trim())
    .replace(/\{fileNoExt\}/g, file.replace(/\.[^.\\/]+$/, "")).replace(/\{file\}/g, file)
    .replace(/\{flashNoExt\}/g, flash.replace(/\.[^.\\/]+$/, "")).replace(/\{flash\}/g, flash);
}
function renderCmds() {
  $("#cmdList").innerHTML = cmds.map((c, i) => `<div class="cmdItem"><div class="lbl">${esc(c.label)}<button class="btn ghost copy">Copy</button></div>
    <input data-tpl="${i}" value="${esc(c.tpl)}"><pre class="cmd">${esc(fill(c.tpl))}</pre></div>`).join("");
}
$("#cmdList").addEventListener("input", e => { const i = e.target.dataset.tpl; if (i == null) return; cmds[i].tpl = e.target.value; store.set("cmds", cmds); e.target.nextElementSibling.textContent = fill(e.target.value); });
["#cPort", "#cBaud", "#cFile", "#me7File"].forEach(s => $(s).addEventListener("input", renderCmds));
$("#me7File").addEventListener("change", renderCmds);
$("#cmdReset").onclick = () => { cmds = structuredClone(DEFAULT_CMDS); store.set("cmds", null); renderCmds(); };

// ---------- pinouts ----------
let PIN = null;
function pinTable(el, table, cols, editable) {
  const rows = PIN[table].rows;
  el.innerHTML = `<thead><tr>${cols.map(c => `<th>${c[1]}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr data-i="${i}">${cols.map(([k]) => k === "evidence" ? `<td><span class="ev ${esc(r[k])}">${esc(r[k])}</span></td>` : `<td ${editable && ["pin", "source", "bench", "desc"].includes(k) ? `contenteditable data-k="${k}"` : ""}>${esc(r[k])}</td>`).join("")}</tr>`).join("")}</tbody>`;
}
function bindSearch(input, table) {
  input.oninput = () => { const q = input.value.toLowerCase().trim(); $$("tbody tr", table).forEach(tr => { const m = !q || tr.textContent.toLowerCase().includes(q); tr.style.display = m ? "" : "none"; tr.classList.toggle("hit", !!q && m); }); };
}
function me7Diagram() {
  const r = Object.fromEntries(PIN.me75.rows.map(x => [x.signal, x.pin]));
  const W = [
    ["GND (KL31)", "#8b96a8", "PSU −", 40],
    ["KL30", "#f85149", "PSU +12 V", 75],
    ["KL15", "#d29922", "switch → +12 V", 110],
    ["KL87", "#d29922", "bridge to KL15", 145],
    ["K-Line", "#4fb3ff", "KKL cable K (OBD 7)", 180],
  ];
  let s = `<rect x="20" y="20" width="130" height="200" rx="8" fill="#161b22" stroke="#2a3240"/><text x="40" y="215" class="m">ME7.5 T121</text>`;
  W.forEach(([sig, col, dst, y]) => {
    const pin = sig === "GND (KL31)" ? "1 + 2" : r[sig];
    s += `<circle cx="150" cy="${y}" r="5" fill="${col}"/><text x="32" y="${y + 4}">${pin} ${sig}</text>
      <line x1="155" y1="${y}" x2="285" y2="${y}" stroke="${col}" stroke-width="2"/><text x="292" y="${y + 4}">${dst}</text>`;
  });
  s += `<text x="20" y="245" class="m">Boot: 1 kΩ from 29F800 pin 24 to GND during power-up</text>`;
  $("#me7Diagram").innerHTML = s;
}
async function loadPins() {
  PIN = await api("/api/pinouts");
  $("#me7PinTitle").textContent = PIN.me75.title; $("#me7PinNote").textContent = PIN.me75.note;
  pinTable($("#me7Pins"), "me75", [["pin", "Pin"], ["signal", "Signal"], ["bench", "Bench connection"], ["desc", "Description"], ["evidence", "Evidence"], ["source", "Source"]], false);
  $("#me7Boot").innerHTML = PIN.me75.boot.map(x => `<li>${esc(x)}</li>`).join("");
  me7Diagram();
  $("#ms43PinTitle").textContent = PIN.ms43.title; $("#ms43PinNote").textContent = PIN.ms43.note + (PIN.ms43.edited ? "  (showing your saved edits)" : "");
  pinTable($("#ms43Pins"), "ms43", [["conn", "Conn"], ["pin", "Pin"], ["signal", "Signal"], ["bench", "Bench connection"], ["desc", "Description"], ["evidence", "Evidence"], ["source", "Source"]], true);
  bindSearch($("#me7PinSearch"), $("#me7Pins")); bindSearch($("#ms43PinSearch"), $("#ms43Pins"));
}
$("#ms43PinSave").onclick = async () => {
  const rows = PIN.ms43.rows.map((r, i) => {
    const tr = $(`#ms43Pins tr[data-i="${i}"]`), o = { ...r };
    $$("[data-k]", tr).forEach(td => o[td.dataset.k] = td.textContent.trim());
    if (o.evidence === "UNVERIFIED" && o.pin && o.pin !== "verify" && o.source) o.evidence = "USER";
    return o;
  });
  await post("/api/pinouts", { table: "ms43", rows }); toast("Pinout saved"); loadPins();
};

// ---------- MS43 workflow ----------
const MS43_STEPS = [
  ["Bench wiring", "Wire power, ground and K-line per the pinout table below. Use a current-limited 12–13.8 V supply (≥3 A)."],
  ["Cable ready", "K+DCAN in K-line mode, FTDI latency timer = 1 ms (COM / FTDI tab)."],
  ["Identify DME", "MS4X Flasher → connect → read identification. Note the current SW (430037/0055/0056/0064/0066/0069) and hardware."],
  ["Full backup", "Read the full 512 KB flash. Save it to <b>MS43/backups/</b> with VIN + date. Read twice and compare the two files byte-for-byte."],
  ["Pick base binary", "Select the MS430069 512 KB base from <b>MS43/xdf-bins/ms43/firmware/</b> matching chassis, engine and market (e.g. E46_M54B30_US). For launch control use the MS43X001 image from <b>MS43X-Custom-Firmware</b> instead."],
  ["Open in TunerPro RT", "Load the bin + matching XDF (<code>Siemens_MS43_MS430069_ENG_512K_v1.16.xdf</code>, or the MS43X001 XDF for custom firmware)."],
  ["Immobilizer bypass", "Set the EWS / immobilizer disable option in the XDF (search “EWS”). Only for a DME you own on a bench, swap or standalone build."],
  ["Alpha-N / Launch Control", "Alpha-N: set the load-source switch in the XDF if present. Launch control, ignition-cut limiter, boost and speed density come from MS43X001 (asm/ in that repo) and need its XDF."],
  ["Save as new file", "Save as <b>MS43/backups/&lt;name&gt;_tuned.bin</b>. Never overwrite the stock backup."],
  ["Write", "MS4X Flasher → write program + data. Keep the supply steady and don't touch the cable until it reports success."],
  ["Verify", "Power-cycle, read back and compare, read/clear faults, confirm the SW ID shows 0069 / X001."],
];
function renderMs43() {
  const done = store.get("ms43done", []);
  $("#ms43Steps").innerHTML = MS43_STEPS.map(([t, d], i) => `<label class="step ${done.includes(i) ? "done" : ""}"><input type="checkbox" data-step="${i}" ${done.includes(i) ? "checked" : ""}><div><div class="t"><b>${i + 1}. ${t}</b></div><div class="d">${d}</div></div></label>`).join("");
  $("#ms43Prog").style.width = (done.length / MS43_STEPS.length * 100) + "%";
}
$("#ms43Steps").onchange = e => { const i = +e.target.dataset.step; let d = store.get("ms43done", []); d = e.target.checked ? [...new Set([...d, i])] : d.filter(x => x !== i); store.set("ms43done", d); renderMs43(); };
$("#ms43Reset").onclick = () => { store.set("ms43done", []); renderMs43(); };
$$("[data-launch]").forEach(b => b.onclick = async () => {
  try { const j = await post("/api/launch", { tool: b.dataset.launch }); $("#launchOut").textContent = "launched: " + j.launched.join(" "); }
  catch (e) { $("#launchOut").textContent = e.message; }
});
$$("[data-open]").forEach(b => b.onclick = () => openFolder(b.dataset.open));
async function loadMs43Bins() {
  const j = await api("/api/files/ms43-xdf-bins"), k = await api("/api/files/ms43x-firmware");
  const bins = [...j.files, ...k.files].filter(f => /\.bin$/i.test(f.path));
  $("#ms43Bins tbody").innerHTML = bins.map(f => `<tr><td><code>${esc(f.path.split("/").pop())}</code></td><td>${fmtSize(f.size)}</td><td>${f.size === 524288 ? '<span class="tag ok">512 KB</span>' : '<span class="tag warn">' + fmtSize(f.size) + "</span>"}</td></tr>`).join("") || `<tr><td class="muted">none — run setup</td></tr>`;
}

// ---------- calculator ----------
const AIR_0C = 1.293;   // mg/cc @ 0 °C, 1013 hPa (ME7 rl reference)
const AIR_21C = 1.200;  // mg/cc @ 21 °C, 101.3 kPa (Megasquirt ReqFuel basis)
function calc() {
  const disp = +$("#kDisp").value, cyl = +$("#kCyl").value, flow = +$("#kFlow").value, rated = +$("#kRated").value,
    press = +$("#kPress").value, rho = +$("#kRho").value, afr = +$("#kAfr").value;
  if (![disp, cyl, flow, rated, press, rho, afr].every(x => x > 0)) return;
  const vcyl = disp / cyl;
  const flowEff = flow * Math.sqrt(press / rated);           // cc/min
  const mgPerMs = flowEff * rho * 1000 / 60000;               // mg/ms
  const krkte = (vcyl * AIR_0C / afr) / mgPerMs / 100;        // ms per % rl
  const req = (vcyl * AIR_21C / afr) / mgPerMs;               // ms
  const lbhr = flowEff * rho * 60 / 453.592;                  // lb/hr
  $("#rKrkte").textContent = krkte.toFixed(5);
  $("#rReq").textContent = req.toFixed(2);
  $("#rFlow").textContent = flowEff.toFixed(0);
  $("#rLbhr").textContent = lbhr.toFixed(1);
  $("#rWork").textContent =
`Vcyl            = ${disp} / ${cyl} = ${vcyl.toFixed(1)} cc
Flow @ ${press} bar = ${flow} × √(${press}/${rated}) = ${flowEff.toFixed(1)} cc/min = ${mgPerMs.toFixed(3)} mg/ms
KRKTE           = (${vcyl.toFixed(1)} × ${AIR_0C} / ${afr}) / ${mgPerMs.toFixed(3)} / 100 = ${krkte.toFixed(5)} ms/%
ReqFuel         = (${vcyl.toFixed(1)} × ${AIR_21C} / ${afr}) / ${mgPerMs.toFixed(3)} = ${req.toFixed(2)} ms
  2 squirts simultaneous → TunerStudio shows ≈ ${(req / 2).toFixed(2)} ms
100 % duty at 6500 rpm = ${(120000 / 6500).toFixed(2)} ms/cycle → full-load fuel at rl 100 % = ${(krkte * 100).toFixed(2)} ms`;
  store.set("calc", { disp, cyl, flow, rated, press, rho, afr, preset: $("#kPreset").value });
}
(function initCalc() {
  const c = store.get("calc", null);
  if (c) { $("#kDisp").value = c.disp; $("#kCyl").value = c.cyl; $("#kFlow").value = c.flow; $("#kRated").value = c.rated; $("#kPress").value = c.press; $("#kRho").value = c.rho; $("#kAfr").value = c.afr; $("#kPreset").value = c.preset || "custom"; }
  $("#kPreset").onchange = () => { const v = $("#kPreset").value; if (v !== "custom") { const [d, n] = v.split(","); $("#kDisp").value = d; $("#kCyl").value = n; } calc(); };
  $$("#kPressSeg button").forEach(b => b.onclick = () => { $("#kPress").value = b.dataset.p; calc(); });
  $$(".form input").forEach(i => i.addEventListener("input", () => { if (["kDisp", "kCyl"].includes(i.id)) $("#kPreset").value = "custom"; calc(); }));
  $("#kPress").addEventListener("input", syncSeg);
  const _calc = calc; calc = () => { _calc(); syncSeg(); };
  function syncSeg() { $$("#kPressSeg button").forEach(b => b.classList.toggle("on", +b.dataset.p === +$("#kPress").value)); }
  calc();
})();

const TRIG = [
  ["Crank wheel tooth count", "Both use a 60-2 crank target. Count it on your M42 (crank-pulley wheel) and confirm 58 teeth + 2-tooth gap."],
  ["Missing-tooth position vs TDC", "ME7.5 expects the gap at a fixed angle before cyl-1 TDC (1.8T reference). Measure where the M42 gap sits relative to TDC with a degree wheel. If it differs, re-index the wheel or correct it in software (HaniCore exposes this; stock ME7.5 needs re-indexing)."],
  ["Crank sensor type", "1.8T G28 and M42 crank sensors are both inductive (VR). Check polarity on a scope: ME7 needs a clean zero-crossing on the falling edge of each tooth. Swap the two leads if cranking shows no RPM or the sync is erratic."],
  ["Crank sensor air gap", "Set it to the sensor spec (typically 0.5–1.5 mm). Check cranking amplitude on a scope: aim for >1 V p-p."],
  ["Cam sensor technology", "1.8T G40 is Hall (3-wire, 5 V ref / signal / GND). Confirm the M42 cam sensor is Hall and 3-wire, and check its supply voltage before you connect it to the ME7 5 V/12 V pin."],
  ["Cam target pattern", "Stock ME7.5 phase detection expects the 1.8T cam-wheel pattern. Compare the M42 cam target (tooth/window count and angles) with what your ME7.5 SW expects. If it doesn't match: fabricate a matching trigger, run a custom firmware (HaniCore), or run wasted-spark/batch without cam sync where your firmware allows it."],
  ["Cam/crank phase relationship", "Log cranking with a 2-channel scope (crank + cam) and confirm the cam edge lands in the window ME7 expects relative to the 60-2 gap."],
  ["Firing order & coil mapping", "M42 and 1.8T are both 1-3-4-2. Confirm the coil and injector output order once the TDC reference is right."],
  ["Knock sensors", "ME7.5 expects 2 knock sensors. Position and torque them per spec, or disable/adjust knock control in the cal."],
  ["Immobilizer", "Use an immo-off EEPROM/flash before first start (ME7.5 tab → 95040 commands)."],
];
function renderTrig() {
  const done = store.get("trigdone", []);
  $("#trigList").innerHTML = TRIG.map(([t, d], i) => `<label class="step ${done.includes(i) ? "done" : ""}"><input type="checkbox" data-trig="${i}" ${done.includes(i) ? "checked" : ""}><div><div class="t"><b>${t}</b></div><div class="d">${d}</div></div></label>`).join("");
}
$("#trigList").onchange = e => { const i = +e.target.dataset.trig; let d = store.get("trigdone", []); d = e.target.checked ? [...new Set([...d, i])] : d.filter(x => x !== i); store.set("trigdone", d); renderTrig(); };

// ---------- boot ----------
loadStatus(); loadFiles(); loadMe7Files().then(renderCmds); loadPins(); renderMs43(); loadMs43Bins(); renderTrig(); renderCmds();
