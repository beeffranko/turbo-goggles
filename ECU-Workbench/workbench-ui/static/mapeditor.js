// Built-in map editor (TunerPro-style). Loaded after app.js; reuses $, $$, esc, api, post, store, toast.
(() => {
  const root = $("#mapedit"); if (!root) return;
  const S = { xdf: null, bin: null, idx: [], item: null, sel: null, anchor: null, undo: [], changed: new Set(), kind: "all" };
  const enc = encodeURIComponent;
  const q = (p, o) => p + "?" + Object.entries(o).map(([k, v]) => k + "=" + enc(v)).join("&");

  // ---------- files ----------
  async function loadFiles(selectBin) {
    const j = await api("/api/xdf/files");
    const xs = $("#meXdf"), bs = $("#meBin");
    xs.innerHTML = j.xdfs.map(f => `<option value="${esc(f.path)}">${esc(f.path.split("/").pop())}</option>`).join("");
    bs.innerHTML = j.bins.map(f => `<option value="${esc(f.path)}">${f.workcopy ? "✎ " : ""}${esc(f.path.split("/").pop())}</option>`).join("");
    $("#meCmp").innerHTML = `<option value="">— compare against… —</option>` + j.bins.map(f => `<option value="${esc(f.path)}">${esc(f.path.split("/").pop())}</option>`).join("");
    const sx = store.get("me.xdf"), sb = selectBin || store.get("me.bin");
    if (sx && j.xdfs.some(f => f.path === sx)) xs.value = sx;
    else { const d = j.xdfs.find(f => /MS430069_ENG_512K/.test(f.path)); if (d) xs.value = d.path; }
    if (sb && j.bins.some(f => f.path === sb)) bs.value = sb;
    else { const d = j.bins.find(f => /MS430069_E46_M54B30_US/.test(f.path)); if (d) bs.value = d.path; }
    S.bins = j.bins;
  }
  async function loadIndex() {
    S.xdf = $("#meXdf").value; S.bin = $("#meBin").value;
    store.set("me.xdf", S.xdf); store.set("me.bin", S.bin);
    if (!S.xdf) { $("#meList").innerHTML = `<div class="empty">No XDF files yet — run setup.</div>`; return; }
    const j = await api(q("/api/xdf/index", { xdf: S.xdf }));
    S.idx = j.items; S.changed = new Set();
    const cats = [...new Set(S.idx.map(i => i.cat))].sort();
    $("#meCat").innerHTML = `<option value="">All categories (${S.idx.length})</option>` + cats.map(c => `<option>${esc(c)}</option>`).join("");
    $("#meCat").value = store.get("me.cat", "") && cats.includes(store.get("me.cat")) ? store.get("me.cat") : "";
    renderList();
    const last = store.get("me.item." + S.xdf);
    if (last != null && S.idx[last]) openItem(last);
  }
  function binInfo() { return (S.bins || []).find(b => b.path === S.bin) || {}; }

  // ---------- list ----------
  function renderList() {
    const term = $("#meSearch").value.toLowerCase().trim(), cat = $("#meCat").value;
    const words = term.split(/\s+/).filter(Boolean);
    let hits = S.idx.filter(i => (!cat || i.cat === cat) && (S.kind === "all" || i.kind === S.kind) &&
      (S.kind !== "changed" || S.changed.has(i.i)));
    if (S.kind === "changed") hits = S.idx.filter(i => S.changed.has(i.i));
    if (words.length) hits = hits.filter(i => words.every(w => (i.title + " " + i.desc).toLowerCase().includes(w)));
    $("#meCount").textContent = `${hits.length} item${hits.length === 1 ? "" : "s"}`;
    $("#meList").innerHTML = hits.slice(0, 600).map(i => `<div class="li${S.item && S.item.i === i.i ? " on" : ""}${S.changed.has(i.i) ? " chg" : ""}" data-i="${i.i}">
        <span class="k">${i.kind === "table" ? i.rows + "×" + i.cols : i.kind}</span><div class="t">${esc(i.title)}</div><div class="d">${esc(i.desc || i.cat)}</div></div>`).join("") +
      (hits.length > 600 ? `<div class="empty">…${hits.length - 600} more — refine the search</div>` : "");
  }
  $("#meList").onclick = e => { const li = e.target.closest("[data-i]"); if (li) openItem(+li.dataset.i); };
  $("#meSearch").oninput = renderList;
  $("#meCat").onchange = () => { store.set("me.cat", $("#meCat").value); renderList(); };
  $$(".kinds button", root).forEach(b => b.onclick = () => {
    S.kind = b.dataset.kind; $$(".kinds button", root).forEach(x => x.classList.toggle("on", x === b)); renderList();
  });
  $("#meXdf").onchange = loadIndex;
  $("#meBin").onchange = () => { S.bin = $("#meBin").value; store.set("me.bin", S.bin); S.undo = []; if (S.item) openItem(S.item.i); };

  // ---------- working copy / compare ----------
  $("#meWC").onclick = async () => {
    if (!S.bin) return;
    try { const j = await post("/api/xdf/workcopy", { bin: S.bin }); toast("Working copy: " + j.path.split("/").pop()); await loadFiles(j.path); S.bin = j.path; store.set("me.bin", j.path); S.undo = []; if (S.item) openItem(S.item.i); }
    catch (e) { toast(e.message); }
  };
  $("#meCmpGo").onclick = async () => {
    const b = $("#meCmp").value; if (!b) return toast("Pick a bin to compare against");
    try {
      const j = await api(q("/api/xdf/compare", { xdf: S.xdf, a: b, b: S.bin }));
      S.changed = new Set(j.items.map(i => i.i));
      S.kind = "changed"; $$(".kinds button", root).forEach(x => x.classList.toggle("on", x.dataset.kind === "changed"));
      renderList(); toast(`${j.items.length} maps differ (${j.diff_bytes} bytes total)`);
    } catch (e) { toast(e.message); }
  };

  // ---------- item view ----------
  const fmt = (v, d) => v == null ? "—" : (typeof v === "number" ? v.toFixed(Math.max(0, Math.min(6, d ?? 2))) : String(v));
  function heat(v, lo, hi) {
    if (v == null || hi === lo) return "hsl(210 15% 70%)";
    const t = (v - lo) / (hi - lo); // blue → green → red
    return `hsl(${(1 - t) * 230} 70% ${62 + 10 * Math.sin(t * Math.PI)}%)`;
  }
  async function openItem(i) {
    S.sel = null; S.anchor = null;
    store.set("me.item." + S.xdf, i);
    let d;
    try { d = await api(q("/api/xdf/item", { xdf: S.xdf, bin: S.bin, i })); }
    catch (e) { $("#meMain").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    S.item = d; renderList(); renderItem();
  }
  function editable() { return S.item && binInfo().workcopy && !S.item.eq_error && S.item.addr != null; }
  function renderItem() {
    const d = S.item, m = $("#meMain");
    const vals = d.values.flat().filter(v => typeof v === "number");
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const isChg = (r, c) => d.orig_raw && d.orig_raw[r] && d.orig_raw[r][c] !== d.raw[r][c];
    const wc = binInfo().workcopy;
    let h = `<div class="mehead"><h2>${esc(d.title)}</h2><div class="muted">${esc(d.desc || "")}</div>
      <div class="meta"><span>${esc(d.cat)}</span><span>${d.kind} ${d.rows}×${d.cols}</span>
      ${d.units ? `<span>units <b>${esc(d.units)}</b></span>` : ""}
      ${d.addr != null ? `<span>addr <code>0x${d.addr.toString(16).toUpperCase()}</code></span>` : ""}
      ${d.bits ? `<span>${d.bits}-bit ${d.signed ? "signed" : "unsigned"}</span>` : ""}
      ${d.eq ? `<span>eq <code>${esc(d.eq)}</code></span>` : ""}
      ${vals.length ? `<span>range ${fmt(lo, d.dec)} … ${fmt(hi, d.dec)}</span>` : ""}</div></div>`;
    if (!wc) h += `<div class="ro">🔒 Read-only: this is a source bin. Edits go to a working copy in backups/. <button class="btn" id="meWC2">✎ Make working copy</button></div>`;
    if (d.eq_error) h += `<div class="ro">⚠ ${esc(d.eq_error)} — showing raw values; this item can't be edited by value.</div>`;
    if (wc) h += S.bin.startsWith("ME7.5/")
      ? `<div class="ro">⚠ Checksums are not updated as you edit. Fix them before flashing. <button class="btn warn" id="meSum">Fix checksums (ME7Sum)</button></div>`
      : `<div class="ro">⚠ This editor does not recalculate MS43 checksums (cal CRC16 at 0x73FE0 + monitor sums). Don't flash an edited bin until a tool has corrected and verified them.</div>`;
    if (d.kind === "flag") {
      h += `<div class="flagbox"><label><input type="checkbox" id="meFlag" ${d.values[0][0] ? "checked" : ""} ${editable() ? "" : "disabled"}> enabled</label><span class="muted">raw 0x${(d.raw[0][0] >>> 0).toString(16)}</span></div>`;
    } else {
      if (editable()) h += `<div class="tools"><span class="muted">Selection:</span>
          <input id="meOpVal" type="number" step="any" placeholder="value">
          <button class="btn ghost" data-op="set" title="Set to value">=</button>
          <button class="btn ghost" data-op="add" title="Add value">+</button>
          <button class="btn ghost" data-op="mul" title="Scale by percent (e.g. 5 = +5%)">×%</button>
          <button class="btn ghost" data-op="interp" title="Interpolate between the selection's corners">⇢ interp</button>
          <button class="btn ghost" data-op="revert" title="Revert selection to original">↺ revert</button>
          <button class="btn ghost" id="meUndo" ${S.undo.length ? "" : "disabled"}>Undo (${S.undo.length})</button>
          <span class="muted">Double-click or type to edit · Enter commit · arrows move · Shift-drag select · Ctrl+Z</span></div>`;
      h += `<div class="gridwrap"><table class="mg"><thead><tr><th class="corner">${esc(d.y_units || "")}${d.x_units ? " \\ " + esc(d.x_units) : ""}</th>`;
      for (let c = 0; c < d.cols; c++) h += `<th>${d.x ? fmt(d.x[c], d.x_dec) : c}</th>`;
      h += `</tr></thead><tbody>`;
      for (let r = 0; r < d.rows; r++) {
        h += `<tr><th class="yh">${d.y ? fmt(d.y[r], d.y_dec) : r}</th>`;
        for (let c = 0; c < d.cols; c++) {
          const v = d.values[r][c];
          h += `<td data-r="${r}" data-c="${c}" class="${typeof v !== "number" ? "na" : ""}${isChg(r, c) ? " chg" : ""}" style="background:${heat(v, lo, hi)}" title="raw ${d.raw[r][c]}${isChg(r, c) ? " (orig " + d.orig_raw[r][c] + ")" : ""}">${fmt(v, d.dec)}</td>`;
        }
        h += `</tr>`;
      }
      h += `</tbody></table></div>`;
      if (d.rows * d.cols > 1) h += chart(d);
    }
    m.innerHTML = h;
    $("#meWC2") && ($("#meWC2").onclick = () => $("#meWC").click());
    $("#meSum") && ($("#meSum").onclick = async () => {
      try {
        const j = await post("/api/me7sum", { file: S.bin, fix: true });
        if (j.output) { toast("Corrected copy: " + j.output.split("/").pop()); await loadFiles(j.output); S.bin = j.output; store.set("me.bin", j.output); openItem(S.item.i); }
        else toast(j.returncode === 0 ? "No checksum errors found" : "ME7Sum reported uncorrectable errors — see ME7.5 Tools tab");
      } catch (e) { toast(e.message); }
    });
    $("#meUndo") && ($("#meUndo").onclick = undo);
    $$("[data-op]", m).forEach(b => b.onclick = () => applyOp(b.dataset.op));
    $("#meFlag") && ($("#meFlag").onchange = e => commit([{ r: 0, c: 0, value: e.target.checked ? 1 : 0 }]));
    paintSel();
  }
  function chart(d) {
    const W = 760, H = 240, P = 34, vals = d.values.flat().filter(v => typeof v === "number");
    if (!vals.length) return "";
    const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
    const series = d.cols > 1 ? d.values : [d.values.map(r => r[0])];
    const n = series[0].length, xs = i => P + (W - 2 * P) * (n === 1 ? 0.5 : i / (n - 1)), ys = v => H - P + 4 - (H - 2 * P) * ((v - lo) / span);
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">`;
    s += `<text x="4" y="${P}">${fmt(hi, d.dec)}</text><text x="4" y="${H - P + 4}">${fmt(lo, d.dec)}</text>`;
    series.forEach((row, ri) => {
      const col = `hsl(${(1 - ri / Math.max(1, series.length - 1)) * 230} 70% 60%)`;
      s += `<polyline fill="none" stroke="${col}" stroke-width="1.6" points="${row.map((v, i) => typeof v === "number" ? xs(i) + "," + ys(v) : "").join(" ")}"/>`;
    });
    const axis = d.cols > 1 ? d.x : d.y;
    if (axis) s += `<text x="${P}" y="${H - 6}">${fmt(axis[0], d.cols > 1 ? d.x_dec : d.y_dec)}</text><text x="${W - P - 30}" y="${H - 6}">${fmt(axis[n - 1], d.cols > 1 ? d.x_dec : d.y_dec)}</text>`;
    return s + `</svg><div class="muted">${d.cols > 1 ? `one line per row (${esc(d.y_units || "y")}), blue = first row` : ""}</div>`;
  }

  // ---------- selection ----------
  const cellsIn = s => { const out = []; if (!s) return out; for (let r = s.r0; r <= s.r1; r++) for (let c = s.c0; c <= s.c1; c++) out.push([r, c]); return out; };
  function setSel(a, b) { S.sel = { r0: Math.min(a[0], b[0]), r1: Math.max(a[0], b[0]), c0: Math.min(a[1], b[1]), c1: Math.max(a[1], b[1]) }; paintSel(); }
  function paintSel() { $$("table.mg td.sel", root).forEach(t => t.classList.remove("sel")); cellsIn(S.sel).forEach(([r, c]) => { const t = $(`table.mg td[data-r="${r}"][data-c="${c}"]`, root); t && t.classList.add("sel"); }); }
  let dragging = false;
  root.addEventListener("mousedown", e => {
    const td = e.target.closest("table.mg td"); if (!td || td.querySelector("input")) return;
    const p = [+td.dataset.r, +td.dataset.c];
    if (e.shiftKey && S.anchor) setSel(S.anchor, p); else { S.anchor = p; setSel(p, p); }
    dragging = true; e.preventDefault(); root.focus();
  });
  root.addEventListener("mouseover", e => { if (!dragging) return; const td = e.target.closest("table.mg td"); if (td) setSel(S.anchor, [+td.dataset.r, +td.dataset.c]); });
  document.addEventListener("mouseup", () => dragging = false);
  root.addEventListener("dblclick", e => { const td = e.target.closest("table.mg td"); if (td) startEdit(+td.dataset.r, +td.dataset.c); });
  root.tabIndex = 0;
  root.addEventListener("keydown", e => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); return; }
    if (!S.sel || !S.item) return;
    const mv = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
    if (mv) {
      e.preventDefault();
      const r = Math.max(0, Math.min(S.item.rows - 1, S.anchor[0] + mv[0])), c = Math.max(0, Math.min(S.item.cols - 1, S.anchor[1] + mv[1]));
      if (e.shiftKey) setSel(S.anchor, [r, c]); else { S.anchor = [r, c]; setSel(S.anchor, S.anchor); }
      return;
    }
    if (e.key === "Enter" || e.key === "F2") { e.preventDefault(); startEdit(S.anchor[0], S.anchor[1]); return; }
    if (/^[-0-9.]$/.test(e.key)) { startEdit(S.anchor[0], S.anchor[1], e.key); e.preventDefault(); }
  });
  function startEdit(r, c, seed) {
    if (!editable()) return toast(binInfo().workcopy ? "This item can't be edited" : "Make a working copy to edit");
    const td = $(`table.mg td[data-r="${r}"][data-c="${c}"]`, root); if (!td) return;
    const selCells = cellsIn(S.sel);
    const multi = selCells.length > 1 && selCells.some(([a, b]) => a === r && b === c);
    td.innerHTML = `<input type="text" value="${seed != null ? seed : fmt(S.item.values[r][c], S.item.dec)}">`;
    const inp = $("input", td); inp.focus(); seed == null ? inp.select() : inp.setSelectionRange(1, 1);
    let done = false;
    const finish = ok => {
      if (done) return; done = true;
      const v = parseFloat(inp.value);
      if (ok && isFinite(v)) commit((multi ? selCells : [[r, c]]).map(([a, b]) => ({ r: a, c: b, value: v })));
      else renderItem();
      root.focus();
    };
    inp.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); finish(true); } else if (e.key === "Escape") finish(false); e.stopPropagation(); };
    inp.onblur = () => finish(true);
  }

  // ---------- edits ----------
  async function commit(cells) {
    if (!cells.length) return;
    try {
      const j = await post("/api/xdf/edit", { xdf: S.xdf, bin: S.bin, i: S.item.i, cells });
      if (j.changes.length) { S.undo.push({ i: S.item.i, cells: j.changes.map(ch => ({ r: ch.r, c: ch.c, raw: ch.old })) }); S.changed.add(S.item.i); }
      const keep = S.sel, anc = S.anchor;
      await openItem(S.item.i); S.sel = keep; S.anchor = anc; paintSel();
      if (!j.changes.length) toast("No change (value already at the nearest representable step)");
    } catch (e) { toast(e.message); }
  }
  async function undo() {
    const u = S.undo.pop(); if (!u) return toast("Nothing to undo");
    try { await post("/api/xdf/edit", { xdf: S.xdf, bin: S.bin, i: u.i, cells: u.cells }); await openItem(u.i); toast("Undone"); }
    catch (e) { toast(e.message); }
  }
  function applyOp(op) {
    const d = S.item, sel = cellsIn(S.sel);
    if (!sel.length) return toast("Select cells first");
    const x = parseFloat($("#meOpVal").value);
    let cells;
    if (op === "revert") {
      if (!d.orig_raw) return toast("No original to revert to");
      return commit(sel.map(([r, c]) => ({ r, c, raw: d.orig_raw[r][c] })));
    }
    if (op === "interp") {
      const { r0, r1, c0, c1 } = S.sel, v = (r, c) => d.values[r][c];
      const a = v(r0, c0), b = v(r0, c1), c_ = v(r1, c0), e = v(r1, c1);
      cells = sel.map(([r, c]) => {
        const tr = r1 === r0 ? 0 : (r - r0) / (r1 - r0), tc = c1 === c0 ? 0 : (c - c0) / (c1 - c0);
        return { r, c, value: (a * (1 - tc) + b * tc) * (1 - tr) + (c_ * (1 - tc) + e * tc) * tr };
      });
      return commit(cells);
    }
    if (!isFinite(x)) return toast("Enter a value first");
    cells = sel.map(([r, c]) => ({ r, c, value: op === "set" ? x : op === "add" ? d.values[r][c] + x : d.values[r][c] * (1 + x / 100) }));
    commit(cells);
  }


  // Open a specific item from elsewhere (Profiles tab "Map" buttons)
  window.meOpen = async (xdf, bin, i) => {
    $('#tabs button[data-tab="mapedit"]').click();
    await loadFiles(bin);
    $("#meXdf").value = xdf; $("#meBin").value = bin;
    if (S.xdf !== xdf || !S.idx.length) await loadIndex();
    S.bin = bin; store.set("me.bin", bin); S.undo = [];
    $("#meSearch").value = ""; S.kind = "all"; renderList();
    openItem(i);
  };
  // ---------- boot ----------
  loadFiles().then(loadIndex).catch(e => { $("#meList").innerHTML = `<div class="empty">${esc(e.message)}</div>`; });
  $('#tabs button[data-tab="mapedit"]')?.addEventListener("click", () => { if (!S.idx.length) loadFiles().then(loadIndex); });
})();
