/* TCU Workbench single-page frontend (vanilla JS, no build step). */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = (s) => Diagrams.esc(s);

const api = {
  async get(p) { const r = await fetch(p); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText); return r.json(); },
  async post(p, body = {}, raw = false) {
    const r = await fetch(p, { method: "POST", headers: { "Content-Type": "application/json", "X-TCU-Workbench": "1" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    return raw ? r : r.json();
  },
};

function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : ""); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), err ? 7000 : 3500);
}
const safe = (fn) => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message, true); } };

const S = { page: "dashboard", hw: { devices: [], summary: {} }, setup: null, pinouts: null, settings: null,
  profiles: [], benchPreset: null, wizStep: { "wiz-zf": 0, "wiz-gm": 0, "wiz-nag": 0 }, bridge: null, timers: {} };

// ------------------------------------------------------------------ router
const PAGES = {};
function go(page) {
  S.page = page;
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  clearInterval(S.timers.page);
  const main = $("#main"); main.innerHTML = "";
  safe(PAGES[page])(main);
  history.replaceState(null, "", "#" + page);
}
$$("#nav button").forEach((b) => (b.onclick = () => go(b.dataset.page)));

async function loadCommon() {
  [S.pinouts, S.settings, S.profiles] = await Promise.all([api.get("/api/pinouts"), api.get("/api/settings"), api.get("/api/profiles")]);
}

// global pollers: hardware every 3 s, setup when running
async function pollHw() {
  try {
    S.hw = await api.get("/api/hardware");
    const s = S.hw.summary || {};
    $("#dot-hw").classList.toggle("on", !!(s.can || s.kdcan || s.esp32 || s.socketcan));
    if (S.page === "hardware") renderHwTable();
    $$("[data-port-select]").forEach(fillPortSelect);
  } catch (e) { /* server restarting */ }
}
async function pollSetup() {
  try {
    S.setup = await api.get("/api/setup");
    $("#dot-setup").classList.toggle("on", S.setup.tasks.every((t) => ["done", "present"].includes(t.status)));
    if (S.page === "setup") renderSetupTasks();
  } catch (e) { /* ignore */ }
}
setInterval(pollHw, 3000);
setInterval(() => { if (S.setup?.running || S.page === "setup") pollSetup(); }, 1000);

function fillPortSelect(sel) {
  const want = sel.dataset.portSelect; // "esp32" | "can" | "any"
  const cur = sel.value;
  const devs = (S.hw.devices || []).filter((d) => d.port && (want === "any" || d.kind.startsWith(want) || d.kind === "serial"));
  sel.innerHTML = `<option value="">(auto-detect)</option>` + devs.map((d) => `<option value="${h(d.port)}">${h(d.port)} — ${h(d.label)}</option>`).join("");
  if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
}

// ------------------------------------------------------------------ jobs
function watchJob(job, logEl, onDone) {
  let since = 0;
  logEl.textContent = "";
  const t = setInterval(async () => {
    try {
      const j = await api.get(`/api/jobs/${job.id}?since=${since}`);
      since = j.next;
      if (j.lines.length) { logEl.textContent += j.lines.join("\n") + "\n"; logEl.scrollTop = logEl.scrollHeight; }
      if (j.status !== "running") { clearInterval(t); toast(`${j.name}: ${j.status}`, j.status === "error"); onDone && onDone(j); }
    } catch (e) { clearInterval(t); }
  }, 500);
}

// --------------------------------------------------------------- dashboard
PAGES.dashboard = async (m) => {
  const [st] = await Promise.all([api.get("/api/status"), pollSetup()]);
  const done = S.setup.tasks.filter((t) => ["done", "present"].includes(t.status)).length;
  const s = S.hw.summary || {};
  m.innerHTML = `<h1>TCU Workbench</h1><p class="sub">Bench wiring, CAN simulation and ESP32 bridge firmware for running transmissions standalone.</p>
  <div class="banner warn"><b>Bench safety:</b> a powered TCU can apply clutches and engage park/drive. Keep the output shaft free, the vehicle on stands, fuse every supply, and never trust a pinout or CAN layout here until it's checked against your donor's wiring diagram or a capture. Items marked <span class="badge warn">unverified</span> came from your spec or community data and haven't been checked against factory documents.</div>
  <div class="grid">
    <div class="card"><h2>Repositories</h2><div class="kpi">${done}/${S.setup.tasks.length} <small>downloaded</small></div>
      <p class="muted small">${S.setup.dbc.length} DBC file(s) available offline.</p><button class="btn primary" onclick="go('setup')">Open setup</button></div>
    <div class="card"><h2>Hardware</h2><div class="kpi">${(s.can || 0) + (s.socketcan || 0)} <small>CAN</small> · ${s.kdcan || 0} <small>K+DCAN</small> · ${s.esp32 || 0} <small>ESP32</small></div>
      <p class="muted small">${s.enet ? "Possible ENET link detected." : "Rescans every 3 s."}</p><button class="btn" onclick="go('hardware')">Details</button></div>
    <div class="card"><h2>PlatformIO</h2><div class="kpi">${st.pio.pio ? "Ready" : "Missing"}</div>
      <p class="muted small mono">${h(st.pio.pio || "Install it from Wizard C or the Bridge Generator.")}</p></div>
    <div class="card"><h2>ECU-Workbench</h2>
      ${st.ecu_workbench.present ? `<span class="badge ok">found</span> <span class="mono small">${h(st.ecu_workbench.path)}</span>
        <p><a class="btn" href="${h(st.ecu_workbench.url)}" target="_blank" rel="noopener">Open ECU-Workbench ↗</a></p>`
      : `<span class="badge">not found</span><p class="muted small">Looked for <span class="mono">${h(st.ecu_workbench.path)}</span>. TCU Workbench runs standalone on port ${st.port}; set the ECU-Workbench path/URL below to link the two.</p>`}
      <div class="row"><input id="ecu-path" placeholder="ECU-Workbench path" value="${h(st.ecu_workbench.path)}" style="flex:1">
      <input id="ecu-url" placeholder="URL" value="${h(st.ecu_workbench.url)}" style="width:170px"><button class="btn" id="ecu-save">Save</button></div></div>
  </div>
  <h2 style="margin-top:22px">Wizards</h2>
  <div class="grid">
    <div class="card"><h3>A · BMW ZF 8HP45 / 8HP70 (Gen 1)</h3><p class="muted small">16-pin mechatronic + GWS wiring, EWS4/calibration notes, PT-CAN bench simulator.</p><button class="btn" onclick="go('wiz-zf')">Start</button></div>
    <div class="card"><h3>B · GM 6L80 / 6L90 (T43)</h3><p class="muted small">16-pin case connector, TAP input, calibration read/write notes, GMLAN simulator.</p><button class="btn" onclick="go('wiz-gm')">Start</button></div>
    <div class="card"><h3>C · Mercedes 722.6 (Ultimate-NAG52)</h3><p class="muted small">13-pin conductor plate signals → ESP32 GPIO, one-click PlatformIO build & flash.</p><button class="btn" onclick="go('wiz-nag')">Start</button></div>
  </div>
  <p class="muted small" style="margin-top:20px">Root: <span class="mono">${h(st.root)}</span> · Python ${h(st.python)} · ${h(st.os)}</p>`;
  $("#ecu-save").onclick = safe(async () => {
    await api.post("/api/settings", { ecu_workbench: { path: $("#ecu-path").value, url: $("#ecu-url").value } });
    toast("Saved"); go("dashboard");
  });
};

// ------------------------------------------------------------------- setup
PAGES.setup = async (m) => {
  m.innerHTML = `<h1>Repository Manager</h1><p class="sub">Clones open-source TCU firmware, extracts DBC definitions for offline use, and fetches GM tool release binaries.</p>
  <div class="row" style="margin-bottom:14px"><button class="btn primary" id="setup-all">Download / update all</button>
  <span class="muted small">Set <span class="mono">GITHUB_TOKEN</span> before launching if you hit GitHub API rate limits.</span></div>
  <div id="setup-tasks" class="card"></div>
  <div class="grid2" style="margin-top:14px"><div class="card"><h2>Directories</h2><div id="setup-dirs" class="small mono"></div></div>
  <div class="card"><h2>Offline DBC files</h2><div id="setup-dbc" class="small mono"></div></div></div>`;
  $("#setup-all").onclick = safe(async () => { S.setup = await api.post("/api/setup", {}); renderSetupTasks(); });
  await pollSetup();
  renderSetupTasks();
};
function renderSetupTasks() {
  const el = $("#setup-tasks"); if (!el || !S.setup) return;
  const cls = { done: "ok", present: "ok", error: "err", running: "info", idle: "" };
  el.innerHTML = `<table><tr><th style="width:28%">Item</th><th style="width:10%">Status</th><th>Progress</th><th style="width:70px"></th></tr>` +
    S.setup.tasks.map((t) => `<tr><td><b>${h(t.name)}</b></td><td><span class="badge ${cls[t.status]}">${t.status}</span></td>
      <td><div class="progress"><i style="width:${t.progress}%"></i></div><div class="small muted mono" style="margin-top:4px;word-break:break-all">${h(t.message)}</div></td>
      <td><button class="btn" data-retry="${t.id}" ${S.setup.running ? "disabled" : ""}>${t.status === "error" ? "Retry" : "Run"}</button></td></tr>`).join("") + `</table>`;
  $$("[data-retry]", el).forEach((b) => (b.onclick = safe(async () => { S.setup = await api.post("/api/setup", { only: [b.dataset.retry] }); renderSetupTasks(); })));
  $("#setup-all").disabled = S.setup.running;
  $("#setup-dirs").innerHTML = Object.entries(S.setup.dirs).map(([k, v]) => `${h(k)}: ${h(v)}`).join("<br>");
  $("#setup-dbc").innerHTML = S.setup.dbc.length ? S.setup.dbc.map(h).join("<br>") : `<span class="muted">none yet — run setup</span>`;
}

