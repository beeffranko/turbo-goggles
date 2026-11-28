// Real-photo panels: each wizard diagram becomes photo-first (your own photo, or an
// openly licensed Wikimedia Commons reference) with clickable pin markers; the
// schematic SVG stays available as a fallback via the Photo / Diagram toggle.
// Loaded after app.js — reuses its helpers ($, $$, esc, api, post, store, toast).
(() => {
  const PANELS = [
    { slot: "me7_connector", svg: "#svgA1", chips: [["pin 1+2 GND", "#8b96a8"], ["pin 62 KL30", "#f85149"], ["pin 3 KL15", "#d29922"], ["pin 121 KL87", "#e08a2b"], ["pin 21 relay", "#e08a2b"], ["pin 43 K-Line", "#3fb950"], ["pin 1 (count start)", "#4fb3ff"]] },
    { slot: "obd2", after: "me7_connector", chips: [["7 K-Line", "#3fb950"], ["8 (bridge)", "#3fb950"], ["4 GND", "#8b96a8"], ["5 GND", "#8b96a8"], ["16 +12V", "#f85149"]] },
    { slot: "me7_pcb", svg: "#svgA2", chips: [["C167CR", "#4fb3ff"], ["29F800BB", "#4fb3ff"], ["95040 EEPROM", "#d29922"], ["GND point", "#8b96a8"]] },
    { slot: "me7_flash", after: "me7_pcb", chips: [["pin 1 dot", "#4fb3ff"], ["pin 24", "#f85149"], ["1kΩ → GND", "#8b96a8"]] },
    { slot: "ms43_connectors", svg: "#svgB1", chips: [["X60004 KL30", "#f85149"], ["X60004 KL15", "#d29922"], ["X60004 K-Line", "#3fb950"], ["X60001 GND", "#8b96a8"], ["X60001 KL87", "#e08a2b"], ["pin 1 (count start)", "#4fb3ff"]] },
  ];
  let PHOTOS = {};

  function build(cfg) {
    let host;
    if (cfg.svg) host = $(cfg.svg);
    else host = $(`.viz[data-slot="${cfg.after}"]`);
    if (!host) return null;
    const v = document.createElement("div");
    v.className = "viz"; v.dataset.slot = cfg.slot;
    v.innerHTML = `<div class="vizbar"><b class="vt"></b><span class="seg">
        <button data-mode="photo">Photo</button>${cfg.svg ? '<button data-mode="diagram">Diagram</button>' : ""}</span></div>
      <div class="stage"></div>${cfg.svg ? '<div class="diagramWrap"></div>' : ""}
      <div class="vizTools">
        <label class="btn ghost">📷 Upload photo<input type="file" accept="image/*" hidden></label>
        <button class="btn ghost" data-act="ref">🌐 Reference photo</button>
        <span class="chips"></span>
        <button class="btn ghost" data-act="clear" title="Remove photo">✕</button>
      </div><div class="credit"></div>`;
    if (cfg.svg) { host.replaceWith(v); $(".diagramWrap", v).append(host); }
    else host.after(v);

    $$("[data-mode]", v).forEach(b => b.onclick = () => { store.set("vizmode." + cfg.slot, b.dataset.mode); setMode(v, b.dataset.mode); });

    const send = async file => {
      if (!file || !(file.type || "").startsWith("image/")) return toast("Drop an image file");
      const fd = new FormData(); fd.append("file", file);
      try { await post(`/api/photos/${cfg.slot}`, fd); store.set("vizmode." + cfg.slot, "photo"); toast("Photo saved"); await load(); }
      catch (e) { toast(e.message); }
    };
    $("input[type=file]", v).onchange = e => send(e.target.files[0]);
    v.addEventListener("dragover", e => { e.preventDefault(); $(".stage", v).classList.add("over"); });
    v.addEventListener("dragleave", () => $(".stage", v).classList.remove("over"));
    v.addEventListener("drop", e => { e.preventDefault(); $(".stage", v).classList.remove("over"); send(e.dataTransfer.files[0]); });
    v.tabIndex = 0;
    v.addEventListener("paste", e => { const f = [...(e.clipboardData?.files || [])][0]; if (f) send(f); });

    $('[data-act="ref"]', v).onclick = async () => {
      toast("Searching Wikimedia Commons…");
      try { await post(`/api/photos/${cfg.slot}/reference`, {}); store.set("vizmode." + cfg.slot, "photo"); await load(); toast("Reference photo added"); }
      catch (e) { toast(e.message); }
    };
    $('[data-act="clear"]', v).onclick = async () => {
      if (!confirm("Remove this photo and its markers?")) return;
      try { await api(`/api/photos/${cfg.slot}`, { method: "DELETE" }); } catch (e) { toast(e.message); }
      await load();
    };

    $(".chips", v).innerHTML = cfg.chips.map(([l, c], i) => `<button class="chip" data-chip="${i}" style="color:${c}">+ ${esc(l)}</button>`).join("");
    $(".chips", v).onclick = e => {
      const b = e.target.closest("[data-chip]"); if (!b) return;
      const on = !b.classList.contains("on");
      $$(".chip", v).forEach(x => x.classList.remove("on"));
      b.classList.toggle("on", on);
      $(".stage", v).classList.toggle("marking", on);
      v._chip = on ? cfg.chips[+b.dataset.chip] : null;
      if (on) { setMode(v, "photo"); toast(`Click the photo where “${v._chip[0]}” is`); }
    };
    return v;
  }

  function setMode(v, mode) {
    if (!$(".diagramWrap", v)) mode = "photo";
    v.classList.toggle("mode-photo", mode === "photo");
    v.classList.toggle("mode-diagram", mode === "diagram");
    $$("[data-mode]", v).forEach(b => b.classList.toggle("on", b.dataset.mode === mode));
  }

  function render(cfg) {
    const v = $(`.viz[data-slot="${cfg.slot}"]`) || build(cfg); if (!v) return;
    const p = PHOTOS[cfg.slot] || { title: cfg.slot, url: null, markers: [] };
    $(".vt", v).textContent = p.title;
    const stage = $(".stage", v);
    if (p.url) {
      stage.innerHTML = `<img src="${esc(p.url)}" alt="${esc(p.title)}" draggable="false">` +
        p.markers.map((m, i) => `<div class="mk" data-mk="${i}" style="left:${m.x * 100}%;top:${m.y * 100}%;color:${esc(m.color)}" title="Click to remove"><span class="dot"></span><span class="tx">${esc(m.label)}</span></div>`).join("");
      stage.onclick = async e => {
        const mk = e.target.closest("[data-mk]");
        if (mk) {
          if (!confirm(`Remove marker “${p.markers[+mk.dataset.mk].label}”?`)) return;
          p.markers.splice(+mk.dataset.mk, 1);
        } else if (v._chip) {
          const r = $("img", stage).getBoundingClientRect();
          p.markers.push({ x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height, label: v._chip[0], color: v._chip[1] });
        } else return;
        try { await post(`/api/photos/${cfg.slot}/markers`, { markers: p.markers }); } catch (err) { toast(err.message); }
        render(cfg);
      };
    } else {
      stage.onclick = null;
      stage.innerHTML = `<div class="drop">Drop, paste or upload a <b>real photo</b> of your ${esc(p.title)}.<br>
        Then pick a pin chip below and click the photo to mark it.</div>`;
      $(".drop", stage).onclick = () => $("input[type=file]", v).click();
    }
    const c = p.credit;
    $(".credit", v).innerHTML = c
      ? `Reference: <a href="${esc(c.page)}" target="_blank" rel="noopener">${esc(c.title)}</a> — ${esc(c.artist)}, ${esc(c.license)} (Wikimedia Commons). Generic photo; may not match your exact unit.`
      : "";
    setMode(v, store.get("vizmode." + cfg.slot, p.url ? "photo" : (cfg.svg ? "diagram" : "photo")));
  }

  async function load() {
    try { PHOTOS = await api("/api/photos"); } catch { PHOTOS = {}; }
    PANELS.forEach(render);
  }
  // drawB1() rebuilds #svgB1 contents on pinout load; the element itself is moved, not replaced, so it keeps working.
  load();
})();
