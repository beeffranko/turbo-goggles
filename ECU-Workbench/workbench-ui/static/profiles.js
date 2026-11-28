// Tune Profiles tab: parts profile → calculated edits → preview → apply to a working copy.
(() => {
  const root = $("#profiles"); if (!root) return;
  let LIB = null, PROFS = [], PLAN = null;
  const enc = encodeURIComponent;

  const BLANK = {
    name: "", ecu: "ms43x", notes: "",
    engine: { preset: "m54b30", displacement_cc: 2978.5, cylinders: 6 },
    injectors: { preset: "m54b30_stock", flow_cc_min: 272, rated_bar: 3.5, deadtime: "" },
    fuel: { preset: "ron98", pressure_bar: 3.5, flex: false, density_kg_dm3: 0.72, stoich_afr: 14.7 },
    load: { source: "maf", map_sensor: { v1: "", kpa1: "", v2: "", kpa2: "" } },
    boost: { mode: "off", overboost_kpa: "", targets_kpa: "" },
    limits: { limiter: "fuel", launch: "off", launch_rpm: "", transmission: "mt", rev_soft_rpm: "", rev_hard_rpm: "" },
    gearbox: { type: "", ratios: "", final_drive: "", shared_with_tcu: true },
    source: { origin: "local" },
  };
  let P = structuredClone(BLANK);

  // ---------- form ----------
  const F = [
    ["Engine", [
      ["engine.preset", "Preset", "select:engines"],
      ["engine.displacement_cc", "Displacement (cc)", "number"],
      ["engine.cylinders", "Cylinders", "number"],
    ]],
    ["Injectors", [
      ["injectors.preset", "Preset", "select:injectors"],
      ["injectors.flow_cc_min", "Flow (cc/min)", "number"],
      ["injectors.rated_bar", "…rated at (bar)", "number"],
      ["injectors.deadtime", "Dead time V:ms (data sheet)", "text"],
    ]],
    ["Fuel", [
      ["fuel.preset", "Fuel", "select:fuels"],
      ["fuel.pressure_bar", "Rail pressure you run (bar)", "number"],
      ["fuel.flex", "Flex-fuel sensor fitted", "check"],
      ["fuel.density_kg_dm3", "Density (kg/dm³)", "number"],
      ["fuel.stoich_afr", "Stoich AFR", "number"],
    ]],
    ["Load sensing", [
      ["load.source", "Load input", "select:load"],
      ["load.map_sensor.v1", "MAP sensor V1 (V)", "number", "map"],
      ["load.map_sensor.kpa1", "kPa at V1", "number", "map"],
      ["load.map_sensor.v2", "MAP sensor V2 (V)", "number", "map"],
      ["load.map_sensor.kpa2", "kPa at V2", "number", "map"],
    ]],
    ["Boost", [
      ["boost.mode", "Boost control", "select:boost"],
      ["boost.targets_kpa", "Target kPa abs per gear (1 or 6 values)", "text"],
      ["boost.overboost_kpa", "Overboost cut (kPa abs)", "number"],
    ]],
    ["Limits & features", [
      ["limits.limiter", "Rev limiter", "select:limiter"],
      ["limits.launch", "Launch control", "select:launch"],
      ["limits.launch_rpm", "Launch rpm", "number"],
      ["limits.transmission", "Transmission", "select:trans"],
      ["limits.rev_soft_rpm", "Soft rev limit (rpm)", "number"],
      ["limits.rev_hard_rpm", "Hard rev limit (rpm)", "number"],
    ]],
    ["Gearbox (shared with TCU Workbench)", [
      ["gearbox.type", "Gearbox", "text"],
      ["gearbox.ratios", "Gear ratios (comma separated)", "text"],
      ["gearbox.final_drive", "Final drive", "number"],
    ]],
  ];
  const OPTS = {
    load: [["maf", "MAF"], ["map", "MAP (speed density)"], ["alpha_n", "Alpha-N (TPS)"]],
    boost: [["off", "Off (N/A)"], ["fixed", "Fixed duty cycle"], ["closed_loop", "Closed loop"]],
    limiter: [["fuel", "Fuel cut"], ["ignition", "Ignition cut"]],
    trans: [["mt", "Manual"], ["at", "Automatic"]],
    launch: [["off", "Off"], ["clutch", "Clutch pressed"], ["clutch_cruise", "Cruise LED + clutch"]],
    ecu: [["ms43x", "MS43X001 (MS43 standalone)"], ["me7", "ME7.x (KRKTE)"]],
  };
  const get = (o, path) => path.split(".").reduce((a, k) => (a == null ? a : a[k]), o);
  const set = (o, path, v) => { const ks = path.split("."); let a = o; ks.slice(0, -1).forEach(k => a = a[k] ??= {}); a[ks.at(-1)] = v; };

  function renderForm() {
    $("#pfName").value = P.name || "";
    $("#pfEcu").innerHTML = OPTS.ecu.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
    $("#pfEcu").value = P.ecu;
    $("#pfNotes").value = P.notes || "";
    $("#pfForm").innerHTML = F.map(([title, fields]) => `<fieldset><legend>${esc(title)}</legend>${fields.map(([path, label, type, only]) => {
      if (only === "map" && get(P, "load.source") !== "map") return "";
      const v = get(P, path) ?? "";
      if (type === "check") return `<label class="pf"><span>${esc(label)}</span><input type="checkbox" data-p="${path}" ${v ? "checked" : ""}></label>`;
      if (type.startsWith("select:")) {
        const k = type.slice(7);
        const opts = OPTS[k] ? OPTS[k] : [["", "— custom —"], ...(LIB[k] || []).map(x => [x.id, x.name])];
        return `<label class="pf"><span>${esc(label)}</span><select data-p="${path}">${opts.map(([ov, ol]) => `<option value="${esc(ov)}" ${String(v) === ov ? "selected" : ""}>${esc(ol)}</option>`).join("")}</select></label>`;
      }
      return `<label class="pf"><span>${esc(label)}</span><input type="${type}" step="any" data-p="${path}" value="${esc(v)}"></label>`;
    }).join("")}</fieldset>`).join("");
    const src = (k, id) => (LIB[k] || []).find(x => x.id === id);
    const notes = [["engines", P.engine.preset], ["injectors", P.injectors.preset], ["fuels", P.fuel.preset]].map(([k, id]) => src(k, id)).filter(Boolean);
    $("#pfSources").innerHTML = notes.length ? "Sources: " + notes.map(n => `<b>${esc(n.name)}</b> (${esc(n.source)})`).join(" · ") : "";
    $("#pfMapNote").hidden = get(P, "load.source") !== "map";
  }
  $("#pfForm").addEventListener("change", e => {
    const el = e.target, path = el.dataset.p; if (!path) return;
    let v = el.type === "checkbox" ? el.checked : el.value;
    if (el.type === "number" && v !== "") v = +v;
    set(P, path, v);
    // presets copy their values in
    const preset = { "engine.preset": ["engines", "engine", ["displacement_cc", "cylinders"]], "injectors.preset": ["injectors", "injectors", ["flow_cc_min", "rated_bar"]], "fuel.preset": ["fuels", "fuel", ["density_kg_dm3", "stoich_afr"]] }[path];
    if (preset && v) { const it = LIB[preset[0]].find(x => x.id === v); if (it) preset[2].forEach(k => P[preset[1]][k] = it[k]); }
    if (["engine.displacement_cc", "engine.cylinders"].includes(path)) P.engine.preset = "";
    if (["injectors.flow_cc_min", "injectors.rated_bar"].includes(path)) P.injectors.preset = "";
    if (["fuel.density_kg_dm3", "fuel.stoich_afr"].includes(path)) P.fuel.preset = "";
    renderForm(); invalidate();
  });
  $("#pfName").oninput = e => P.name = e.target.value;
  $("#pfNotes").oninput = e => P.notes = e.target.value;
  $("#pfEcu").onchange = e => { P.ecu = e.target.value; autoPickXdf(); invalidate(); };
  function invalidate() { PLAN = null; $("#pfPlan").innerHTML = `<div class="muted">Change detected — press <b>Preview changes</b>.</div>`; $("#pfApply").disabled = true; }

  // ---------- profiles list ----------
  async function loadProfiles() {
    PROFS = await api("/api/profiles");
    $("#pfList").innerHTML = PROFS.length ? PROFS.map((p, i) => `<div class="li" data-pi="${i}"><div class="t">${esc(p.name)}</div><div class="d">${esc(p.ecu || "")} · ${esc(p.file)}</div></div>`).join("") : `<div class="empty">No saved profiles yet.</div>`;
  }
  $("#pfList").onclick = e => { const li = e.target.closest("[data-pi]"); if (!li) return; P = Object.assign(structuredClone(BLANK), structuredClone(PROFS[+li.dataset.pi].profile)); renderForm(); autoPickXdf(); invalidate(); };
  $("#pfNew").onclick = () => { P = structuredClone(BLANK); renderForm(); invalidate(); };
  $("#pfSave").onclick = async () => { try { const j = await post("/api/profiles", { profile: P }); toast("Saved " + j.file); loadProfiles(); } catch (e) { toast(e.message); } };
  $("#pfExport").onclick = () => {
    const blob = new Blob([JSON.stringify({ ...P, schema: "workbench.profile/1" }, null, 2)], { type: "application/json" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = (P.name || "profile").replace(/[^\w.-]+/g, "_") + ".json"; a.click(); URL.revokeObjectURL(a.href);
  };
  $("#pfImport").onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try {
      const j = JSON.parse(await f.text());
      if (j.schema && j.schema !== "workbench.profile/1") throw new Error("unknown profile schema " + j.schema);
      P = Object.assign(structuredClone(BLANK), j);
      P.source = { origin: "imported", file: f.name, imported_at: new Date().toISOString(), ...(j.source || {}) };
      renderForm(); invalidate(); toast("Imported. Review every value before applying");
    } catch (err) { toast("Import failed: " + err.message); }
    e.target.value = "";
  };

  // ---------- target ----------
  let FILES = { xdfs: [], bins: [] };
  async function loadTargets(selectBin) {
    FILES = await api("/api/xdf/files");
    $("#pfXdf").innerHTML = FILES.xdfs.map(f => `<option value="${esc(f.path)}">${esc(f.path.split("/").pop())}</option>`).join("");
    $("#pfBin").innerHTML = FILES.bins.map(f => `<option value="${esc(f.path)}">${f.workcopy ? "✎ " : ""}${esc(f.path.split("/").pop())}</option>`).join("");
    autoPickXdf(selectBin);
  }
  function autoPickXdf(selectBin) {
    if (P.ecu === "ms43x") {
      const x = FILES.xdfs.find(f => /MS43X001_512K/.test(f.path)); if (x) $("#pfXdf").value = x.path;
      const b = selectBin || FILES.bins.find(f => f.workcopy && /MS43X001/.test(f.path))?.path || FILES.bins.find(f => /MS43X001_E46_M54B30_US/.test(f.path))?.path;
      if (b) $("#pfBin").value = b;
    } else if (selectBin) $("#pfBin").value = selectBin;
    targetNote();
  }
  function targetNote() {
    const b = FILES.bins.find(f => f.path === $("#pfBin").value);
    $("#pfTargetNote").innerHTML = b?.workcopy ? `✎ Working copy: changes will be written here.` : `🔒 Source bin: preview only. <button class="btn ghost" id="pfWC">Make working copy</button>`;
    $("#pfWC") && ($("#pfWC").onclick = async () => { try { const j = await post("/api/xdf/workcopy", { bin: $("#pfBin").value }); toast("Working copy created"); await loadTargets(j.path); invalidate(); } catch (e) { toast(e.message); } });
  }
  $("#pfXdf").onchange = invalidate; $("#pfBin").onchange = () => { targetNote(); invalidate(); };

  // ---------- plan / apply ----------
  const fmtv = (v, d = 3) => typeof v === "number" ? (Math.abs(v) >= 100 ? v.toFixed(1) : +v.toFixed(d) + "") : esc(v ?? "—");
  $("#pfPreview").onclick = async () => {
    try {
      PLAN = await post("/api/profiles/plan", { profile: P, xdf: $("#pfXdf").value, bin: $("#pfBin").value });
      const n = PLAN.edits.filter(e => e.changes).length;
      $("#pfPlan").innerHTML = `<div class="muted">${esc(PLAN.recipe)} · <b>${n}</b> item${n === 1 ? "" : "s"} will change</div>
        <table class="tbl"><thead><tr><th>Item</th><th>Current</th><th>New</th><th>How it was calculated</th><th></th></tr></thead><tbody>${PLAN.edits.map(e => `
        <tr class="${e.changes ? "chgrow" : ""}"><td><code>${esc(e.title || e.item)}</code>${e.found ? "" : ` <span class="tag warn">${esc(e.note || "missing")}</span>`}</td>
        <td>${fmtv(e.current)} ${esc(e.units || "")}</td><td>${e.found ? `<b>${fmtv(e.stored ?? e.new)}</b> ${esc(e.units || "")}` : "—"}${e.stored != null && typeof e.new === "number" && Math.abs(e.stored - e.new) > 1e-4 * Math.max(1, Math.abs(e.new)) ? `<div class="muted">asked ${fmtv(e.new)}, stored at map resolution</div>` : ""}</td>
        <td class="muted">${esc(e.why)}</td><td>${e.found ? `<button class="btn ghost" data-open="${e.i}">Map</button>` : ""}</td></tr>`).join("")}</tbody></table>`;
      const wc = FILES.bins.find(f => f.path === $("#pfBin").value)?.workcopy;
      $("#pfApply").disabled = !wc || !n;
      window.csWidget($("#pfCs"), $("#pfBin").value);
      $("#pfApply").title = wc ? "" : "Make a working copy first";
    } catch (e) { $("#pfPlan").innerHTML = `<div class="ro">⚠ ${esc(e.message)}</div>`; }
  };
  $("#pfPlan").onclick = e => { const b = e.target.closest("[data-open]"); if (b && window.meOpen) window.meOpen($("#pfXdf").value, $("#pfBin").value, +b.dataset.open); };
  $("#pfApply").onclick = async () => {
    if (!confirm("Write these changes into the working copy?")) return;
    try {
      const j = await post("/api/profiles/apply", { profile: P, xdf: $("#pfXdf").value, bin: $("#pfBin").value });
      toast(`Applied ${j.applied.length} items${j.checksums ? " · " + j.checksums : ""}`);
      $("#pfPreview").click();
    } catch (e) { toast(e.message); }
  };

  // ---------- boot ----------
  (async () => {
    try { LIB = await api("/api/profiles/library"); } catch (e) { $("#pfForm").textContent = e.message; return; }
    renderForm(); await loadProfiles(); await loadTargets(); invalidate();
  })();
  $('#tabs button[data-tab="profiles"]')?.addEventListener("click", () => { loadTargets($("#pfBin").value); });
})();