// ---------------------------------------------------------------- hardware
PAGES.hardware = async (m) => {
  m.innerHTML = `<h1>Hardware Interfaces</h1><p class="sub">USB-CAN adapters, FTDI K+DCAN cables, ENET links and ESP32 boards. Rescans every 3 seconds.</p>
  <div class="row" style="margin-bottom:12px"><button class="btn" id="hw-rescan">Rescan now</button><span class="muted small" id="hw-time"></span></div>
  <div class="card" id="hw-table"></div>
  <div class="banner info" style="margin-top:14px">Detection uses USB VID:PID and descriptor strings, so clones may be mis-labelled. gs_usb/candleLight adapters don't expose a COM port; on Linux they appear as SocketCAN <span class="mono">can0</span> once the kernel driver loads (<span class="mono">sudo ip link set can0 up type can bitrate 500000</span>). On Windows, gs_usb needs the WinUSB driver (e.g. via Zadig) for python-can.</div>`;
  $("#hw-rescan").onclick = safe(async () => { S.hw = await api.post("/api/hardware/rescan"); renderHwTable(); });
  renderHwTable();
};
function renderHwTable() {
  const el = $("#hw-table"); if (!el) return;
  const d = S.hw.devices || [];
  const kcls = (k) => (k.startsWith("can") || k === "socketcan" ? "info" : k.startsWith("kdcan") ? "warn" : k.startsWith("esp32") ? "ok" : "");
  el.innerHTML = d.length ? `<table><tr><th>Category</th><th>Device</th><th>Port</th><th>VID:PID</th><th>python-can</th></tr>` +
    d.map((x) => `<tr class="${["can", "kdcan", "esp32", "socketcan"].includes(x.kind) ? "hl" : ""}"><td><span class="badge ${kcls(x.kind)}">${h(x.category)}</span></td>
      <td>${h(x.label)}<div class="small muted">${h(x.description || "")}</div></td><td class="mono">${h(x.port || "—")}</td>
      <td class="mono">${x.vid ? h(x.vid + ":" + x.pid) : "—"}</td><td class="mono">${h(x.can_interface || "")}</td></tr>`).join("") + "</table>"
    : `<p class="muted">No USB serial, CAN or ENET devices detected.${S.hw.error ? " Error: " + h(S.hw.error) : ""}</p>`;
  const t = $("#hw-time"); if (t && S.hw.time) t.textContent = "Last scan " + new Date(S.hw.time * 1000).toLocaleTimeString();
}

// --------------------------------------------------------------- connectors
function connectorCard(cid) {
  const c = S.pinouts[cid], L = S.pinouts._legend;
  const wrap = document.createElement("div");
  wrap.className = "card";
  const draw = () => {
    const cc = S.pinouts[cid];
    wrap.innerHTML = `<div class="row"><h2 style="margin:0">${h(cc.title)}</h2><span class="spacer"></span>
      ${cc.verified ? `<span class="badge ok">${h(cc.badge || "bench wiring")}</span>` : `<span class="badge warn">unverified</span>`}
      ${cc.user_edited ? `<span class="badge info">edited</span>` : ""}</div>
      <p class="small muted">${h(cc.source)}</p>
      <div class="${cc.count > 20 && cc.layout !== "round" ? "" : "grid2"}"><div class="diagram">${Diagrams.render(cc, L)}</div><div>${Diagrams.pinTable(cc, L)}
      <div class="pin-edit" style="margin-top:10px"></div></div></div>${Diagrams.legendHtml(L)}
      ${cc.signals ? `<h3>Signals to assign</h3><div class="small">${cc.signals.map((s) => {
        const at = Object.entries(cc.pins).find(([, p]) => p.signal === s.signal);
        return `<span class="badge ${at ? "ok" : ""}" style="margin:2px">${at ? "pin " + at[0] + " · " : ""}${h(s.signal)}</span>`; }).join("")}</div>` : ""}
      ${cc.extra ? `<h3>${h(cc.extra.title)}</h3><p class="small">${h(cc.extra.text)}</p>` : ""}
      ${(cc.notes || []).length ? `<ul class="small muted">${cc.notes.map((n) => `<li>${h(n)}</li>`).join("")}</ul>` : ""}`;
    $$(".pin", wrap).forEach((g) => (g.onclick = () => editPin(g.dataset.pin)));
  };
  const editPin = (n) => {
    const cc = S.pinouts[cid], p = cc.pins[n] || { signal: "", group: "signal" };
    $$("tr[data-row]", wrap).forEach((r) => r.classList.toggle("hl", r.dataset.row === n));
    const ed = $(".pin-edit", wrap);
    const presets = (cc.signals || []).map((s) => `<option value="${h(s.signal)}" data-group="${s.group}">`).join("");
    ed.innerHTML = `<div class="card tight"><b>Pin ${n}</b><div class="row" style="margin-top:6px">
      <input list="pre-${cid}" class="e-sig" value="${h(p.signal)}" placeholder="signal name" style="flex:1"><datalist id="pre-${cid}">${presets}</datalist>
      <select class="e-grp">${Object.keys(L).filter((k) => !k.startsWith("_") && k !== "unused").map((k) => `<option ${k === p.group ? "selected" : ""}>${k}</option>`).join("")}</select></div>
      <div class="row" style="margin-top:6px"><button class="btn primary e-save">Save pin</button><button class="btn e-clear">Unassign</button></div></div>`;
    $(".e-sig", ed).oninput = (e) => { const s = (cc.signals || []).find((x) => x.signal === e.target.value); if (s) $(".e-grp", ed).value = s.group; };
    const save = safe(async (val) => {
      const ov = S.settings.pinout_overrides || {};
      ov[cid] = { ...(ov[cid] || {}), [n]: val };
      await api.post("/api/settings", { pinout_overrides: ov });
      S.settings.pinout_overrides = ov;
      S.pinouts = await api.get("/api/pinouts");
      draw(); toast(`Pin ${n} saved`);
    });
    $(".e-save", ed).onclick = () => save({ signal: $(".e-sig", ed).value.trim(), group: $(".e-grp", ed).value });
    $(".e-clear", ed).onclick = () => save(null);
  };
  draw();
  return wrap;
}

function checklist(key, items) {
  const st = S.settings.checklist || {};
  const el = document.createElement("div");
  el.className = "card";
  el.innerHTML = `<h2>Checklist</h2>` + items.map((t, i) => `<label class="chk"><input type="checkbox" data-k="${key}.${i}" ${st[key + "." + i] ? "checked" : ""}><span>${t}</span></label>`).join("");
  $$("input", el).forEach((cb) => (cb.onchange = safe(async () => {
    S.settings.checklist = { ...(S.settings.checklist || {}), [cb.dataset.k]: cb.checked };
    await api.post("/api/settings", { checklist: S.settings.checklist });
  })));
  return el;
}

function wizard(m, id, title, sub, steps) {
  m.innerHTML = `<h1>${title}</h1><p class="sub">${sub}</p><div class="steps"></div><div class="wiz-body"></div>`;
  const draw = () => {
    $(".steps", m).innerHTML = steps.map((s, i) => `<button class="${i === S.wizStep[id] ? "active" : ""}" data-i="${i}"><span class="small muted">Step ${i + 1}</span><b>${s.title}</b></button>`).join("");
    $$(".steps button", m).forEach((b) => (b.onclick = () => { S.wizStep[id] = +b.dataset.i; draw(); }));
    const body = $(".wiz-body", m); body.innerHTML = "";
    safe(steps[S.wizStep[id]].render)(body);
    const nav = document.createElement("div"); nav.className = "row"; nav.style.marginTop = "16px";
    nav.innerHTML = `<button class="btn" ${S.wizStep[id] === 0 ? "disabled" : ""}>← Back</button><span class="spacer"></span><button class="btn primary" ${S.wizStep[id] === steps.length - 1 ? "disabled" : ""}>Next →</button>`;
    const [b, n] = $$("button", nav);
    b.onclick = () => { S.wizStep[id]--; draw(); }; n.onclick = () => { S.wizStep[id]++; draw(); };
    body.appendChild(nav);
  };
  draw();
}

