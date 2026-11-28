/* Inline interactive SVG diagrams for the P59 bench harness, DBW TAC module and flex-fuel sensor.
   Every wire / pin carries data-w="<id>"; hovering any element highlights everything sharing that id. */
const DIAG = (() => {
  const C = { gnd: "#2b2b2b", gndCase: "#8b96a8", bat: "#ff7a1a", ign: "#ff69b4", vpw: "#a855f7", sig: "#4fb3ff", ref: "#f5b324", low: "#7d8590", mot: "#3fb950" };

  // A wire = casing (so black wires stay visible on the dark background) + coloured core.
  const wire = (id, d, col, extra = "") =>
    `<path class="wire case" data-w="${id}" d="${d}" stroke="${col === C.gnd ? C.gndCase : "#000"}" stroke-width="7" opacity=".55" ${extra}/>` +
    `<path class="wire" data-w="${id}" d="${d}" stroke="${col}" ${extra}/>`;
  const dot = (x, y, col = "#dce3ec") => `<circle cx="${x}" cy="${y}" r="4.5" fill="${col}"/>`;
  const pin = (id, x, y, label, anchor = "end", dx = -10) =>
    `<g class="pin" data-w="${id}"><circle cx="${x}" cy="${y}" r="7" fill="#1b2230" stroke="#8b96a8" stroke-width="1.5"/>` +
    `<text x="${x + dx}" y="${y + 4}" text-anchor="${anchor}">${label}</text></g>`;
  const box = (x, y, w, h, fill, stroke, title, sub) =>
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="10" fill="${fill}" stroke="${stroke}" stroke-width="2"/>` +
    `<text class="h" x="${x + w / 2}" y="${y + 22}" text-anchor="middle">${title}</text>` +
    (sub ? `<text class="m" x="${x + w / 2}" y="${y + 38}" text-anchor="middle">${sub}</text>` : "");

  function bench(ignOn = true) {
    const Y = { 1: 100, 19: 160, 20: 215, 40: 270, 57: 325, 58: 380 };
    const PX = 230, GX = 330, BX = 430;
    const obdX = n => 790 + ((n - 1) % 8) * 23, obdY = n => (n <= 8 ? 210 : 255);
    let s = `<svg class="diagram" id="benchSvg" viewBox="0 0 1000 560" role="img" aria-label="P59 bench flashing harness wiring diagram">`;
    // PCM Blue C1
    s += box(40, 50, 190, 380, "#11233f", "#3b82f6", "P59 PCM", "Blue C1 · 80-pin");
    s += `<rect x="60" y="414" width="150" height="6" rx="3" fill="#3b82f6"/>`;
    // OBD2 J1962 female (trapezoid)
    s += `<path d="M770 175 H975 L962 290 H783 Z" fill="#161b22" stroke="#8b96a8" stroke-width="2"/>`;
    s += `<text class="h" x="862" y="312" text-anchor="middle">OBD2 / J1962 (16-pin)</text>`;
    for (let n = 1; n <= 16; n++) {
      const used = [2, 4, 5, 16].includes(n);
      const id = n === 2 ? "w58" : n === 16 ? "wo16" : n === 4 || n === 5 ? "wo45" : "";
      s += `<g class="pin" data-w="${id}"><rect x="${obdX(n) - 7}" y="${obdY(n) - 9}" width="14" height="18" rx="2" fill="${used ? "#1b2230" : "#0c0f14"}" stroke="${used ? "#dce3ec" : "#3a4350"}"/></g>`;
      s += `<text class="m" x="${obdX(n)}" y="${obdY(n) + (n <= 8 ? 26 : 25)}" text-anchor="middle">${n}</text>`;
    }
    // Buses
    s += `<text class="h" x="${GX}" y="60" text-anchor="middle">GND</text><text class="h" x="${BX}" y="60" text-anchor="middle" fill="${C.bat}">+12 V KL30</text>`;
    s += wire("wgnd", `M${GX} 75 V470`, C.gnd) + wire("wbat", `M${BX} 75 V470`, C.bat);
    // PCM pins
    s += pin("w1", PX, Y[1], "C1-1 GND") + pin("w19", PX, Y[19], "C1-19 IGN") + pin("w20", PX, Y[20], "C1-20 BATT") +
         pin("w40", PX, Y[40], "C1-40 GND") + pin("w57", PX, Y[57], "C1-57 BATT") + pin("w58", PX, Y[58], "C1-58 VPW");
    s += wire("w1", `M${PX + 7} ${Y[1]} H${GX}`, C.gnd) + dot(GX, Y[1]);
    s += wire("w40", `M${PX + 7} ${Y[40]} H${GX}`, C.gnd) + dot(GX, Y[40]);
    s += wire("w20", `M${PX + 7} ${Y[20]} H${BX}`, C.bat) + dot(BX, Y[20]);
    s += wire("w57", `M${PX + 7} ${Y[57]} H${BX}`, C.bat) + dot(BX, Y[57]);
    // KL15 via toggle switch (switch sits right of the KL30 bus)
    const swX = 500;
    s += wire("w19", `M${PX + 7} ${Y[19]} H${swX}`, C.ign, ignOn ? "" : `class="wire off"`);
    s += wire("w19", `M${swX + 40} ${Y[19]} H${swX + 70} V120 H${BX}`, C.bat) + dot(BX, 120);
    s += `<g data-w="w19" class="pin"><circle cx="${swX}" cy="${Y[19]}" r="5" fill="#dce3ec"/><circle cx="${swX + 40}" cy="${Y[19]}" r="5" fill="#dce3ec"/>` +
         `<line x1="${swX}" y1="${Y[19]}" x2="${swX + (ignOn ? 40 : 34)}" y2="${Y[19] - (ignOn ? 0 : 22)}" stroke="${ignOn ? "#3fb950" : "#f85149"}" stroke-width="4" stroke-linecap="round"/>` +
         `<text x="${swX + 20}" y="${Y[19] + 24}" text-anchor="middle" class="m">IGN switch ${ignOn ? "ON" : "OFF"}</text></g>`;
    // Class-2 VPW to DLC pin 2
    s += wire("w58", `M${PX + 7} ${Y[58]} H600 V140 H${obdX(2)} V${obdY(2) - 9}`, C.vpw);
    s += `<text x="610" y="${Y[58] - 8}" fill="${C.vpw}">J1850 VPW (Class 2)</text>`;
    // OBD pins 4/5 -> GND, 16 -> +12
    s += wire("wo45", `M${obdX(4)} ${obdY(4) - 9} V110 H${GX}`, C.gnd) + wire("wo45", `M${obdX(5)} ${obdY(5) - 9} V110`, C.gnd) + dot(GX, 110) + dot(obdX(4), 110);
    s += wire("wo16", `M${obdX(16)} ${obdY(16) + 9} V440 H${BX}`, C.bat) + dot(BX, 440);
    // PSU
    s += box(290, 480, 190, 66, "#1b2230", "#8b96a8", "Bench PSU 13.5 V ≥ 5 A", "regulated, low-ripple");
    s += `<text x="${GX}" y="476" text-anchor="middle" class="m">−</text><text x="${BX}" y="476" text-anchor="middle" class="m">+</text>`;
    s += `<text class="m" x="560" y="510">Fuse the + lead (10 A). Ground the PSU − to the PCM case for ESD.</text>`;
    // legend
    const lg = [["Black", C.gnd, "GND"], ["Orange/Red", C.bat, "+12 V KL30 constant"], ["Pink/Yellow", C.ign, "+12 V KL15 switched"], ["Purple", C.vpw, "Class-2 serial data"]];
    lg.forEach(([n, c, d], i) => { s += `<rect x="560" y="${340 + i * 26 + 60}" width="26" height="8" rx="3" fill="${c}" stroke="#8b96a8"/><text x="594" y="${348 + i * 26 + 60}">${n} — ${d}</text>`; });
    return s + `</svg>`;
  }

  function tac() {
    let s = `<svg class="diagram" viewBox="0 0 900 470" role="img" aria-label="DBW TAC module wiring">`;
    s += box(20, 70, 170, 300, "#0f2a1a", "#22c55e", "P59 PCM", "Green C2");
    s += box(330, 110, 200, 230, "#151515", "#9ca3af", "TAC module", "2003-05 · 16-pin black");
    s += box(690, 20, 190, 150, "#1b2230", "#8b96a8", "Accelerator pedal", "APP1 / APP2 (6-wire)");
    s += box(690, 260, 190, 190, "#1b2230", "#8b96a8", "DBW throttle body", "8-pin plug");
    // PCM <-> TAC
    const pt = [["tac1", "TAC serial data", C.vpw, 150], ["tac2", "TAC monitor / comm", C.vpw, 190], ["tacp", "+12 V ign (fused)", C.ign, 250], ["tacg", "Ground", C.gnd, 290]];
    pt.forEach(([id, l, c, y]) => {
      const from = id === "tacp" || id === "tacg" ? 330 : 190;
      s += wire(id, `M${from === 190 ? 190 : 260} ${y} H330`, c);
      if (from === 190) s += pin(id, 190, y, "C2-FSM", "end", -10);
      else s += `<text class="m" x="255" y="${y + 4}" text-anchor="end">${id === "tacp" ? "IGN fuse" : "chassis GND"}</text>`;
      s += `<text x="${id.startsWith("tacp") || id === "tacg" ? 268 : 200}" y="${y - 8}" class="m">${l}</text>`;
    });
    // TAC <-> pedal (6)
    const app = [["APP1 5 V ref", C.ref], ["APP1 signal", C.sig], ["APP1 low", C.low], ["APP2 5 V ref", C.ref], ["APP2 signal", C.sig], ["APP2 low", C.low]];
    app.forEach(([l, c], i) => {
      const y1 = 130 + i * 12, y2 = 72 + i * 16;
      s += wire("app" + i, `M530 ${y1} H600 V${y2} H690`, c, `stroke-width="2.5"`);
      s += `<text class="m" x="700" y="${y2 + 4}">${l}</text>`;
    });
    // TAC <-> TB (8-pin: 6 used)
    const tb = [["Motor +", C.mot], ["Motor −", C.mot], ["TPS 5 V ref", C.ref], ["TPS1 signal", C.sig], ["TPS2 signal", C.sig], ["TPS low", C.low]];
    tb.forEach(([l, c], i) => {
      const y1 = 250 + i * 13, y2 = 312 + i * 20;
      s += wire("tb" + i, `M530 ${y1} H620 V${y2} H690`, c, `stroke-width="2.5"`);
      s += `<text class="m" x="700" y="${y2 + 4}">${l}</text>`;
    });
    s += `<text class="m" x="700" y="438">pins 7-8 unused</text>`;
    s += `<text class="m" x="430" y="370" text-anchor="middle">matched TAC↔pedal sub-harness</text>`;
    s += `<rect x="330" y="395" width="300" height="60" rx="8" fill="#f8514922" stroke="#f85149"/>`;
    s += `<text x="480" y="420" text-anchor="middle" fill="#f85149" class="h">⚠ 2003-05 ≠ 2006-07</text>`;
    s += `<text x="480" y="440" text-anchor="middle" class="m">pedal / TAC / TB must be the same generation</text>`;
    return s + `</svg>`;
  }

  function flex() {
    let s = `<svg class="diagram" viewBox="0 0 800 330" role="img" aria-label="Flex-fuel sensor wiring">`;
    s += box(20, 60, 190, 220, "#11233f", "#3b82f6", "P59 PCM", "Blue C1");
    s += box(480, 80, 230, 170, "#1b2230", "#8b96a8", "Ethanol sensor", "Continental / GM 13577429");
    s += pin("ff", 210, 130, "C1-56 FLEX", "end", -10);
    s += wire("ff", "M217 130 H480", C.sig) + `<text x="300" y="120" fill="${C.sig}">50-150 Hz signal</text>`;
    s += wire("fp", "M330 180 H480", C.ign) + `<text class="m" x="320" y="184" text-anchor="end">+12 V ign (5 A fuse)</text>`;
    s += wire("fg", "M330 225 H480", C.gnd) + `<text class="m" x="320" y="229" text-anchor="end">ground</text>`;
    [["C", 130, "ff"], ["B", 180, "fp"], ["A", 225, "fg"]].forEach(([p, y, id]) =>
      s += `<g class="pin" data-w="${id}"><rect x="474" y="${y - 9}" width="14" height="18" rx="2" fill="#1b2230" stroke="#dce3ec"/><text x="500" y="${y + 4}">pin ${p}</text></g>`);
    s += `<path d="M710 150 h40 M710 190 h40" stroke="#f5b324" stroke-width="6" stroke-linecap="round"/>`;
    s += `<text class="m" x="750" y="138" text-anchor="middle">fuel in/out</text>`;
    s += `<text class="m" x="20" y="310">E0 ≈ 50 Hz · E50 ≈ 100 Hz · E85 ≈ 135 Hz · E100 ≈ 150 Hz · duty cycle encodes fuel temperature</text>`;
    return s + `</svg>`;
  }

  function hover(root) {
    const svg = root.querySelector("svg");
    if (!svg) return;
    svg.addEventListener("mouseover", e => {
      const g = e.target.closest("[data-w]");
      const id = g && g.getAttribute("data-w");
      svg.querySelectorAll(".on").forEach(n => n.classList.remove("on"));
      if (!id) { svg.classList.remove("hov"); document.querySelectorAll("tr.hl").forEach(r => r.classList.remove("hl")); return; }
      svg.classList.add("hov");
      svg.querySelectorAll(`[data-w="${id}"]`).forEach(n => n.classList.add("on"));
      document.querySelectorAll("tr[data-w]").forEach(r => r.classList.toggle("hl", r.dataset.w === id));
    });
    svg.addEventListener("mouseleave", () => { svg.classList.remove("hov"); svg.querySelectorAll(".on").forEach(n => n.classList.remove("on")); });
  }
  return { bench, tac, flex, hover };
})();
