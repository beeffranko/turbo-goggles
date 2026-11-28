// Flash tab: ME7.5 boot-mode read/write/verify (HaniCore me7boot + C167BootTool) and
// MS43 flash-file preparation for MS4X Flasher. Gates are enforced server-side too.
(() => {
  const root = $("#flash"); if (!root) return;
  let ST = null;

  async function ports() {
    let ps = [];
    try { ps = (await api("/api/ports")).ports || []; } catch {}
    const sel = $("#flPort"), v = sel.value;
    sel.innerHTML = ps.length ? ps.map(p => `<option value="${esc(p.device)}">${esc(p.device)}${p.family === "ftdi" ? " (FTDI)" : p.family === "clone" ? " (clone!)" : ""}</option>`).join("")
      : `<option value="">— no serial ports found —</option>`;
    if ([...sel.options].some(o => o.value === v)) sel.value = v;
  }
  async function bins() {
    const f = await api("/api/xdf/files");
    const me7 = f.bins.filter(b => b.path.startsWith("ME7.5/") && (b.size === 1048576 || b.size === 524288));
    const ms43 = f.bins.filter(b => b.path.startsWith("MS43/") && b.size === 524288);
    const opt = b => `<option value="${esc(b.path)}">${b.workcopy ? "✎ " : ""}${esc(b.path.replace(/^(ME7\.5|MS43)\//, ""))}</option>`;
    const k1 = $("#flMe7Img").value, k2 = $("#flMsImg").value;
    $("#flMe7Img").innerHTML = me7.length ? me7.map(opt).join("") : `<option value="">— no 1 MiB ME7 images yet —</option>`;
    $("#flMsImg").innerHTML = ms43.map(opt).join("");
    if (k1) $("#flMe7Img").value = k1; if (k2) $("#flMsImg").value = k2;
    else { const w = ms43.find(b => b.workcopy); if (w) $("#flMsImg").value = w.path; }
    window.csWidget($("#flMe7Cs"), $("#flMe7Img").value);
    window.csWidget($("#flMsCs"), $("#flMsImg").value);
  }
  async function status() {
    ST = await api("/api/flash/status");
    const m = ST.me7, ok = (b, t) => `<span class="tag ${b ? "ok" : "bad"}">${b ? "✓" : "✗"} ${t}</span>`;
    $("#flMe7Tools").innerHTML = ok(m.wrapper, "HaniCore me7boot") + " " + ok(m.tool, "C167BootTool") + " " + ok(m.me7sum, "ME7Sum") +
      (m.wrapper && m.tool ? "" : ` <span class="muted">Run ⚙ setup to install missing tools.</span>`);
    $("#flMe7Reads").innerHTML = m.reads.length ? m.reads.map(r => `<li><code>${esc(r.path)}</code> · sha ${esc(r.sha256)}…</li>`).join("")
      : `<li class="bad">No full ECU read yet. Writing is locked until you have one.</li>`;
    $("#flMsBak").innerHTML = ST.ms43.backups.length ? ST.ms43.backups.map((b, i) => `<label class="row"><input type="radio" name="msbak" value="${esc(b.path)}" ${i === 0 ? "checked" : ""}>
        <code>${esc(b.path)}</code> <span class="tag">${esc(b.osid)}</span> ${b.checksums_ok ? '<span class="tag ok">checksums ✓</span>' : '<span class="tag warn">checksums ✗</span>'}</label>`).join("")
      : `<div class="bad">No MS43 ECU read found in MS43/backups. Read the DME with MS4X Flasher and save the file there.</div>`;
  }

  // ---------- ME7 streaming ----------
  async function me7(op) {
    const body = { op, port: $("#flPort").value, baud: +$("#flBaud").value, bin: $("#flMe7Img").value, confirm: $("#flMe7Confirm").value };
    const con = $("#flMe7Con"); con.textContent = "";
    $$("#flash [data-me7]").forEach(b => b.disabled = true);
    try {
      await streamNDJSON("/api/flash/me7", body, e => {
        if (e.line != null) con.textContent += e.line + "\n";
        if (e.done) {
          con.textContent += `\n[exit ${e.rc}]` + (e.saved ? `\n✓ Saved ECU read: ${e.saved}\n  sha256 ${e.sha256}\n  Copy this file somewhere safe (USB stick / cloud) before writing anything.` : "") + "\n";
          toast(e.rc === 0 ? `${op} finished` : `${op} failed (exit ${e.rc})`);
        }
        con.scrollTop = con.scrollHeight;
      });
    } catch (err) { con.textContent += "\n✗ " + err.message + "\n"; toast(err.message.split("\n")[0]); }
    $$("#flash [data-me7]").forEach(b => b.disabled = false);
    $("#flMe7Confirm").value = "";
    status(); bins();
  }
  $$("#flash [data-me7]").forEach(b => b.onclick = () => me7(b.dataset.me7));
  $("#flMe7Img").onchange = () => window.csWidget($("#flMe7Cs"), $("#flMe7Img").value);

  // ---------- MS43 ----------
  $("#flMsImg").onchange = () => window.csWidget($("#flMsCs"), $("#flMsImg").value);
  $("#flMsPrep").onclick = async () => {
    const backup = $('input[name="msbak"]:checked')?.value;
    try {
      const j = await post("/api/flash/ms43/prepare", { bin: $("#flMsImg").value, backup: backup || "", confirm: $("#flMsConfirm").value });
      $("#flMsOut").innerHTML = `<div class="cs ok">✓ Flash-ready file: <code>${esc(j.ready)}</code></div>
        <div class="muted">sha256 ${esc(j.sha256)}</div>${j.warnings.map(w => `<div class="cs">⚠ ${esc(w)}</div>`).join("")}
        <ol class="muted"><li>Open MS4X Flasher, connect to the DME (K+DCAN in K-line mode, ignition on).</li>
        <li>Choose <b>Write</b>, then <b>Full</b> if the software ID changes (e.g. 430069 → 43X001), otherwise Calibration only.</li>
        <li>Pick the flash-ready file above. Keep the supply at 12–13.8 V and don't touch the cable until it says done.</li>
        <li>Then read the DME back and compare it with this file.</li></ol>`;
      status();
    } catch (e) { $("#flMsOut").innerHTML = `<div class="cs bad">✗ ${esc(e.message)}</div>`; }
    $("#flMsConfirm").value = "";
  };
  $$("#flash [data-launch]").forEach(b => b.onclick = async () => {
    try { await post("/api/launch", { tool: b.dataset.launch }); toast("Launched"); } catch (e) { toast(e.message); }
  });
  $$("#flash [data-open]").forEach(b => b.onclick = () => openFolder(b.dataset.open));
  $("#flRefresh").onclick = () => { ports(); status(); bins(); };

  $('#tabs button[data-tab="flash"]')?.addEventListener("click", () => { ports(); status(); bins(); });
  ports(); status(); bins();
})();