function benchLauncher(profile, text) {
  const el = document.createElement("div"); el.className = "card";
  el.innerHTML = `<h2>Live bench tester</h2><p>${text}</p><div class="row"><button class="btn primary">Open CAN Bench with ${h(profile)} profile</button>
    <span class="muted small">Detected CAN interfaces: ${(S.hw.summary?.can || 0) + (S.hw.summary?.socketcan || 0)}</span></div>`;
  $("button", el).onclick = () => { S.benchPreset = profile; go("bench"); };
  return el;
}

// --------------------------------------------------------------- wizard A
PAGES["wiz-zf"] = async (m) => {
  await loadCommon();
  wizard(m, "wiz-zf", "Wizard A · BMW ZF 8HP45 / 8HP70 standalone", "Gen 1 8HP from 2011–2015 X1 / F10 / F30 donors on the bench, driven by an ESP32-S3 PT-CAN gateway.", [
    { title: "Bench wiring", render: (b) => {
      b.append(connectorCard("zf8hp_16"), document.createElement("br"), connectorCard("gws_10"), document.createElement("br"),
        connectorCard("esp32_gateway_inputs"), document.createElement("br"),
        checklist("zf.wiring", ["Pinouts confirmed against the donor's wiring diagram (ISTA/ETM)", "KL30 fused at 30 A; KL15 on a switch",
          "Grounds on pins 13 and 16 to a common star ground", "PT-CAN twisted pair, 120 Ω at the TCU end and 120 Ω at the gateway (≈60 Ω measured H–L, power off)",
          "GWS shifter on the same PT-CAN pair", "Brake switch and paddles to ESP32 through dividers/optos (3.3 V max)", "Bench supply current-limited for first power-up"]));
    } },
    { title: "EWS4 & calibration", render: (b) => {
      const mt = S.settings.manual_tools, ex = S.settings.manual_tools_exist;
      b.innerHTML = `<div class="grid2"><div class="card"><h2>EWS4 / ISN immobiliser on 8HP</h2>
        <p>On EWS4-era cars the EGS is paired with the DME and won't release drive without the matching immobiliser exchange. For a standalone swap you need one of:</p>
        <ol class="guide"><li><b>Bring the matching DME</b> and run it on the bench/vehicle so the pairing stays intact (the most predictable option).</li>
        <li><b>Re-align the ISN</b> with dealer-level tools (ISTA/E-Sys with valid FSC/ISN data for <i>your</i> modules).</li>
        <li><b>Have the EGS software reflashed by a tuning tool</b> that supports immobiliser-off for ZF 8HP Gen 1, for your own donor unit. Back up the original flash first.</li></ol>
        <p class="muted small">See the <b>EWS / ISN Unlock</b> page for a guided read/compare/align workflow. This workbench doesn't bypass the immobiliser itself; it gives you diagnostics, the alignment helper for an owned pair, and tool slots. Record your EGS's original I-level, HW/SW numbers and a full backup in <span class="mono">backups/</span> before changing anything.</p></div>
        <div class="card"><h2>Alpina B3 / D3 calibration</h2>
        <ol class="guide"><li>Read and save the donor EGS identification (ZB number, HW/SW, I-level) with E-Sys/INPA.</li>
        <li>In your SP-Daten/PSdZData, look up the Alpina B3/D3 EGS ZB/SGBM entries that match your EGS <b>hardware</b> number. Only flash a calibration released for that HW.</li>
        <li>Flash with WinKFP (ZB update) or E-Sys (TAL with the Alpina SWFL) over K+DCAN or ENET on a stable 13.5–14 V supply.</li>
        <li>Code/adapt: reset adaptations, then run the TCU's learning procedure.</li></ol>
        <p class="muted small">Faster shifts and true manual hold depend on the calibration you flash and what the gateway firmware sends. Verify on the bench before driving.</p>
        <h3>Your tool slots</h3><table>${["winkfp", "esys", "psdzdata", "sp_daten", "inpa_ediabas"].map((k) => `<tr><td>${k}</td><td class="mono small">${h(mt[k] || "—")}</td><td>${mt[k] ? (ex[k] ? '<span class="badge ok">found</span>' : '<span class="badge err">missing</span>') : '<span class="badge">not set</span>'}</td></tr>`).join("")}</table>
        <button class="btn" onclick="go('manual')" style="margin-top:8px">Edit tool paths</button></div></div>`;
      b.append(document.createElement("br"), checklist("zf.flash", ["Original EGS flash/ID backed up to backups/", "Battery charger / stable PSU connected (≥13.5 V)",
        "Calibration matches EGS hardware number", "Adaptations reset after flash"]));
    } },
    { title: "PT-CAN bench test", render: (b) => {
      b.append(benchLauncher("bmw_ptcan", "Send simulated DME frames (RPM, torque, pedal, coolant, brake) at 500 kbps and decode GWS shifter and EGS gear frames live. The profile is seeded from opendbc's E9x DBC; edit it to match your F-series donor."));
    } },
  ]);
};

// --------------------------------------------------------------- wizard B
PAGES["wiz-gm"] = async (m) => {
  await loadCommon(); await pollSetup();
  wizard(m, "wiz-gm", "Wizard B · GM 6L80 / 6L90 (T43) standalone", "2007–2014 internal-TCM 6-speed on the bench over HS-GMLAN.", [
    { title: "Case connector", render: (b) => {
      b.append(connectorCard("t43_16"), document.createElement("br"), connectorCard("esp32_gateway_inputs"), document.createElement("br"),
        checklist("gm.wiring", ["Pinout confirmed against GM service info for your exact RPO (MYC/MYD/MYA…)", "Battery +12 V fused at 15 A",
          "Ignition +12 V on a switch", "HS-GMLAN twisted pair, 120 Ω at each end", "TAP switch resistances measured (rest/up/down)"]));
    } },
    { title: "Calibration read/write", render: (b) => {
      const t = Object.fromEntries(S.setup.tasks.map((x) => [x.id, x]));
      b.innerHTML = `<div class="grid2"><div class="card"><h2>Tools</h2><table>
        <tr><td>PCM Hammer</td><td><span class="badge ${["done", "present"].includes(t.pcmhammer.status) ? "ok" : ""}">${t.pcmhammer.status}</span></td><td class="small mono">${h(t.pcmhammer.message)}</td></tr>
        <tr><td>UniversalPatcher</td><td><span class="badge ${["done", "present"].includes(t.upatcher.status) ? "ok" : ""}">${t.upatcher.status}</span></td><td class="small mono">${h(t.upatcher.message)}</td></tr></table>
        <p class="small muted">Both are Windows tools. Binaries land in <span class="mono">GM-6L80/tools/</span>.</p>
        <div class="banner warn small"><b>Check tool support first:</b> PCM Hammer targets GM P01/P59-family PCMs (e.g. 4L80E trucks), and as far as I know it does not read or write the T43 TCM. For T43 6L80/6L90 calibration access you'll likely need a tool that explicitly supports T43. UniversalPatcher can edit bins once you have a read. Confirm against each tool's current docs.</div>
        <button class="btn" onclick="go('setup')">Download tools</button></div>
        <div class="card"><h2>Procedure</h2><ol class="guide">
        <li><b>Bench read:</b> power the T43 (battery + ignition) and connect an OBD-II J2534/VPW-capable interface to HS-GMLAN with 120 Ω termination. Read and save the full flash to <span class="mono">backups/</span> before anything else.</li>
        <li><b>Immobiliser/VATS:</b> on most GM platforms VATS/passlock lives in the ECM/BCM, not the TCM. For a standalone T43 the usual job is giving it the ECM frames it expects (RPM, torque, pedal, coolant). That's what the bridge generator produces.</li>
        <li><b>Edit:</b> open the read in UniversalPatcher with a matching XDF/definition for your OS ID. Adjust shift speeds, line pressure vs torque, and TCC schedules in small steps.</li>
        <li><b>Write back:</b> write the calibration segment only (not the OS) when possible, at a stable supply voltage, then clear adapts.</li></ol></div></div>`;
      b.append(document.createElement("br"), checklist("gm.flash", ["Full read saved to backups/ with OS ID noted", "Tool confirmed to support T43", "Calibration-only write", "Adapts cleared"]));
    } },
    { title: "GMLAN bench test", render: (b) => b.append(benchLauncher("gm_gmlan", "Send simulated ECM frames (RPM, TPS, coolant, brake) at 500 kbps and decode PRNDL/transmission-state frames. Add the engine-torque frames your T43 expects as custom frames in the Bridge Generator.")) },
  ]);
};

