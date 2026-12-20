/* City backdrop for the network map. Shared by the dashboard and the demo video.
   Coordinates are the topology frame (switch s5 sits at 500,320). */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const mk = (tag, attrs, parent) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  };
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

  const COLS = [[-1250, -860], [-820, -430], [-390, -70], [-30, 345], [385, 615], [655, 1030], [1070, 1390], [1430, 1800], [1840, 2250]];
  const ROWS = [[-600, -195], [-150, 205], [255, 385], [435, 640]];
  const RIVER_CALM = "M-1500 690 C-900 730 -600 660 -400 700 C-200 670 -60 730 140 700 S460 660 640 700 S980 735 1160 690 S1330 680 1400 700 S1900 730 2500 690 L2500 1500 L-1500 1500 Z";
  const RIVER_FLOOD = "M-1500 690 C-900 730 -600 660 -400 640 C-200 600 -40 520 140 480 S420 470 560 500 S820 470 1000 520 S1300 610 1400 640 S1900 730 2500 690 L2500 1500 L-1500 1500 Z";
  const FAULT = "M430 -150 L470 -20 L452 70 L520 170 L498 260 L560 360 L540 450 L610 560 L590 640";

  function glyph(kind, parent, color) {
    const c = color || { hosp: "#c2412d", fire: "#c8641c", ctrl: "#1d5f8a", dc: "#4b4f8a", home: "#5f7a4f", camp: "#8a6a2f" }[kind] || "#22282b";
    const g = mk("g", {}, parent);
    mk("rect", { x: -17, y: -17, width: 34, height: 34, rx: 6, fill: "#fff", stroke: c, "stroke-width": 2 }, g);
    const p = (d) => mk("path", { d, fill: c }, g);
    if (kind === "hosp") p("M-3 -10h6v7h7v6h-7v7h-6v-7h-7v-6h7z");
    else if (kind === "fire") p("M0 -11c7 6 9 11 4 18c0-5-4-8-4-8s-1 5-5 7c-3-6 0-11 5-17z");
    else if (kind === "ctrl") { mk("circle", { r: 8.5, fill: "none", stroke: c, "stroke-width": 2 }, g); mk("circle", { r: 2.8, fill: c }, g); }
    else if (kind === "dc") [-7, 0, 7].forEach((d) => mk("rect", { x: -9, y: d - 2.5, width: 18, height: 5, rx: 1, fill: c }, g));
    else if (kind === "home") p("M-10 1l10-10 10 10v9h-20z");
    else if (kind === "camp") p("M-11 9l11-19 11 19z");
    return g;
  }

  function draw(svg) {
    seed = 7;
    svg.innerHTML = "";
    const L = {};
    L.ground = mk("g", {}, svg);
    mk("rect", { x: -1500, y: -900, width: 4000, height: 2400, fill: "var(--ground, #eef0ea)" }, L.ground);
    // blocks with buildings
    COLS.forEach(([x0, x1], ci) => ROWS.forEach(([y0, y1], ri) => {
      const park = (ci === 2 && ri === 2) || (ci === 6 && ri === 3) || (ci === 4 && ri === 1) || (ci === 8 && ri === 1) || (ci === 0 && ri === 3);
      mk("rect", { x: x0, y: y0, width: x1 - x0, height: y1 - y0, rx: 3, fill: park ? "#dbe5d2" : "#e3e6dd" }, L.ground);
      if (park) {
        for (let i = 0; i < 14; i++) mk("circle", { cx: x0 + 20 + rnd() * (x1 - x0 - 40), cy: y0 + 20 + rnd() * (y1 - y0 - 40), r: 6 + rnd() * 9, fill: "#cddbc2" }, L.ground);
        return;
      }
      for (let x = x0 + 14; x < x1 - 24; x += 30 + rnd() * 10)
        for (let y = y0 + 14; y < y1 - 20; y += 26 + rnd() * 8)
          mk("rect", { x, y, width: 14 + rnd() * 12, height: 11 + rnd() * 10, fill: "#d6dad0" }, L.ground);
    }));
    // roads
    const roads = mk("g", { stroke: "#f8f9f5", "stroke-width": 16 }, L.ground);
    [[-1500, 230, 2500, 230], [-1500, 410, 2500, 410], [-1500, -172, 2500, -172], [365, -900, 365, 780], [635, -900, 635, 780], [-50, -900, -50, 780], [1050, -900, 1050, 780], [-410, -900, -410, 780], [1410, -900, 1410, 780], [-840, -900, -840, 780], [1820, -900, 1820, 780]]
      .forEach(([a, b, c, d]) => mk("line", { x1: a, y1: b, x2: c, y2: d }, roads));
    // districts
    const lbl = (x, y, t) => { const n = mk("text", { x, y, "font-size": 12, "letter-spacing": "2", fill: "#a2a99f", "font-family": "DM Sans, sans-serif" }, L.ground); n.textContent = t; };
    lbl(-370, -125, "OLD TOWN"); lbl(1090, -125, "EAST GRID"); lbl(-370, 460, "WESTFIELD"); lbl(1090, 300, "HARBOUR");
    // east power outage shade + substation
    L.dark = mk("g", { class: "dark-blocks", opacity: 0 }, svg);
    mk("rect", { x: 650, y: -900, width: 1850, height: 1300, fill: "#2c3236", opacity: 0.32 }, L.dark);
    const sub = mk("g", { transform: "translate(1180 120)" }, svg);
    mk("rect", { x: -16, y: -16, width: 32, height: 32, rx: 4, fill: "#fff", stroke: "#8a8f6a", "stroke-width": 2 }, sub);
    mk("path", { d: "M2 -11l-8 12h6l-2 10l8 -12h-6z", fill: "#b7791f" }, sub);
    const st = mk("text", { y: 32, "text-anchor": "middle", "font-size": 11, fill: "#8b9396", "font-family": "DM Sans, sans-serif" }, sub); st.textContent = "Substation";
    // river
    L.river = mk("path", { d: RIVER_CALM, fill: "#c6d9e4", class: "flood" }, svg);
    const rv = mk("text", { x: -360, y: 752, "font-size": 13, "font-style": "italic", fill: "#7d98a8", "font-family": "Fraunces, serif" }, svg); rv.textContent = "River Vela";
    // fault line + ripple
    L.fault = mk("path", { d: FAULT, fill: "none", stroke: "#c2412d", "stroke-width": 2, "stroke-dasharray": "8 6", opacity: 0.25 }, svg);
    const fl = mk("text", { x: 478, y: -128, "font-size": 11.5, fill: "#c2412d", opacity: 0.6, "font-family": "DM Sans, sans-serif" }, svg); fl.textContent = "Fault line";
    L.faultLabel = fl;
    L.zones = mk("g", {}, svg);
    L.quake = mk("g", {}, svg);
    // network layers on top
    L.access = mk("g", {}, svg);
    L.links = mk("g", {}, svg);
    L.focus = mk("g", {}, svg);
    L.pkts = mk("g", {}, svg);
    L.nodes = mk("g", {}, svg);
    L.notes = mk("g", {}, svg);
    return L;
  }

  function setScene(L, s) {
    // s: {flood, power, quake: {x,y}|null, zone: {x,y,r,label}|null}
    L.river.setAttribute("d", s.flood ? RIVER_FLOOD : RIVER_CALM);
    L.dark.setAttribute("opacity", s.power ? 1 : 0);
    L.fault.setAttribute("opacity", s.quakeOn ? 0.9 : 0.25);
    L.faultLabel.setAttribute("opacity", s.quakeOn ? 1 : 0.6);
    const key = s.quake ? s.quake.x + "," + s.quake.y : "";
    if (L.quake.dataset.key !== key) {
      L.quake.dataset.key = key;
      L.quake.innerHTML = "";
      if (s.quake) ["r1", "r2", "r3"].forEach((c) => mk("circle", { class: "ripple " + c, cx: s.quake.x, cy: s.quake.y, r: 260 }, L.quake));
    }
    const zk = s.zone ? s.zone.x + "," + s.zone.y : "";
    if (L.zones.dataset.key !== zk) {
      L.zones.dataset.key = zk;
      L.zones.innerHTML = "";
      if (s.zone) {
        mk("circle", { cx: s.zone.x, cy: s.zone.y, r: s.zone.r, fill: "#D94F3D", opacity: 0.06 }, L.zones);
        mk("circle", { class: "zone-ring", cx: s.zone.x, cy: s.zone.y, r: s.zone.r }, L.zones);
        const t = mk("text", { x: s.zone.x, y: s.zone.y - s.zone.r - 10, "text-anchor": "middle", "font-size": 12.5, "font-weight": 600, fill: "#D94F3D",
          "font-family": "DM Sans, sans-serif", "paint-order": "stroke", stroke: "#EFEDE6", "stroke-width": 4 }, L.zones);
        t.textContent = "Risk zone: " + s.zone.label;
      }
    }
  }

  window.City = { draw, setScene, glyph, mk };
})();
