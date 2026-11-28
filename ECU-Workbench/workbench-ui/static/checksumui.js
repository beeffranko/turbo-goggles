// Shared checksum status widget: csWidget(el, binPath, {onFixed}) → Promise<status>
window.csWidget = async function (el, bin, opts = {}) {
  if (!el) return null;
  if (!bin) { el.innerHTML = ""; return null; }
  el.innerHTML = `<div class="cs muted">Checking checksums…</div>`;
  let s;
  try { s = await api("/api/checksum?bin=" + encodeURIComponent(bin)); }
  catch (e) { el.innerHTML = `<div class="cs bad">Checksum check failed: ${esc(e.message)}</div>`; return null; }
  const wc = /(^|\/)backups\//.test(bin);
  const label = s.type === "ms43" ? "MS43 (5 records)" : s.type === "me7" ? "ME7 (ME7Sum)" : "unknown type";
  let h;
  if (s.ok === true) h = `<div class="cs ok">✓ Checksums valid: ${label}</div>`;
  else if (s.ok === false) {
    const what = s.bad?.length ? s.bad.join(", ") : s.error || (s.errors != null ? s.errors + " error(s)" : "errors found");
    h = `<div class="cs bad">✗ Checksums invalid (${esc(what)}). <b>Do not flash.</b> ${wc ? `<button class="btn warn" data-csfix>Fix checksums</button>` : "Make a working copy to fix."}</div>`;
  } else h = `<div class="cs">• Checksums not checked: ${esc(s.error || label)}</div>`;
  if (s.records?.length) h += `<details class="csd"><summary>details</summary><table class="tbl">${s.records.map(r => `<tr><td>${r.ok ? "✓" : "✗"} ${esc(r.name)}</td><td><code>${esc(r.offset)}</code></td><td>stored ${esc(r.stored)}</td><td>calc ${esc(r.calc)}</td><td class="muted">${esc(r.ranges.join(", "))}</td></tr>`).join("")}</table></details>`;
  el.innerHTML = h;
  const fb = el.querySelector("[data-csfix]");
  if (fb) fb.onclick = async () => {
    fb.disabled = true;
    try {
      const j = await post("/api/checksum/fix", { bin });
      toast(`Checksums fixed (${j.changed_bytes} bytes)`);
      await window.csWidget(el, bin, opts);
      opts.onFixed && opts.onFixed(j);
    } catch (e) { toast(e.message); fb.disabled = false; }
  };
  return s;
};