// --------------------------------------------------------------- wizard C
PAGES["wiz-nag"] = async (m) => {
  await loadCommon();
  const gpio = await api.get("/api/nag52/gpio");
  wizard(m, "wiz-nag", "Wizard C · Mercedes 722.6 with Ultimate-NAG52", "Open-source EGS52/53 replacement by rnd-ash. Firmware targets the classic ESP32 (esp-wrover-kit), not the ESP32-S3.", [
    { title: "Conductor plate & GPIO", render: (b) => {
      b.append(connectorCard("nag52_board_v13b"), document.createElement("br"), connectorCard("nag52_13"));
      const c = document.createElement("div"); c.className = "card"; c.style.marginTop = "14px";
      if (!gpio.present) c.innerHTML = `<h2>ESP32 GPIO map</h2><p class="muted">Clone ultimate-nag52-fw (Repositories) to load the per-board-revision GPIO map from <span class="mono">src/board_config.cpp</span>.</p>`;
      else {
        const boards = Object.keys(gpio.boards);
        c.innerHTML = `<h2>ESP32 GPIO map <span class="badge ok">from board_config.cpp</span></h2><div class="tabs">${boards.map((x, i) => `<button class="${i === boards.length - 1 ? "active" : ""}" data-b="${x}">${h(x.replace("GpioMatrix", ""))}</button>`).join("")}</div><div class="gp"></div>`;
        const show = (bn) => { $$(".tabs button", c).forEach((x) => x.classList.toggle("active", x.dataset.b === bn));
          $(".gp", c).innerHTML = `<table><tr><th>Function</th><th>GPIO</th><th>Comment</th></tr>${gpio.boards[bn].map((r) => `<tr><td class="mono">${h(r.name)}</td><td class="mono">${h(r.gpio)}</td><td>${h(r.comment)}</td></tr>`).join("")}</table>`; };
        $$(".tabs button", c).forEach((x) => (x.onclick = () => show(x.dataset.b)));
        show(boards[boards.length - 1]);
      }
      b.append(c);
    } },
    { title: "Build & flash", render: async (b) => {
      const st = await api.get("/api/pio");
      b.innerHTML = `<div class="card"><h2>Ultimate-NAG52 firmware</h2>
        <div class="row"><span>PlatformIO: ${st.pio ? `<span class="badge ok">ready</span> <span class="mono small">${h(st.pio)}</span>` : `<span class="badge err">missing</span>`}</span>
        <span>Firmware: ${st.nag52_present ? '<span class="badge ok">cloned</span>' : '<span class="badge err">not cloned</span>'}</span></div>
        <div class="row" style="margin-top:12px">${st.pio ? "" : `<button class="btn" id="pio-inst">Install PlatformIO</button>`}
        ${st.nag52_present ? "" : `<button class="btn" onclick="go('setup')">Clone firmware</button>`}
        <label class="f">Environment<select id="nag-env">${(gpio.envs || ["unified"]).map((e) => `<option>${h(e)}</option>`).join("")}</select></label>
        <label class="f">Upload port<select id="nag-port" data-port-select="esp32"></select></label>
        <button class="btn" id="nag-build">Build</button><button class="btn primary" id="nag-up">Build & upload</button></div>
        <p class="small muted">Runs <span class="mono">pio run -e &lt;env&gt; [-t upload --upload-port PORT]</span> in <span class="mono">${h(st.nag52_dir)}</span>. The first build downloads the ESP32 toolchain (several hundred MB).</p>
        <div class="log" id="nag-log"></div></div>`;
      fillPortSelect($("#nag-port"));
      const run = (action) => safe(async () => watchJob(await api.post("/api/pio/run", { project: "nag52", action, env: $("#nag-env").value, port: $("#nag-port").value || null }), $("#nag-log")));
      $("#nag-build").onclick = run("build"); $("#nag-up").onclick = run("upload");
      if ($("#pio-inst")) $("#pio-inst").onclick = safe(async () => watchJob(await api.post("/api/pio/install"), $("#nag-log"), () => go("wiz-nag")));
      b.append(document.createElement("br"), checklist("nag.flash", ["Board revision identified (V1.1 / V1.2 / V1.3…)", "TCU powered from bench supply, solenoid connector unplugged for first flash",
        "Configured via the Ultimate-NAG52 config app after flashing (vehicle/engine profile)"]));
    } },
  ]);
};

// --------------------------------------------------------------- CAN bench
PAGES.bench = async (m) => {
  await loadCommon();
  const st = await api.get("/api/can/state");
  const preset = S.benchPreset || st.info.profile || "bmw_ptcan"; S.benchPreset = null;
  m.innerHTML = `<h1>CAN Bench</h1><p class="sub">Simulated engine frames out, decoded TCU/shifter frames in. Use <b>virtual + demo</b> to try the UI without hardware.</p>
  <div class="card" id="cb-conn"><div class="row">
    <label class="f">Interface<select id="cb-if">${["virtual", "slcan", "gs_usb", "socketcan", "pcan", "kvaser"].map((x) => `<option>${x}</option>`).join("")}</select></label>
    <label class="f">Channel<input id="cb-ch" list="cb-chl" placeholder="COM5 / /dev/ttyACM0 / can0 / PCAN_USBBUS1"><datalist id="cb-chl"></datalist></label>
    <label class="f">Bitrate<select id="cb-br"><option>500000</option><option>250000</option><option>125000</option><option>1000000</option></select></label>
    <label class="f">Profile<select id="cb-pr">${S.profiles.map((p) => `<option value="${p.id}" ${p.id === preset ? "selected" : ""}>${h(p.name)}</option>`).join("")}</select></label>
    <label class="f">Demo TCU<input type="checkbox" id="cb-demo" checked></label>
    <button class="btn primary" id="cb-go">Connect</button><button class="btn" id="cb-stop">Disconnect</button></div>
    <div class="small muted" id="cb-caveat" style="margin-top:8px"></div></div>
  <div class="grid2" style="margin-top:14px">
    <div class="card"><div class="row"><h2 style="margin:0">Simulated engine</h2><span class="spacer"></span><button class="btn primary" id="cb-tx">Start TX</button></div>
      <div id="cb-sliders" style="margin-top:10px"></div><h3>TX frames</h3><div id="cb-txf" class="small"></div></div>
    <div class="card"><h2>Decoded from TCU / shifter</h2><div id="cb-dec"></div><h3>Stats</h3><div id="cb-stats" class="small mono"></div></div></div>
  <div class="grid2" style="margin-top:14px"><div class="card"><h2>Frames on bus</h2><div id="cb-frames" class="small" style="max-height:340px;overflow:auto"></div></div>
  <div class="card"><h2>RX log</h2><div class="log" id="cb-log"></div></div></div>`;
  const chl = $("#cb-chl");
  chl.innerHTML = (S.hw.devices || []).filter((d) => d.port).map((d) => `<option value="${h(d.port)}">${h(d.label)}</option>`).join("");
  const caveat = async () => { const p = await api.get("/api/profiles/" + $("#cb-pr").value);
    $("#cb-caveat").innerHTML = `<b>${h(p.source)}</b><ul>${p.caveats.map((c) => `<li>${h(c)}</li>`).join("")}</ul>`; };
  $("#cb-pr").onchange = safe(caveat); caveat();
  $("#cb-if").onchange = () => { const v = $("#cb-if").value; $("#cb-demo").disabled = v !== "virtual";
    const det = (S.hw.devices || []).find((d) => d.can_interface === v && d.port); if (det) $("#cb-ch").value = det.port; };
  const sliders = [["rpm", "Engine RPM", 0, 7500, 10], ["pedal_pct", "Pedal %", 0, 100, 0.5], ["torque_nm", "Engine torque Nm", -60, 600, 1],
    ["torque_max_nm", "Max available Nm", 0, 800, 1], ["coolant_c", "Coolant °C", -30, 130, 1], ["oil_c", "Oil °C", -30, 150, 1], ["baro_hpa", "Baro hPa", 800, 1100, 1]];
  const drawSliders = (vals) => {
    $("#cb-sliders").innerHTML = sliders.map(([k, l, a, b, s]) => `<div class="slider-row"><span class="small">${l}</span><input type="range" min="${a}" max="${b}" step="${s}" value="${vals[k]}" data-k="${k}"><span class="mono small" id="v-${k}">${vals[k]}</span></div>`).join("") +
      `<div class="slider-row"><span class="small">Brake switch</span><label><input type="checkbox" data-k="brake" ${vals.brake ? "checked" : ""}> pressed</label><span></span></div>
       <div class="slider-row"><span class="small">Kick-down</span><label><input type="checkbox" data-k="kickdown" ${vals.kickdown ? "checked" : ""}> active</label><span></span></div>`;
    let pend = null;
    $$("#cb-sliders input").forEach((i) => (i.oninput = () => {
      const v = i.type === "checkbox" ? (i.checked ? 1 : 0) : +i.value;
      if (i.type !== "checkbox") $("#v-" + i.dataset.k).textContent = v;
      clearTimeout(pend); pend = setTimeout(() => api.post("/api/can/values", { [i.dataset.k]: v }).catch(() => {}), 40);
    }));
  };
  drawSliders(st.values);
  $("#cb-go").onclick = safe(async () => { await api.post("/api/can/connect", { interface: $("#cb-if").value, channel: $("#cb-ch").value, bitrate: +$("#cb-br").value, profile: $("#cb-pr").value, demo: $("#cb-demo").checked }); toast("Connected"); });
  $("#cb-stop").onclick = safe(() => api.post("/api/can/disconnect"));
  $("#cb-tx").onclick = safe(async () => { const s = await api.get("/api/can/state"); await api.post("/api/can/tx", { running: !s.tx_running }); });
  const refresh = async () => {
    let s; try { s = await api.get("/api/can/state"); } catch (e) { return; }
    $("#dot-can").classList.toggle("on", s.connected);
    if (S.page !== "bench") return;
    $("#cb-tx").textContent = s.tx_running ? "Stop TX" : "Start TX";
    $("#cb-tx").className = "btn " + (s.tx_running ? "danger" : "primary");
    $("#cb-tx").disabled = !s.connected;
    $("#cb-stats").innerHTML = s.connected ? `${h(s.info.interface)} ${h(s.info.channel || "")} @ ${s.info.bitrate} · tx ${s.stats.tx} · rx ${s.stats.rx} · err ${s.stats.errors}${s.demo ? ' · <span class="badge warn">DEMO TCU (simulated RX)</span>' : ""}${s.error ? `<br><span style="color:var(--err)">${h(s.error)}</span>` : ""}` : "not connected";
    const prof = S.profiles.find((p) => p.id === s.info.profile);
    if (s.connected && prof) {
      const full = S._prof?.id === prof.id ? S._prof : (S._prof = await api.get("/api/profiles/" + prof.id));
      $("#cb-txf").innerHTML = full.tx.map((t) => `<label style="margin-right:12px"><input type="checkbox" data-id="${t.id}" ${s.enabled[t.id] !== false ? "checked" : ""}> 0x${t.id.toString(16).toUpperCase().padStart(3, "0")} ${h(t.name)} <span class="muted">${t.period_ms} ms</span></label>`).join("");
      $$("#cb-txf input").forEach((i) => (i.onchange = () => api.post("/api/can/tx", { running: s.tx_running, enabled: { [i.dataset.id]: i.checked } })));
    }
    $("#cb-dec").innerHTML = Object.keys(s.decoded).length ? Object.entries(s.decoded).map(([id, d]) => `<div class="card tight" style="margin-bottom:8px"><b>${id}</b> ${h(d.name)} <span class="muted small">${((Date.now() / 1000 - d.ts) * 1000).toFixed(0)} ms ago</span>
      <div class="row" style="margin-top:6px">${Object.entries(d.values).map(([k, v]) => `<div style="min-width:110px"><div class="small muted">${h(k)}</div><div class="gauge">${v}</div></div>`).join("")}</div></div>`).join("")
      : `<p class="muted">No decodable frames yet. Shifter/gear frames appear here when the TCU or GWS transmits (or with the demo TCU on the virtual bus).</p>`;
    $("#cb-frames").innerHTML = `<table><tr><th>ID</th><th>Dir</th><th>DLC</th><th>Data</th><th>Count</th></tr>${s.frames.map((f) => `<tr><td class="mono">${f.id_hex}</td><td>${f.dir}</td><td>${f.dlc}</td><td class="mono">${f.data}</td><td>${f.count}</td></tr>`).join("")}</table>`;
    $("#cb-log").textContent = s.log.map((l) => `${l.t.toFixed(3)}  0x${l.id.toString(16).toUpperCase().padStart(3, "0")}  ${l.data}`).join("\n");
  };
  refresh(); S.timers.page = setInterval(refresh, 300);
};

