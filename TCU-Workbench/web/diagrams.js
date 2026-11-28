/* Inline SVG connector diagrams rendered from /api/pinouts data. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function pinColor(legend, pin) { return pin ? legend[pin.group] || legend.signal : legend.unused; }

  function roundLayout(count) {
    // outer ring + inner ring (+ centre) like real round automotive plugs
    const inner = count >= 12 ? Math.round(count / 4) : count >= 8 ? 1 : 0;
    const outer = count - inner;
    const pos = [];
    for (let i = 0; i < outer; i++) {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / outer;
      pos.push([200 + 125 * Math.cos(a), 200 + 125 * Math.sin(a)]);
    }
    for (let i = 0; i < inner; i++) {
      if (inner === 1) { pos.push([200, 200]); break; }
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / inner;
      pos.push([200 + 55 * Math.cos(a), 200 + 55 * Math.sin(a)]);
    }
    return pos;
  }

  function render(conn, legend, opts = {}) {
    const pins = conn.pins || {};
    let body = "", w = 400, h = 400;
    if (conn.layout === "round") {
      const pos = roundLayout(conn.count);
      body += `<circle cx="200" cy="200" r="175" fill="#0d141c" stroke="#2b3b4d" stroke-width="3"/>
               <circle cx="200" cy="200" r="160" fill="none" stroke="#1c2836" stroke-width="1.5" stroke-dasharray="4 5"/>
               <rect x="188" y="12" width="24" height="18" rx="3" fill="#2b3b4d"/>
               <text x="200" y="45" text-anchor="middle" fill="#5f7183" font-size="10">KEY</text>`;
      pos.forEach(([x, y], i) => {
        const n = String(i + 1), p = pins[n];
        body += `<g class="pin" data-pin="${n}"><title>${esc(n + ": " + (p ? p.signal : "unassigned"))}</title>
          <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="19" fill="${pinColor(legend, p)}" stroke="#0b0f14" stroke-width="2" opacity="${p ? 1 : .55}"/>
          <text x="${x.toFixed(1)}" y="${(y + 4.5).toFixed(1)}" text-anchor="middle" font-size="13" font-weight="700" fill="${p ? "#0b0f14" : "#8597a8"}">${n}</text></g>`;
      });
    } else {
      const cols = conn.cols || Math.ceil(conn.count / 2), rows = Math.ceil(conn.count / cols);
      const cw = 64, chh = 64; w = cols * cw + 60; h = rows * chh + 70;
      body += `<rect x="10" y="20" width="${w - 20}" height="${h - 40}" rx="12" fill="#0d141c" stroke="#2b3b4d" stroke-width="3"/>
               <rect x="${w / 2 - 20}" y="8" width="40" height="14" rx="3" fill="#2b3b4d"/>`;
      for (let i = 0; i < conn.count; i++) {
        const n = String(i + 1), p = pins[n];
        const x = 30 + (i % cols) * cw, y = 38 + Math.floor(i / cols) * chh;
        body += `<g class="pin" data-pin="${n}"><title>${esc(n + ": " + (p ? p.signal : "unassigned"))}</title>
          <rect x="${x}" y="${y}" width="48" height="44" rx="7" fill="${pinColor(legend, p)}" stroke="#0b0f14" stroke-width="2" opacity="${p ? 1 : .55}"/>
          <text x="${x + 24}" y="${y + 27}" text-anchor="middle" font-size="14" font-weight="700" fill="${p ? "#0b0f14" : "#8597a8"}">${n}</text></g>`;
      }
    }
    return `<svg xmlns="${NS}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(conn.title)}">${body}</svg>`;
  }

  function legendHtml(legend) {
    const names = { power: "KL30 / +12V", ign: "KL15 / ignition", gnd: "Ground", canh: "CAN High", canl: "CAN Low",
      signal: "Digital input", solenoid: "Solenoid", sensor: "Sensor", unused: "Unassigned" };
    return `<div class="legend">${Object.entries(names).map(([k, v]) => `<span><i style="background:${legend[k]}"></i>${v}</span>`).join("")}</div>`;
  }

  function pinTable(conn, legend) {
    const rows = [];
    for (let i = 1; i <= conn.count; i++) {
      const p = conn.pins[String(i)];
      if (!p) continue;
      rows.push(`<tr data-row="${i}"><td><b>${i}</b></td><td><i style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${legend[p.group]}"></i> ${esc(p.signal)}</td></tr>`);
    }
    return `<table><tr><th>Pin</th><th>Signal</th></tr>${rows.join("") || `<tr><td colspan=2 class="muted">No pins assigned yet — click a pin to assign.</td></tr>`}</table>`;
  }

  window.Diagrams = { render, legendHtml, pinTable, esc };
})();