// --------------------------------------------------------- bridge generator
PAGES.bridge = async (m) => {
  await loadCommon();
  const meta = await api.get("/api/bridge/defaults");
  const C = S.bridge || JSON.parse(JSON.stringify(meta.saved || meta.defaults));
  for (const [k, v] of Object.entries(meta.defaults)) if (C[k] === undefined) C[k] = JSON.parse(JSON.stringify(v));
  S.bridge = C;
  m.innerHTML = `<h1>ESP32-S3 Dual-CAN Bridge Generator</h1><p class="sub">Outputs a complete PlatformIO/Arduino project: sensor or ECU-CAN inputs → periodic BMW PT-CAN or GM HS-GMLAN frames for the TCU.</p>
  <div class="grid2"><div class="card"><h2>Target</h2><div class="row">
    <label class="f">Project name<input id="b-name" value="${h(C.name)}"></label>
    <label class="f">Output profile<select id="b-prof">${S.profiles.map((p) => `<option value="${p.id}" ${p.id === C.profile ? "selected" : ""}>${h(p.name)}</option>`).join("")}</select></label>
    <label class="f">PlatformIO board<input id="b-board" value="${h(C.board)}"></label></div>
    <h3>CAN 2 OUT — TWAI + SN65HVD230/TJA1051</h3><div class="row">
    <label class="f">TX GPIO<input type="number" id="b-otx" value="${C.can_out.tx_pin}"></label><label class="f">RX GPIO<input type="number" id="b-orx" value="${C.can_out.rx_pin}"></label>
    <label class="f">Bitrate<select id="b-obr">${[500000, 250000, 125000, 1000000].map((x) => `<option ${x === C.can_out.bitrate ? "selected" : ""}>${x}</option>`).join("")}</select></label></div>
    <h3>CAN 1 IN — MCP2515 (optional, from ECU)</h3><div class="row">
    <label class="f">Enabled<input type="checkbox" id="b-ien" ${C.can_in.enabled ? "checked" : ""}></label>
    ${["sck", "miso", "mosi", "cs"].map((k) => `<label class="f">${k.toUpperCase()}<input type="number" id="b-i${k}" value="${C.can_in[k]}"></label>`).join("")}
    <label class="f">Crystal MHz<select id="b-ixt">${[8, 16, 20].map((x) => `<option ${x === C.can_in.crystal_mhz ? "selected" : ""}>${x}</option>`).join("")}</select></label>
    <label class="f">Bitrate<select id="b-ibr">${[500000, 250000, 125000, 1000000].map((x) => `<option ${x === C.can_in.bitrate ? "selected" : ""}>${x}</option>`).join("")}</select></label>
    <label class="f">Timeout ms<input type="number" id="b-ito" value="${C.can_in.timeout_ms}"></label></div>
    <p class="small muted">Default GPIOs are placeholders. Set them to your board (e.g. LilyGo T-2CAN schematic). The ESP32-S3 has one TWAI controller, so the second channel uses an MCP2515.</p></div>
    <div class="card"><h2>Torque model</h2><div id="b-curve"></div>
      <div class="slider-row"><span class="small">Torque scale</span><input type="range" min="10" max="200" value="${C.torque.scale_pct}" id="b-scale"><span class="mono small" id="b-scale-v">${C.torque.scale_pct}%</span></div>
      <div class="slider-row"><span class="small">Pedal gamma</span><input type="range" min="0.3" max="3" step="0.05" value="${C.torque.pedal_gamma}" id="b-gamma"><span class="mono small" id="b-gamma-v">${C.torque.pedal_gamma}</span></div>
      <div class="row"><label class="f">Idle Nm<input type="number" id="b-idle" value="${C.torque.idle_nm}"></label><label class="f">Overrun Nm<input type="number" id="b-over" value="${C.torque.overrun_nm}"></label>
      <label class="f">Min avail Nm<input type="number" id="b-min" value="${C.torque.min_nm}"></label><label class="f">Kick-down %<input type="number" id="b-kd" value="${C.kickdown_pct}"></label></div>
      <p class="small muted">torque = idle + (curve(rpm) × scale − idle) × pedal<sup>γ</sup>; overrun torque at closed pedal. Drag the curve points or use the sliders below the chart.</p></div></div>
  <div class="card" style="margin-top:14px"><h2>Inputs</h2><div id="b-inputs"></div></div>
  <div class="card" style="margin-top:14px"><h2>Output frames</h2><div id="b-frames"></div></div>
  <div class="card" style="margin-top:14px"><div class="row"><h2 style="margin:0">Generated project</h2><span class="spacer"></span>
    <button class="btn" id="b-prev">Refresh preview</button><button class="btn primary" id="b-exp">Export & download .zip</button>
    <label class="f">Port<select id="b-port" data-port-select="esp32"></select></label><button class="btn" id="b-build">Build</button><button class="btn" id="b-up">Upload</button></div>
    <div class="tabs" id="b-tabs"></div><pre class="code" id="b-code"></pre><div class="log" id="b-log" style="height:160px"></div></div>`;
  fillPortSelect($("#b-port"));

  // ---- curve editor
  const drawCurve = () => {
    const t = C.torque, W = 520, H = 220, P = 34;
    const xmax = Math.max(...t.rpm) * 1.05, ymax = Math.max(100, ...t.nm.map((v) => v * Math.max(1, t.scale_pct / 100))) * 1.15;
    const X = (r) => P + (r / xmax) * (W - P - 10), Y = (n) => H - P - (n / ymax) * (H - P - 10);
    const pts = t.rpm.map((r, i) => [X(r), Y(t.nm[i])]), spts = t.rpm.map((r, i) => [X(r), Y(t.nm[i] * t.scale_pct / 100)]);
    let grid = "";
    for (let i = 0; i <= 4; i++) { const n = (ymax / 4) * i; grid += `<line x1="${P}" x2="${W - 10}" y1="${Y(n)}" y2="${Y(n)}" stroke="#1c2836"/><text x="${P - 4}" y="${Y(n) + 4}" fill="#5f7183" font-size="10" text-anchor="end">${n.toFixed(0)}</text>`; }
    for (let r = 0; r <= xmax; r += 1000) grid += `<text x="${X(r)}" y="${H - P + 14}" fill="#5f7183" font-size="10" text-anchor="middle">${r}</text>`;
    $("#b-curve").innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;touch-action:none" id="b-svg">${grid}
      <text x="${W - 10}" y="${H - 4}" fill="#5f7183" font-size="10" text-anchor="end">rpm</text><text x="${P + 6}" y="14" fill="#5f7183" font-size="10">Nm</text>
      <polyline points="${pts.map((p) => p.join(",")).join(" ")}" fill="none" stroke="#475569" stroke-dasharray="4 4"/>
      <polyline points="${spts.map((p) => p.join(",")).join(" ")}" fill="none" stroke="#38bdf8" stroke-width="2.5"/>
      ${spts.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="7" fill="#a78bfa" stroke="#0b0f14" stroke-width="2" data-i="${i}" style="cursor:ns-resize"/>`).join("")}</svg>
      <div class="row small">${t.rpm.map((r, i) => `<label class="f" style="width:72px">${r} rpm<input type="number" value="${t.nm[i]}" data-nm="${i}" style="width:68px"></label>`).join("")}</div>`;
    $$("#b-curve [data-nm]").forEach((inp) => (inp.onchange = () => { C.torque.nm[+inp.dataset.nm] = +inp.value; drawCurve(); }));
    const svg = $("#b-svg"); let drag = null;
    $$("circle[data-i]", svg).forEach((c) => (c.onpointerdown = (e) => { drag = +c.dataset.i; svg.setPointerCapture(e.pointerId); }));
    svg.onpointermove = (e) => { if (drag === null) return; const r = svg.getBoundingClientRect(); const y = ((e.clientY - r.top) / r.height) * H;
      const nm = Math.max(0, ((H - P - y) / (H - P - 10)) * ymax) / (t.scale_pct / 100); C.torque.nm[drag] = Math.round(nm); drawCurve(); drag = drag; };
    svg.onpointerup = () => { drag = null; };
  };
  drawCurve();
  $("#b-scale").oninput = (e) => { C.torque.scale_pct = +e.target.value; $("#b-scale-v").textContent = e.target.value + "%"; drawCurve(); };
  $("#b-gamma").oninput = (e) => { C.torque.pedal_gamma = +e.target.value; $("#b-gamma-v").textContent = e.target.value; };

  // ---- inputs table
  const fields = { analog: ["pin", "v_min", "v_max", "out_min", "out_max", "divider"], digital: ["pin", "active_low"], pulse: ["pin", "ppr", "edge"],
    can: ["can.id", "can.start", "can.length", "can.intel", "can.signed", "can.factor", "can.offset"], const: ["value"] };
  const getp = (o, p) => p.split(".").reduce((a, k) => (a || {})[k], o);
  const setp = (o, p, v) => { const ks = p.split("."); let a = o; ks.slice(0, -1).forEach((k) => (a = a[k] = a[k] || {})); a[ks.at(-1)] = v; };
  const drawInputs = () => {
    $("#b-inputs").innerHTML = `<table><tr><th>Variable</th><th>Source</th><th>Parameters</th><th>Failsafe</th></tr>${meta.input_vars.map((v) => {
      const i = C.inputs[v] = C.inputs[v] || { source: "const", value: 0, failsafe: 0 };
      return `<tr><td class="mono">${v}</td><td><select data-v="${v}" data-f="source">${Object.keys(fields).map((s) => `<option ${s === i.source ? "selected" : ""}>${s}</option>`).join("")}</select></td>
      <td class="row">${fields[i.source].map((f) => { const val = getp(i, f);
        if (f.endsWith("active_low") || f.endsWith("intel") || f.endsWith("signed")) return `<label class="small"><input type="checkbox" data-v="${v}" data-f="${f}" ${val ?? (f.endsWith("signed") ? false : true) ? "checked" : ""}> ${f.split(".").at(-1)}</label>`;
        if (f === "edge") return `<select data-v="${v}" data-f="edge"><option ${val !== "rising" ? "selected" : ""}>falling</option><option ${val === "rising" ? "selected" : ""}>rising</option></select>`;
        if (f === "can.id") return `<label class="f">id (hex)<input data-v="${v}" data-f="can.id" data-hex="1" value="${val !== undefined ? "0x" + (+val).toString(16).toUpperCase() : ""}" style="width:80px"></label>`;
        return `<label class="f">${f.split(".").at(-1)}<input type="number" step="any" data-v="${v}" data-f="${f}" value="${val ?? ""}" style="width:72px"></label>`; }).join("")}</td>
      <td><input type="number" step="any" data-v="${v}" data-f="failsafe" value="${i.failsafe ?? 0}" style="width:72px"></td></tr>`; }).join("")}</table>
      <p class="small muted">Analog: sensor volts = pin volts × divider (10k/18k divider ≈ 1.556). CAN sources need CAN 1 enabled. Failsafe is used when a CAN or pulse input goes stale.</p>`;
    $$("#b-inputs [data-v]").forEach((el) => (el.onchange = () => {
      const i = C.inputs[el.dataset.v];
      let v = el.type === "checkbox" ? el.checked : el.dataset.hex ? parseInt(el.value, 16) || 0 : el.tagName === "SELECT" ? el.value : +el.value;
      setp(i, el.dataset.f, v);
      if (el.dataset.f === "source") drawInputs();
    }));
  };
  drawInputs();

  // ---- frames table
  const drawFrames = async () => {
    const p = await api.get("/api/profiles/" + C.profile);
    $("#b-frames").innerHTML = `<div class="banner warn small">${p.caveats.map(h).join("<br>")}</div><table><tr><th>On</th><th>ID</th><th>Message</th><th>Period ms</th><th>Checksum</th><th>Signals → source</th></tr>${p.tx.map((f) => {
      const o = C.frames[f.id] = C.frames[f.id] || {}; const cs = { ...f.checksum, ...(o.checksum || {}) };
      return `<tr><td><input type="checkbox" data-fid="${f.id}" data-k="enabled" ${o.enabled !== false ? "checked" : ""}></td><td class="mono">0x${f.id.toString(16).toUpperCase().padStart(3, "0")}</td><td>${h(f.name)}</td>
      <td><input type="number" data-fid="${f.id}" data-k="period_ms" value="${o.period_ms ?? f.period_ms}" style="width:70px"></td>
      <td class="row"><select data-fid="${f.id}" data-k="cs.type">${meta.checksums.map((c) => `<option ${c === cs.type ? "selected" : ""}>${c}</option>`).join("")}</select>
        <label class="f">byte<input type="number" data-fid="${f.id}" data-k="cs.byte" value="${cs.byte ?? 0}" style="width:50px"></label>
        <label class="small"><input type="checkbox" data-fid="${f.id}" data-k="cs.add_id" ${cs.add_id ? "checked" : ""}> +ID</label>
        <label class="f">init<input data-fid="${f.id}" data-k="cs.init" value="${cs.init ?? ""}" placeholder="0/0xFF" style="width:56px"></label>
        <label class="f">xorout<input data-fid="${f.id}" data-k="cs.xorout" value="${cs.xorout ?? ""}" style="width:56px"></label></td>
      <td class="small">${f.signals.map((s) => `${h(s.name)} → <span class="mono">${h(s.src === "const" ? s.value : s.src)}</span>`).join("<br>")}</td></tr>`; }).join("")}</table>
      <p class="small muted">Leave checksum at <b>none</b> unless you've verified the algorithm against a capture. Wrong checksums make most TCUs ignore the frame.</p>`;
    $$("#b-frames [data-fid]").forEach((el) => (el.onchange = () => {
      const o = C.frames[el.dataset.fid]; const k = el.dataset.k;
      const v = el.type === "checkbox" ? el.checked : el.tagName === "SELECT" ? el.value : el.value === "" ? undefined : k === "period_ms" ? +el.value : Number(el.value);
      if (k.startsWith("cs.")) { o.checksum = o.checksum || {}; if (v === undefined) delete o.checksum[k.slice(3)]; else o.checksum[k.slice(3)] = v; } else o[k] = v;
    }));
  };
  await drawFrames();

  const collect = () => {
    C.name = $("#b-name").value; C.board = $("#b-board").value;
    C.can_out = { tx_pin: +$("#b-otx").value, rx_pin: +$("#b-orx").value, bitrate: +$("#b-obr").value };
    C.can_in = { enabled: $("#b-ien").checked, sck: +$("#b-isck").value, miso: +$("#b-imiso").value, mosi: +$("#b-imosi").value, cs: +$("#b-ics").value,
      crystal_mhz: +$("#b-ixt").value, bitrate: +$("#b-ibr").value, timeout_ms: +$("#b-ito").value };
    Object.assign(C.torque, { idle_nm: +$("#b-idle").value, overrun_nm: +$("#b-over").value, min_nm: +$("#b-min").value });
    C.kickdown_pct = +$("#b-kd").value;
    return C;
  };
  $("#b-prof").onchange = safe(async () => { C.profile = $("#b-prof").value; C.frames = {}; await drawFrames(); });
  let files = null, tab = "include/config.h";
  const showTab = () => { $("#b-tabs").innerHTML = Object.keys(files).map((f) => `<button class="${f === tab ? "active" : ""}" data-f="${f}">${f}</button>`).join("");
    $$("#b-tabs button").forEach((b) => (b.onclick = () => { tab = b.dataset.f; showTab(); })); $("#b-code").textContent = files[tab]; };
  const preview = safe(async () => { files = await api.post("/api/bridge/preview", collect()); showTab(); });
  $("#b-prev").onclick = preview; preview();
  $("#b-exp").onclick = safe(async () => {
    const r = await api.post("/api/bridge/export", collect(), true);
    const blob = await r.blob(); const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = C.name + ".zip"; a.click();
    toast("Exported to " + r.headers.get("X-Export-Path"));
  });
  const pio = (action) => safe(async () => {
    await api.post("/api/bridge/export", collect(), true);
    watchJob(await api.post("/api/pio/run", { project: "bridge:" + C.name.replace(/[^A-Za-z0-9_-]/g, "-"), action, port: $("#b-port").value || null }), $("#b-log"));
  });
  $("#b-build").onclick = pio("build"); $("#b-up").onclick = pio("upload");
};

// ------------------------------------------------------------- DBC browser
PAGES.dbc = async (m) => {
  const files = await api.get("/api/dbc");
  await loadCommon();
  m.innerHTML = `<h1>DBC Browser</h1><p class="sub">Browse the offline opendbc definitions and check the built-in profiles against them.</p>
  ${files.length ? "" : `<div class="banner warn">No DBC files yet. Run the Repositories setup first.</div>`}
  <div class="card"><div class="row"><select id="d-file">${files.map((f) => `<option>${h(f)}</option>`).join("")}</select><input id="d-q" placeholder="filter id / name / signal">
  <select id="d-prof">${S.profiles.map((p) => `<option value="${p.id}">${h(p.name)}</option>`).join("")}</select><button class="btn" id="d-cmp">Compare profile with DBC</button></div></div>
  <div class="card" style="margin-top:14px" id="d-out"></div>`;
  let msgs = [];
  const load = safe(async () => { if (!files.length) return; msgs = await api.get("/api/dbc/messages?file=" + encodeURIComponent($("#d-file").value)); draw(); });
  const draw = () => { const q = $("#d-q").value.toLowerCase();
    const list = msgs.filter((x) => !q || x.id_hex.toLowerCase().includes(q) || x.name.toLowerCase().includes(q) || x.signals.some((s) => s.name.toLowerCase().includes(q)));
    $("#d-out").innerHTML = `<p class="muted small">${list.length} of ${msgs.length} messages</p>` + list.slice(0, 150).map((x) => `<details><summary><span class="mono">${x.id_hex}</span> <b>${h(x.name)}</b> <span class="muted small">dlc ${x.dlc} · ${h((x.senders || []).join(","))}</span></summary>
      <table><tr><th>Signal</th><th>Start</th><th>Len</th><th>Order</th><th>Signed</th><th>Factor</th><th>Offset</th><th>Unit</th></tr>${x.signals.map((s) => `<tr><td class="mono">${h(s.name)}</td><td>${s.start}</td><td>${s.length}</td><td>${s.intel ? "Intel" : "Motorola"}</td><td>${s.signed ? "yes" : ""}</td><td>${s.factor}</td><td>${s.offset}</td><td>${h(s.unit)}</td></tr>`).join("")}</table></details>`).join(""); };
  $("#d-file").onchange = load; $("#d-q").oninput = draw;
  $("#d-cmp").onclick = safe(async () => {
    const r = await api.get(`/api/dbc/compare/${$("#d-prof").value}?file=${encodeURIComponent($("#d-file").value)}`);
    const cls = { match: "ok", differs: "warn", missing: "err" };
    $("#d-out").innerHTML = `<h2>Profile vs DBC</h2><table><tr><th>ID</th><th>Message</th><th>Signal</th><th>Status</th></tr>${r.map((x) => `<tr><td class="mono">${x.id}</td><td>${h(x.message)}</td><td class="mono">${h(x.signal)}</td><td><span class="badge ${cls[x.status]}">${x.status}</span></td></tr>`).join("")}</table>`;
  });
  load();
};

// ----------------------------------------------------------- EWS / ISN
PAGES.ews = async (m) => {
  await loadCommon();
  const info = await api.get("/api/ews/info");
  S.ews = S.ews || { read: {}, dump_hex: null, dump_name: null };
  m.innerHTML = `<h1>EWS / ISN Unlock</h1><p class="sub">Handle the BMW EWS4 immobiliser pairing so a standalone ZF 8HP EGS will shift on the bench.</p>
  <div class="banner info"><b>What this does:</b> reads the identity and stored ISN from a module you have on the bench, compares two modules' ISNs so you can tell whether they're paired, and — for a matched pair you own — aligns an EEPROM dump you supply (keeping a backup). It edits a file; your own tool writes it back.
  <br><b>What it won't do</b> (these are the theft-enabling parts): ${info.refusals.map((r) => h(r.replace(/\.$/, ""))).join("; ")}. SecurityAccess here sends a key <i>you</i> supply — it never computes one.</div>

  <div class="steps" id="ews-steps"></div><div class="ews-body"></div>`;
  const steps = [
    { title: "Read & compare ISN", render: ewsRead },
    { title: "Standalone options", render: ewsOptions },
    { title: "Align EEPROM (owned pair)", render: ewsAlign },
    { title: "Backups", render: ewsBackups },
  ];
  S.wizStep.ews = S.wizStep.ews || 0;
  const draw = () => {
    $("#ews-steps", m).innerHTML = steps.map((s, i) => `<button class="${i === S.wizStep.ews ? "active" : ""}" data-i="${i}"><span class="small muted">Step ${i + 1}</span><b>${s.title}</b></button>`).join("");
    $$("#ews-steps button", m).forEach((b) => (b.onclick = () => { S.wizStep.ews = +b.dataset.i; draw(); }));
    const body = $(".ews-body", m); body.innerHTML = "";
    safe(steps[S.wizStep.ews].render)(body, info);
  };
  draw();
};

function ewsRead(b, info) {
  const mods = info.modules, r = S.ews.read;
  b.innerHTML = `<div class="grid2">
    <div class="card"><h2>Read a module on the bench</h2>
      <div class="row"><label class="f">Module<select id="e-mod">${Object.entries(mods).map(([k, v]) => `<option value="${k}">${h(v.name)}</option>`).join("")}</select></label>
      <label class="f">Interface<select id="e-if">${["virtual", "slcan", "gs_usb", "socketcan", "pcan"].map((x) => `<option>${x}</option>`).join("")}</select></label>
      <label class="f">Channel<input id="e-ch" placeholder="can0 / COM5" style="width:130px"></label>
      <label class="f">Bitrate<select id="e-br"><option>500000</option><option>100000</option></select></label></div>
      <div class="row"><label class="f">Request ID (tx)<input id="e-tx" value="0x6F1" style="width:90px"></label>
      <label class="f">Response ID (rx)<input id="e-rx" value="0x612" style="width:90px"></label>
      <label class="f">ISN DID<input id="e-isn" value="${info.default_dids.ISN}" style="width:90px"></label>
      <label class="f">Demo EGS<input type="checkbox" id="e-demo" checked></label></div>
      <div id="e-modnote" class="small muted" style="margin:6px 0"></div>
      <button class="btn primary" id="e-read">Read identity</button>
      <div id="e-out" style="margin-top:12px"></div></div>
    <div class="card"><h2>Compare two ISNs</h2><p class="small muted">Read your DME and EGS (or paste known values). Match = already paired; standalone with the matching DME just works.</p>
      <label class="f">ISN A (e.g. DME)<input id="e-a" placeholder="A1 B2 C3 D4 E5 F6 07" value="${h(r.a || "")}"></label>
      <label class="f">ISN B (e.g. EGS)<input id="e-b" placeholder="…" value="${h(r.b || "")}"></label>
      <div class="row" style="margin-top:8px"><button class="btn" id="e-cmp">Compare</button>
        <button class="btn" id="e-useA">Use last read → A</button><button class="btn" id="e-useB">→ B</button></div>
      <div id="e-cmpout" style="margin-top:10px"></div></div></div>`;
  const noteFor = () => { const mk = $("#e-mod").value; $("#e-modnote").innerHTML = `${mods[mk].verified ? "" : '<span class="badge warn">unverified addressing</span> '}${h(mods[mk].note)}`;
    if (mk !== "custom") { $("#e-tx").value = "0x" + mods[mk].tx.toString(16).toUpperCase(); $("#e-rx").value = "0x" + mods[mk].rx.toString(16).toUpperCase(); } };
  $("#e-mod").onchange = noteFor; noteFor();
  $("#e-if").onchange = () => { $("#e-demo").disabled = $("#e-if").value !== "virtual"; };
  $("#e-read").onclick = safe(async () => {
    $("#e-out").innerHTML = '<span class="muted">Reading…</span>';
    const res = await api.post("/api/ews/read", { interface: $("#e-if").value, channel: $("#e-ch").value,
      bitrate: +$("#e-br").value, tx: $("#e-tx").value, rx: $("#e-rx").value, demo: $("#e-demo").checked,
      dids: { VIN: info.default_dids.VIN, ISN: $("#e-isn").value, HW_number: info.default_dids.HW_number, SW_number: info.default_dids.SW_number } });
    S.ews.read.last = res.isn_hex;
    $("#e-out").innerHTML = `${res.demo ? '<span class="badge warn">DEMO EGS (simulated)</span>' : ""}<table><tr><th>Field</th><th>Value</th><th>Hex</th></tr>${Object.entries(res.fields).map(([k, v]) => `<tr><td>${h(k)}</td><td>${v.error ? `<span style="color:var(--err)">${h(v.error)}</span>` : h(v.ascii)}</td><td class="mono small">${h(v.hex || "")}</td></tr>`).join("")}</table>
      ${res.isn_hex ? `<p class="small">ISN: <span class="mono">${h(res.isn_hex)}</span></p>` : ""}`;
  });
  $("#e-cmp").onclick = safe(async () => { S.ews.read.a = $("#e-a").value; S.ews.read.b = $("#e-b").value;
    const r = await api.post("/api/ews/compare", { a: $("#e-a").value, b: $("#e-b").value });
    const cls = { match: "ok", mismatch: "err", incomplete: "warn" };
    $("#e-cmpout").innerHTML = `<span class="badge ${cls[r.status]}">${r.status}</span> ${r.status === "match" ? "paired — standalone with this DME works untouched." : r.status === "mismatch" ? "not paired — keep the matching DME, align the pair, or EWS-delete (step 2)." : "read or paste both ISNs."}`;
  });
  $("#e-useA").onclick = () => { if (S.ews.read.last) $("#e-a").value = S.ews.read.last; };
  $("#e-useB").onclick = () => { if (S.ews.read.last) $("#e-b").value = S.ews.read.last; };
}

function ewsOptions(b, info) {
  const rc = { low: "ok", medium: "warn", high: "err" };
  b.innerHTML = `<div class="card"><h2>Three legitimate routes</h2>${info.options.map((o) => `<div class="chk" style="display:block"><span class="badge ${rc[o.risk]}">${o.risk} risk</span> <b>${h(o.title)}</b><p class="small" style="margin:4px 0 0">${h(o.text)}</p></div>`).join("")}</div>`;
  b.append(checklist("ews.proc", ["Original EGS flash AND EEPROM backed up (step 4) before any change",
    "Stable 13.5–14 V supply for any module write", "For EWS-delete: tool confirmed to support my exact EGS hardware number",
    "Verified on the bench (gear changes, no immobiliser fault) before fitting to a car"]));
  const mt = document.createElement("div"); mt.className = "card";
  mt.innerHTML = `<h2>EWS-delete tool slot</h2><p class="small muted">This app does not generate an EWS-delete patch. Point it at the tool you own that does (same slots as the BMW tools page).</p><button class="btn" onclick="go('manual')">Edit tool paths</button>`;
  b.append(mt);
}

function ewsAlign(b) {
  b.innerHTML = `<div class="card"><h2>Align an ISN inside an EEPROM dump</h2>
    <div class="banner warn small">For a transmission/engine pair you own. This rewrites the ISN bytes in a dump <b>file</b> so a mismatched owned pair matches; it keeps a backup of the original. It does not touch the module — write the aligned dump back with your own tool, at a stable voltage. Confirm this is the right EEPROM region first.</div>
    <div class="row"><label class="f">EEPROM dump (.bin)<input type="file" id="a-file"></label><span id="a-finfo" class="small muted"></span></div>
    <div class="row"><label class="f">Current ISN in dump<input id="a-old" placeholder="A1 B2 C3 D4 E5 F6 07"></label>
      <label class="f">New ISN to write<input id="a-new" placeholder="same length"></label>
      <button class="btn" id="a-find">Find ISN</button></div>
    <button class="btn primary" id="a-go" disabled>Align & save (keeps backup)</button>
    <div id="a-out" style="margin-top:12px"></div></div>`;
  $("#a-file").onchange = () => { const f = $("#a-file").files[0]; if (!f) return;
    const rd = new FileReader(); rd.onload = () => { S.ews.dump_hex = [...new Uint8Array(rd.result)].map((x) => x.toString(16).padStart(2, "0")).join("");
      S.ews.dump_name = f.name; $("#a-finfo").textContent = `${f.name} · ${f.size} bytes`; $("#a-go").disabled = false; }; rd.readAsArrayBuffer(f); };
  $("#a-find").onclick = safe(async () => {
    if (!S.ews.dump_hex) return toast("Load a dump first", true);
    const old = $("#a-old").value.replace(/[^0-9a-fA-F]/g, "");
    if (!old) return toast("Enter the ISN to find", true);
    const i = S.ews.dump_hex.indexOf(old.toLowerCase());
    $("#a-out").innerHTML = i < 0 ? `<span class="badge err">not found</span> That ISN isn't in this dump.` : `<span class="badge ok">found</span> at byte offset ${i / 2}.`;
  });
  $("#a-go").onclick = safe(async () => {
    const r = await api.post("/api/ews/align", { dump_hex: S.ews.dump_hex, label: S.ews.dump_name || "dump",
      old_isn: $("#a-old").value, new_isn: $("#a-new").value });
    const blob = new Blob([Uint8Array.from(r.aligned_hex.match(/../g).map((x) => parseInt(x, 16)))], { type: "application/octet-stream" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = (S.ews.dump_name || "dump").replace(/\.bin$/, "") + "_isn_aligned.bin"; a.click();
    $("#a-out").innerHTML = `<span class="badge ok">done</span> replaced at offset(s) ${r.offsets.join(", ")}. Backup of the original: <span class="mono small">${h(r.backup.file)}</span>. Aligned copy saved and downloaded.`;
  });
}

async function ewsBackups(b) {
  const list = await api.get("/api/ews/backups");
  b.innerHTML = `<div class="card"><h2>EWS backups</h2>${list.length ? `<table><tr><th>Label</th><th>Time (UTC)</th><th>Size</th><th>SHA-256</th><th>File</th></tr>${list.map((x) => `<tr><td>${h(x.label)}</td><td class="mono small">${h(x.time)}</td><td>${x.size}</td><td class="mono small">${h((x.sha256 || "").slice(0, 16))}…</td><td class="mono small">${h(x.file)}</td></tr>`).join("")}</table>` : `<p class="muted">No backups yet. Reads and aligns that write files land in <span class="mono">backups/ews/</span>.</p>`}<p class="small muted" style="margin-top:8px">Always keep these. A standalone swap gone wrong is recoverable only if you backed up before touching the module.</p></div>`;
}

// ------------------------------------------------------- manual-auth tools
PAGES.manual = async (m) => {
  S.settings = await api.get("/api/settings");
  const mt = S.settings.manual_tools, ex = S.settings.manual_tools_exist;
  const labels = { winkfp: "WinKFP (BMW Standard Tools)", esys: "E-Sys", psdzdata: "PSdZData (E-Sys)", sp_daten: "SP-Daten (WinKFP/INPA)", inpa_ediabas: "INPA / EDIABAS" };
  m.innerHTML = `<h1>Manual-Auth Tool Slots</h1><p class="sub">BMW tools and data that can't be auto-downloaded. Install them yourself and link their locations here.</p>
  <div class="card"><table>${Object.entries(labels).map(([k, l]) => `<tr><td style="width:240px">${l}</td><td><input data-k="${k}" value="${h(mt[k])}" placeholder="C:\\EC-APPS\\..." style="width:100%"></td>
    <td style="width:90px">${mt[k] ? (ex[k] ? '<span class="badge ok">found</span>' : '<span class="badge err">missing</span>') : '<span class="badge">not set</span>'}</td></tr>`).join("")}</table>
    <button class="btn primary" id="mt-save" style="margin-top:10px">Save paths</button></div><br>`;
  m.append(checklist("bmw.tools", ["EDIABAS configured for your interface (STD:OBD for K+DCAN, ENET for F-series)", "K+DCAN cable FTDI latency set to 1 ms and COM port ≤ COM9",
    "ENET: laptop NIC set to DHCP/auto-IP (169.254.x.x) and gateway reachable", "SP-Daten / PSdZData version covers the Alpina EGS calibration", "Stable PSU (≥13.5 V) for flashing"]));
  $("#mt-save").onclick = safe(async () => {
    const v = {}; $$("[data-k]", m).forEach((i) => (v[i.dataset.k] = i.value.trim()));
    await api.post("/api/settings", { manual_tools: v }); toast("Saved"); go("manual");
  });
};

// -------------------------------------------------------------------- boot
(async () => {
  await Promise.all([pollHw(), pollSetup(), loadCommon().catch(() => {})]);
  const start = location.hash.slice(1);
  go(PAGES[start] ? start : "dashboard");
  window.addEventListener("hashchange", () => { const p = location.hash.slice(1); if (PAGES[p] && p !== S.page) go(p); });
})();
