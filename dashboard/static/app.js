/* Disaster Resilient Network - dashboard client.
   Every number on screen comes from the backend: the live state stream (/ws),
   /api/meta, /api/flowtables and the benchmark (/api/benchmark). */
(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => document.querySelectorAll(s);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const fmt = (v, d = 1) => (v == null || isNaN(v) ? "–" : Number(v).toFixed(d));
  const ms = (v) => (v == null ? "–" : v >= 1000 ? fmt(v / 1000, 2) + " s" : fmt(v, v < 10 ? 1 : 0) + " ms");
  const msParts = (v) => { const t = ms(v).split(" "); return [t[0], t[1] || ""]; };
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const api = (path, body) => fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());

  const C = { ink: css("--ink"), ink2: css("--ink-2"), ink3: css("--ink-3"), rule: css("--rule"),
    accent: css("--accent"), alert: css("--alert"), otherTraffic: "#9DBBDB", idle: "#C9C4B8", degraded: "#E59A8F" };
  // one name and one colour per design, used on every page
  const DESIGNS = {
    legacy: { name: "Old-style routing", what: "Each switch works out routes on its own, the traditional way (OSPF)", color: css("--d-legacy") },
    reactive: { name: "Basic controller", what: "A central controller fixes routes after something breaks", color: css("--d-reactive") },
    failover: { name: "Controller with backups", what: "Adds instant backup routes and emergency-first lanes", color: css("--d-failover") },
    resilient: { name: "Our design", what: "Adds early warning and backups that avoid the danger area", color: css("--d-resilient") },
    rl: { name: "Our design + learning", what: "Also learns which cables are slow or losing traffic", color: css("--d-rl") },
  };
  // plain descriptions; timing numbers are filled in from the backend's scenario data
  const DIS_EFFECT = {
    earthquake: "The central switch is destroyed and a cable is cut.",
    flood: "Water cuts cables in the south and makes others unreliable.",
    power: "Cables in the east lose power.",
    cascade: "Cables break one after another.",
  };
  const CLASS_NAME = { critical: "Emergency", standard: "Important", best: "Everyday" };
  const PLAIN_LOG = [[/Q-learning router/g, "Learning router"], [/Q-learning/g, "learning"], [/fast-failover/g, "instant backup"],
    [/OSPF reconvergence/g, "old-style routing recovery"], [/OSPF/g, "old-style routing"], [/QoS/g, "emergency-first lanes"]];

  let snap = null, meta = null, bench = null, tab = "overview", picked = "earthquake";

  // ---------------------------------------------------------------- navigation
  const VIEWS = ["overview", "demo", "how", "results"];
  function moveLine() {
    const a = $(`.tabs a[data-tab="${tab}"]`), line = $("#tab-line");
    if (!a || !a.offsetWidth) return;
    line.style.width = a.offsetWidth + "px";
    line.style.transform = `translateX(${a.offsetLeft}px)`;
  }
  function showTab(t, scroll = true) {
    if (!VIEWS.includes(t)) t = "overview";
    tab = t;
    if (location.hash !== "#" + t) history.replaceState(null, "", "#" + t);
    $$(".tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === t));
    $$(".tabs a").forEach((a) => a.setAttribute("aria-selected", a.dataset.tab === t));
    $$(".view").forEach((v) => (v.hidden = v.dataset.view !== t));
    $("#tabs").classList.remove("open"); $("#menu-btn").setAttribute("aria-expanded", "false");
    moveLine();
    if (scroll) scrollTo({ top: 0 });
    if (t === "how") refreshOF();
    if (t === "demo") requestAnimationFrame(fitMap);
    if (t === "results") Object.values(charts).forEach((c) => c.resize());
    observeReveals();
  }
  document.addEventListener("click", (e) => {
    const a = e.target.closest("[data-tab]"); if (!a) return;
    e.preventDefault(); showTab(a.dataset.tab);
  });
  addEventListener("hashchange", () => showTab(location.hash.slice(1)));
  $("#menu-btn").addEventListener("click", () => {
    const open = $("#tabs").classList.toggle("open");
    $("#menu-btn").setAttribute("aria-expanded", open);
  });
  addEventListener("resize", moveLine);

  // gentle fade-up on scroll
  const io = "IntersectionObserver" in window ? new IntersectionObserver((es) => es.forEach((e) => {
    if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
  }), { rootMargin: "0px 0px -8% 0px" }) : null;
  function observeReveals() { $$(".reveal:not(.in)").forEach((el) => (io ? io.observe(el) : el.classList.add("in"))); }

  // ---------------------------------------------------------------- city map
  const svg = $("#city");
  const L = City.draw(svg);
  function fitMap() {   // fit the network (topology frame -40..1040 x -30..710) into the map box
    const W = svg.clientWidth, H = svg.clientHeight;
    if (!W || !H) return;
    const pad = 16, k = Math.min((W - 2 * pad) / 1080, (H - 2 * pad) / 740);
    const x0 = 500 - (W / 2) / k, y0 = 340 - (H / 2) / k;
    svg.setAttribute("viewBox", `${x0.toFixed(1)} ${y0.toFixed(1)} ${(W / k).toFixed(1)} ${(H / k).toFixed(1)}`);
  }
  addEventListener("resize", fitMap);
  const mk = City.mk;
  const linkEls = {}, nodeEls = {};
  let pos = {}, built = false;

  function build(s) {
    s.nodes.forEach((n) => (pos[n.id] = n));
    s.nodes.filter((n) => n.kind === "host").forEach((h) =>
      mk("line", { x1: h.x, y1: h.y, x2: pos[h.switch].x, y2: pos[h.switch].y, stroke: "#A8A296", "stroke-width": 1.4 }, L.access));
    s.links.forEach((l) => {
      const a = pos[l.a], b = pos[l.b];
      const g = mk("g", {}, L.links);
      const line = mk("line", { class: "lnk", x1: a.x, y1: a.y, x2: b.x, y2: b.y }, g);
      const hit = mk("line", { class: "lnk-hit", x1: a.x, y1: a.y, x2: b.x, y2: b.y }, g);
      const title = mk("title", {}, hit);
      hit.addEventListener("click", () => api("/api/toggle", { kind: "link", a: l.a, b: l.b }));
      linkEls[l.id] = { line, title };
    });
    s.nodes.forEach((n) => {
      if (n.kind === "switch") {
        const g = mk("g", { class: "sw", transform: `translate(${n.x},${n.y})` }, L.nodes);
        mk("circle", { r: 15 }, g);
        mk("text", {}, g).textContent = n.id;
        mk("title", {}, g).textContent = `Switch ${n.id} (${n.label}). Click to break or repair it.`;
        g.addEventListener("click", () => api("/api/toggle", { kind: "switch", id: n.id }));
        nodeEls[n.id] = g;
      } else {
        const g = mk("g", { class: "host", transform: `translate(${n.x},${n.y})` }, L.nodes);
        City.glyph(n.icon, g, C.ink);
        const t = mk("text", { y: 36 }, g); t.textContent = n.label;
        nodeEls[n.id] = g;
      }
    });
    built = true;
    fitMap();
  }

  let struckBefore = false, packetPaths = [];
  function renderMap(s) {
    if (!built) build(s);
    const em = new Set(), any = new Set();
    s.flows.forEach((f) => {
      for (let i = 0; i < f.path.length - 1; i++) {
        const k = [f.path[i], f.path[i + 1]].sort().join("|");
        if (f.rate > 0) any.add(k);
        if (f.cls === "critical" && f.rate > 0) em.add(k);
      }
    });
    s.links.forEach((l) => {
      const e = linkEls[l.id]; if (!e) return;
      const k = [l.a, l.b].sort().join("|");
      let stroke = C.idle, w = 2, dash = "";
      if (!l.up) { stroke = C.alert; w = 2; dash = "3 7"; }
      else if (l.degraded) { stroke = C.degraded; w = 4; dash = "1 8"; }
      else if (em.has(k)) { stroke = C.accent; w = 3 + Math.min(l.util, 1) * 3; }
      else if (any.has(k)) { stroke = C.otherTraffic; w = 2 + Math.min(l.util, 1) * 2.5; }
      e.line.setAttribute("stroke", stroke);
      e.line.setAttribute("stroke-width", w.toFixed(1));
      e.line.setAttribute("stroke-dasharray", dash);
      e.title.textContent = `Cable ${l.a}–${l.b}: ${Math.round(l.util * 100)}% full` +
        (l.degraded ? `, losing ${Math.round(l.loss * 100)}% of traffic` : "") + (l.up ? ". Click to cut it." : ". Click to repair it.");
    });
    const w = s.warning, pending = w && w.impact_in > 0;
    const zoneSw = new Set();
    if (pending && w.acted && meta) (meta.zoneSwitches[w.zone] || []).forEach((x) => zoneSw.add(x));
    s.nodes.forEach((n) => {
      const g = nodeEls[n.id]; if (!g) return;
      g.classList.toggle("down", !n.up);
      g.classList.toggle("at-risk", zoneSw.has(n.id) && n.up);
    });
    const struck = !!s.scenario && !pending;
    const zone = s.zone && s.zones ? s.zones[s.zone] : null;
    City.setScene(L, {
      flood: struck && s.scenario === "flood", power: struck && s.scenario === "power",
      quake: struck && s.scenario === "earthquake" ? s.epicenter : null, quakeOn: s.scenario === "earthquake",
      zone: zone && s.scenario ? zone : null,
    });
    if (struck && !struckBefore && s.scenario === "earthquake" && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      L.nodes.classList.add("shake"); L.links.classList.add("shake");
      setTimeout(() => { L.nodes.classList.remove("shake"); L.links.classList.remove("shake"); }, 1600);
    }
    struckBefore = struck;
    packetPaths = s.flows.filter((f) => f.cls === "critical" && f.rate > 0 && f.path.length > 1).map((f) => poly(f.path));
    drawFocus();
  }

  const poly = (path) => {
    const pts = path.map((id) => pos[id]); const segs = []; let total = 0;
    for (let i = 0; i < pts.length - 1; i++) { const len = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y); segs.push({ a: pts[i], b: pts[i + 1], len }); total += len; }
    return { segs, total };
  };
  const at = (pl, d) => {
    for (const s of pl.segs) { if (d <= s.len) { const k = d / s.len; return [s.a.x + (s.b.x - s.a.x) * k, s.a.y + (s.b.y - s.a.y) * k]; } d -= s.len; }
    const e = pl.segs[pl.segs.length - 1].b; return [e.x, e.y];
  };
  const dots = [];
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  (function animate(ts) {
    if (tab === "demo") {
      const want = packetPaths.length * 3;
      while (dots.length < want) dots.push(mk("circle", { class: "pkt", r: 3.6 }, L.pkts));
      dots.forEach((d, i) => {
        if (i >= want) return d.setAttribute("visibility", "hidden");
        const pl = packetPaths[Math.floor(i / 3)];
        const t = still.matches ? 0 : ts / 1000;
        const [x, y] = at(pl, (t * 120 + (i % 3) * pl.total / 3) % pl.total);
        d.setAttribute("cx", x.toFixed(1)); d.setAttribute("cy", y.toFixed(1)); d.setAttribute("visibility", "visible");
      });
    }
    requestAnimationFrame(animate);
  })(0);

  let focus = null;
  function drawFocus() {
    L.focus.innerHTML = "";
    if (!focus || !snap) return;
    const f = snap.flows.find((x) => x.id === focus);
    if (f && f.path.length) mk("polyline", { class: "focus", points: f.path.map((id) => `${pos[id].x},${pos[id].y}`).join(" ") }, L.focus);
  }
  $("#services").addEventListener("mouseover", (e) => { const li = e.target.closest("li"); if (li) { focus = li.dataset.id; drawFocus(); } });
  $("#services").addEventListener("mouseleave", () => { focus = null; drawFocus(); });

  // ---------------------------------------------------------------- live status
  function phase(s) {
    const w = s.warning, pending = !!(w && w.impact_in > 0);
    const sc = meta && s.scenario ? meta.scenarios.find((x) => x.key === s.scenario) : null;
    return { w, pending, sc, struck: !!s.scenario && !pending,
      down: s.flows.filter((f) => f.status === "down"), rec: s.flows.filter((f) => f.status === "recovering") };
  }

  function renderStatus(s) {
    const k = s.kpis, { w, pending, down, rec } = phase(s);
    const label = s.scenario_label || "";
    let tag, alert = false, head, sub;
    if (pending) {
      tag = `Warning · <span class="cd">${fmt(w.impact_in, 1)} s</span> to impact`; alert = true;
      head = `${label} on the way`;
      sub = w.acted ? `${w.label} received. Moving traffic away from the danger area.` : "Early warning is turned off, so the network just waits for the hit.";
    } else if (down.length) {
      tag = label || "Failure"; alert = true; head = `${plural(down.length, "service")} cut off`;
      sub = down.map((f) => f.name).join(", ") + ". No working cable route is left to reach them.";
    } else if (rec.length) {
      tag = label || "Failure"; alert = true; head = `Switching ${plural(rec.length, "service")} to a backup route`;
      sub = s.config.mode === "legacy" ? "Old-style routing needs a few seconds to notice the failure." : "The controller is sending new routes to the switches.";
    } else if (s.scenario) {
      const n = k.recovered;
      tag = label; head = n ? `Recovered in ${ms(k.mean_recovery_ms)}` : "No service lost its connection";
      const broken = `${k.links_down} of ${k.links_total} cables are broken.`;
      sub = n ? `${plural(n, "service")} switched to a backup route. ${broken}`
        : w && w.acted && w.moved ? `${plural(w.moved, "service")} moved away before the ${label.toLowerCase()} hit. ${broken}`
        : `Every service found another route. ${broken}`;
    } else if (k.links_down) {
      tag = "Damaged"; head = `${plural(k.links_down, "cable")} broken`; sub = "Every service still has a route. Click a red cable to repair it, or press Reset.";
    } else {
      tag = "Normal"; head = "Everything is working"; sub = `All ${k.flows_total} services are connected.`;
    }
    const extra = [s.config.mode === "legacy" ? "old-style routing" : "", s.config.routing === "qlearning" ? "learning routes" : ""].filter(Boolean);
    $("#st-tag").innerHTML = tag + (extra.length ? ` <span class="muted">· ${extra.join(" · ")}</span>` : "");
    $("#st-tag").classList.toggle("alert", alert);
    $("#st-head").textContent = head;
    $("#st-sub").textContent = sub;
  }

  function renderStory(s) {
    const k = s.kpis, { w, pending, sc, struck, down, rec } = phase(s);
    const hasWarn = !!(sc && sc.warning), acted = !!(w && w.acted);
    let steps;
    if (!s.scenario) steps = [["wait", "Warning arrives"], ["wait", "Traffic moves to safety"], ["wait", "Disaster hits"], ["wait", "Backups take over"]];
    else {
      const s1 = !hasWarn ? ["skip", "No warning for this disaster"] : pending ? ["now", `${w.label}: ${fmt(w.impact_in, 1)} s to go`] : ["done", `${w ? w.label : "Warning"} arrived ${fmt(sc.warning.lead, 0)} s early`];
      const s2 = !hasWarn ? ["skip", "No time to move traffic"] : !acted ? ["skip", "Early warning is off"]
        : pending ? ["now", `Moving traffic: ${plural(w.moved || 0, "service")} so far`] : ["done", `${plural(w.moved || 0, "service")} moved before the hit`];
      const s3 = !struck ? ["wait", `${s.scenario_label} hits`] : ["done", `${s.scenario_label} hit: ${k.links_down} of ${k.links_total} cables broken`];
      const s4 = !struck ? ["wait", "Result"] : down.length ? ["bad", `${plural(down.length, "service")} cut off`]
        : rec.length ? ["now", `Rerouting ${plural(rec.length, "service")}`]
        : k.recovered ? ["good", `Backups took over in ${ms(k.mean_recovery_ms)}`] : ["good", "Nobody lost their connection"];
      steps = [s1, s2, s3, s4];
    }
    $("#story").innerHTML = steps.map(([st, t]) => `<li class="${st}">${t}</li>`).join("");
  }

  function renderKpis(s) {
    const k = s.kpis, crit = k.critical_delivery;
    const noneNeeded = k.mean_recovery_ms == null && s.scenario && !(s.warning && s.warning.impact_in > 0);
    const [rv, ru] = k.mean_recovery_ms == null ? [noneNeeded ? "None" : "–", noneNeeded ? "needed" : ""] : msParts(k.mean_recovery_ms);
    const items = [
      ["Emergency traffic getting through", fmt(crit, crit >= 99.95 ? 0 : 1), "%", crit < 97, "wide"],
      ["Services connected", k.flows_ok, `of ${k.flows_total}`, k.flows_ok < k.flows_total, ""],
      ["Time to recover", rv, ru, k.mean_recovery_ms >= 1000, ""],
    ];
    $("#kpis").innerHTML = items.map(([l, v, u, bad, w]) => `<div class="num-item ${bad ? "bad" : ""} ${w}"><span>${l}</span><b>${v}<small>${u}</small></b></div>`).join("");
  }

  function renderServices(s) {
    $("#svc-count").textContent = `· ${s.kpis.flows_ok} of ${s.kpis.flows_total} connected`;
    $("#services").innerHTML = ["critical", "standard", "best"].map((cls) => {
      const fl = s.flows.filter((f) => f.cls === cls);
      if (!fl.length) return "";
      return `<div><h4>${CLASS_NAME[cls]}</h4><ul>` + fl.map((f) => {
        const st = f.status === "down" ? ["bad", "cut off"] : f.status === "recovering" ? ["bad", "rerouting"] :
          f.rate < f.demand * 0.97 ? ["", "slowed"] : ["", "OK"];
        return `<li data-id="${f.id}"><span>${f.name}</span><em class="${st[0]}">${st[1]}</em></li>`;
      }).join("") + "</ul></div>";
    }).join("");
  }

  let logKey = "";
  function renderLog(s) {
    const ev = s.events.slice(0, 14), key = ev.map((e) => e.t + e.text).join("|");
    if (key === logKey) return;
    logKey = key;
    const plain = (t) => PLAIN_LOG.reduce((x, [re, r]) => x.replace(re, r), t);
    $("#log").innerHTML = ev.map((e) => `<li class="${e.kind}"><time>${fmt(e.t)} s</time><span>${plain(e.text)}</span></li>`).join("");
  }

  // ---------------------------------------------------------------- controls
  function disasterText(key) {
    const sc = meta.scenarios.find((x) => x.key === key); if (!sc) return "";
    const warn = sc.warning ? `A ${fmt(sc.warning.lead, 0)}-second warning comes first.` : "There is no warning.";
    return `${DIS_EFFECT[key] || sc.summary} ${warn.replace("-second", "\u2011second")}`;
  }
  function buildDisasters() {
    $("#disasters").innerHTML = meta.scenarios.map((s) => `<button class="pill" data-k="${s.key}">${s.label}</button>`).join("");
    $("#disasters").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { picked = b.dataset.k; syncPicked(); } });
    syncPicked();
  }
  const syncPicked = () => {
    $$("#disasters .pill").forEach((b) => { b.classList.toggle("active", b.dataset.k === picked); b.setAttribute("aria-pressed", b.dataset.k === picked); });
    $("#dis-sum").textContent = disasterText(picked);
  };
  $("#trigger").addEventListener("click", () => api("/api/disaster", { scenario: picked }));
  $("#restore").addEventListener("click", () => api("/api/restore", {}));
  const setCfg = (p) => api("/api/config", p);
  $("#seg-routing").addEventListener("click", (e) => e.target.dataset.v && setCfg({ routing: e.target.dataset.v }));
  $("#seg-mode").addEventListener("click", (e) => e.target.dataset.v && setCfg({ mode: e.target.dataset.v }));
  $$(".switch").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); setCfg({ [b.dataset.k]: !b.classList.contains("on") }); }));
  $("#load").addEventListener("input", (e) => ($("#load-val").textContent = e.target.value + "% of normal"));
  $("#load").addEventListener("change", (e) => setCfg({ load: e.target.value / 100 }));
  function syncControls(c) {
    $$("#seg-routing .pill").forEach((b) => b.classList.toggle("active", b.dataset.v === c.routing));
    $$("#seg-mode .pill").forEach((b) => b.classList.toggle("active", b.dataset.v === c.mode));
    $$(".switch").forEach((b) => { b.classList.toggle("on", !!c[b.dataset.k]); b.setAttribute("aria-checked", !!c[b.dataset.k]); });
    if (document.activeElement !== $("#load")) { $("#load").value = Math.round(c.load * 100); $("#load-val").textContent = Math.round(c.load * 100) + "% of normal"; }
  }

  function render(s) {
    snap = s;
    $("#source").classList.remove("off");
    $("#source-text").textContent = "Simulation";
    renderMap(s); renderStatus(s); renderStory(s); renderKpis(s); renderServices(s); renderLog(s); syncControls(s.config);
  }
  function connect() {
    const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
    ws.onmessage = (m) => render(JSON.parse(m.data));
    ws.onclose = () => { $("#source").classList.add("off"); $("#source-text").textContent = "Reconnecting"; setTimeout(connect, 1500); };
  }

  // ---------------------------------------------------------------- overview: what's new
  function renderOverview(r) {
    const d = Object.fromEntries(r.designs.map((x) => [x.key, x]));
    const ours = d.resilient, old = d.legacy, t = r.table || {};
    const rows = [];
    rows.push([`${fmt(ours.critical_delivery)}<small>%</small>`, "Emergency traffic delivered",
      `Across all four disasters. ${DESIGNS.legacy.name} delivers ${fmt(old.critical_delivery)}%.`]);
    rows.push([`${Math.round(ours.disruptions)}<span class="vs">vs</span>${Math.round(old.disruptions)}`, "Services cut off",
      `Times a service lost its connection, summed over the four disasters: our design against ${DESIGNS.legacy.name.toLowerCase()}.`]);
    const cas = t.cascade && t.cascade.resilient, casOld = t.cascade && t.cascade.legacy;
    if (cas && casOld) {
      const [v, u] = msParts(cas.recovery_ms);
      rows.push([`${v}<small>${u}</small>`, "To recover when there is no warning",
        `When cables break one after another without warning, backup routes stored in each switch take over in ${ms(cas.recovery_ms)}; ${DESIGNS.legacy.name.toLowerCase()} takes ${ms(casOld.recovery_ms)}.`]);
    }
    const eq = t.earthquake && t.earthquake.resilient;
    if (eq && snap) {
      const lead = meta && meta.scenarios.find((x) => x.key === "earthquake");
      rows.push([`${Math.round(eq.moved_early)}<span class="vs">of</span>${snap.kpis.flows_total}`, "Services moved before the earthquake",
        `The ${lead && lead.warning ? fmt(lead.warning.lead, 0) + "-second " : ""}warning is used to move traffic out of the danger area, so nothing is cut when the central switch fails.`]);
    }
    $("#new-rows").innerHTML = rows.map(([big, h, p]) => `<div class="row"><div class="big">${big}</div><div><h3>${h}</h3><p>${p}</p></div></div>`).join("");
    $("#new-src").innerHTML = `Averages over repeated runs of the network simulation. <a href="#results" data-tab="results">See all results &rarr;</a>`;
  }

  // ---------------------------------------------------------------- results
  const charts = {};
  Chart.defaults.font.family = css("--font-sans");
  Chart.defaults.font.size = 12;
  Chart.defaults.color = C.ink2;
  Chart.defaults.plugins.legend.display = false;
  Chart.defaults.plugins.tooltip.backgroundColor = C.ink;
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.cornerRadius = 4;
  Chart.defaults.animation = still.matches ? false : { duration: 500 };
  const grid = { color: C.rule, drawTicks: false };
  const ax = (o = {}) => Object.assign({ grid, border: { display: false }, ticks: { padding: 6 } }, o);
  const chart = (id, cfg) => { charts[id] && charts[id].destroy(); charts[id] = new Chart($("#" + id), cfg); };
  const legendBottom = { display: true, position: "bottom", labels: { boxWidth: 12, boxHeight: 2, padding: 14 } };
  $("#morecharts").addEventListener("toggle", () => Object.values(charts).forEach((c) => c.resize()));

  function startBench() {
    pollBench.shown = false;
    $("#res-empty").hidden = true; $("#res-content").hidden = true; $("#res-running").hidden = false;
    api("/api/benchmark", { seeds: 3 }).then(pollBench);
  }
  $("#run-bench").addEventListener("click", startBench);
  $("#rerun").addEventListener("click", startBench);
  function pollBench() {
    api("/api/benchmark").then((b) => {
      if (b.running) {
        $("#res-empty").hidden = true; $("#res-running").hidden = false;
        $("#res-progress").style.width = (b.progress * 100).toFixed(1) + "%";
        $("#res-running-text").textContent = `Running the disasters, ${Math.round(b.progress * 100)}% done`;
        return setTimeout(pollBench, 300);
      }
      $("#res-running").hidden = true;
      if (b.result) {
        bench = b.result;
        renderResults(b.result, b.seconds); renderOverview(b.result);
        if (b.seconds != null && !pollBench.shown) { pollBench.shown = true; if (tab !== "results") toast(`New results ready (${b.seconds} s)`, "View", () => showTab("results")); }
      } else { $("#res-empty").hidden = false; $("#new-rows").innerHTML = `<p class="muted">No results yet. Run the comparison on the Results page.</p>`; }
    });
  }

  function renderResults(r, secs) {
    $("#res-empty").hidden = true; $("#res-content").hidden = false;
    const d = Object.fromEntries(r.designs.map((x) => [x.key, x]));
    $("#res-claim").innerHTML = `Our design keeps <em>${fmt(d.resilient.critical_delivery)}%</em> of emergency traffic flowing.`;
    $("#res-lede").textContent = `${DESIGNS.legacy.name} keeps ${fmt(d.legacy.critical_delivery)}% and a ${DESIGNS.reactive.name.toLowerCase()} ${fmt(d.reactive.critical_delivery)}%, across the same ${r.scenarios.length} disasters. Here are all ${r.designs.length} designs we compared.`;
    $("#res-src").textContent = secs != null ? `These numbers come from a fresh run that took ${secs} s.` : "These are the saved results in docs/benchmark_results.json.";

    $("#res-table").innerHTML = r.designs.map((x) => `<tr class="${x.key === "resilient" ? "ours" : ""}">
      <td><div class="name"><i style="background:${DESIGNS[x.key].color}"></i><div><b style="font-weight:600">${DESIGNS[x.key].name}</b><div class="sub">${DESIGNS[x.key].what}</div></div></div></td>
      <td class="num">${fmt(x.critical_delivery)}%</td><td class="num">${Math.round(x.disruptions)}</td><td class="num">${ms(x.recovery_ms)}</td></tr>`).join("");
    $("#res-table-note").textContent = "Services cut off is summed over the four disasters. Time to recover is the average over every outage a design had; our design only has outages in the disaster with no warning.";

    // per-disaster delivery, from the heatmap data
    const hm = r.charts.heatmap, keys = hm.rows.map((x) => x.key);
    $("#design-key").innerHTML = keys.map((k) => `<span class="pill"><i class="dot" style="background:${DESIGNS[k].color}"></i>${DESIGNS[k].name}</span>`).join("");
    chart("ch-delivery", { type: "bar", data: { labels: hm.cols, datasets: keys.map((k, i) => ({
        label: DESIGNS[k].name, data: hm.values[i], backgroundColor: DESIGNS[k].color, maxBarThickness: 22, borderRadius: 2 })) },
      options: { maintainAspectRatio: false, plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmt(c.parsed.y)}%` } } },
        scales: { x: ax({ grid: { display: false } }), y: ax({ min: Math.max(0, Math.floor(Math.min(...hm.values.flat()) / 10) * 10 - 10), max: 100, ticks: { callback: (v) => v + "%" } }) } } });
    const spread = hm.cols.map((c, j) => Math.max(...hm.values.map((v) => v[j])) - Math.min(...hm.values.map((v) => v[j])));
    const jw = spread.indexOf(Math.max(...spread)), iOld = keys.indexOf("legacy"), iOurs = keys.indexOf("resilient");
    $("#cap-delivery").textContent = `Notice the ${hm.cols[jw].toLowerCase()}: ${DESIGNS.legacy.name.toLowerCase()} delivers ${fmt(hm.values[iOld][jw])}% of emergency traffic, our design ${fmt(hm.values[iOurs][jw])}%.`;

    const c = r.charts;
    chart("ch-recovery", { type: "bar", data: { labels: c.recovery.keys.map((k) => DESIGNS[k].name), datasets: [{ data: c.recovery.values.map((v) => Math.max(v, 0.1)),
        backgroundColor: c.recovery.keys.map((k) => DESIGNS[k].color), borderRadius: 2, barThickness: 14 }] },
      options: { indexAxis: "y", maintainAspectRatio: false, plugins: { tooltip: { callbacks: { label: (x) => ms(x.parsed.x) } } },
        scales: { x: ax({ type: "logarithmic", ticks: { callback: (v) => ([1, 10, 100, 1000].includes(v) ? ms(v) : "") } }), y: ax({ grid: { display: false } }) } } });
    $("#cap-recovery").textContent = "Average time a service is without a route after a failure. The scale is logarithmic: each step is ten times longer.";

    chart("ch-timeline", { type: "line", data: { datasets: Object.entries(c.timeline.series).map(([k, pts]) => ({
        label: DESIGNS[k].name, data: pts.map((p) => ({ x: p.t, y: p.critical })), borderColor: DESIGNS[k].color,
        borderWidth: k === "resilient" ? 2.4 : 1.4, pointRadius: 0, stepped: true })) },
      options: { maintainAspectRatio: false, interaction: { mode: "nearest", axis: "x", intersect: false }, plugins: { legend: legendBottom },
        scales: { x: ax({ type: "linear", grid: { display: false }, ticks: { callback: (v) => v + " s" } }), y: ax({ min: 0, title: { display: true, text: "Emergency traffic (Mbit/s)" } }) } } });
    $("#cap-timeline").textContent = "Emergency traffic carried, second by second, in one earthquake run. Our line stays flat because traffic moved before the hit.";

    chart("ch-stress", { type: "line", data: { labels: c.stress.loads.map((l) => l + "%"), datasets: Object.entries(c.stress.series).map(([k, v]) => ({
        label: DESIGNS[k].name, data: v, borderColor: DESIGNS[k].color, backgroundColor: DESIGNS[k].color, borderWidth: k === "resilient" ? 2.4 : 1.4, pointRadius: 2,
        borderDash: k === "failover" ? [5, 4] : [] })) },
      options: { maintainAspectRatio: false, plugins: { legend: legendBottom },
        scales: { x: ax({ grid: { display: false }, title: { display: true, text: "Traffic, % of normal" } }), y: ax({ suggestedMin: 60, max: 100, ticks: { callback: (v) => v + "%" } }) } } });
    const st = c.stress.series, last = c.stress.loads.length - 1;
    $("#cap-stress").textContent = `Emergency traffic delivered as total traffic grows (earthquake and power outage). Without emergency-first lanes the ${DESIGNS.reactive.name.toLowerCase()} drops to ${fmt(st.reactive[last])}%; designs with them stay level.`;

    chart("ch-learn", { type: "line", data: { labels: c.learning.episodes, datasets: [
        { label: "Learning router", data: c.learning.gap, borderColor: DESIGNS.rl.color, borderWidth: 2.2, pointRadius: 0 },
        { label: "Shortest-cable routing", data: c.learning.episodes.map(() => c.learning.dijkstra_gap), borderColor: DESIGNS.reactive.color, borderDash: [5, 4], borderWidth: 1.4, pointRadius: 0 }] },
      options: { maintainAspectRatio: false, plugins: { legend: legendBottom },
        scales: { x: ax({ grid: { display: false }, title: { display: true, text: "Practice rounds per destination" }, ticks: { maxTicksLimit: 7 } }), y: ax({ min: 0, ticks: { callback: (v) => v + "%" } }) } } });
    $("#cap-learn").textContent = `How much worse the chosen routes are than the best possible, in the flood, where one cable silently loses traffic. ` +
      (c.learning.converged_at ? `The learning router finds the best routes after ${c.learning.converged_at} rounds; ` : "") +
      `shortest-cable routing stays ${fmt(c.learning.dijkstra_gap)}% worse.`;
  }

  // ---------------------------------------------------------------- inside a switch
  let ofSel = "s1";
  function buildOFMap() {
    const m = $("#of-map");
    meta.links.forEach(([a, b]) => mk("line", { x1: meta.sw[a].x, y1: meta.sw[a].y, x2: meta.sw[b].x, y2: meta.sw[b].y, "data-l": a + "-" + b }, m));
    Object.entries(meta.sw).forEach(([id, p]) => {
      const g = mk("g", { class: "sw", transform: `translate(${p.x},${p.y})`, "data-id": id, tabindex: 0, role: "button", "aria-label": `Switch ${id}` }, m);
      mk("circle", { r: 24 }, g); mk("text", {}, g).textContent = id;
      const pick = () => { ofSel = id; refreshOF(); };
      g.addEventListener("click", pick);
      g.addEventListener("keydown", (e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), pick()));
    });
  }
  function refreshOF() {
    if (!meta) return;
    api("/api/flowtables").then((all) => {
      const t = all[ofSel];
      $$("#of-map .sw").forEach((g) => { g.classList.toggle("sel", g.dataset.id === ofSel); g.classList.toggle("down", !!(all[g.dataset.id] && !all[g.dataset.id].up)); });
      if (snap) $$("#of-map line").forEach((l) => { const x = snap.links.find((k) => k.a + "-" + k.b === l.dataset.l || k.b + "-" + k.a === l.dataset.l); l.classList.toggle("down", !!(x && !x.up)); });
      if (!t) { $("#of-head").textContent = "No instructions reported yet"; $("#groups").innerHTML = ""; return; }
      $("#of-head").innerHTML = !t.up ? `Switch ${ofSel} (${t.label}) is broken, so it has no instructions`
        : `Switch ${ofSel} (${t.label}) holds <em>${plural(t.groups.length, "backup route")}</em> and ${plural(t.flows.length, "rule")}`;
      $("#dev-dpid").textContent = t.dpid ? "· " + t.dpid : "";
      const portUp = Object.fromEntries((t.ports || []).map((p) => [p.port, p.up]));
      $("#ports").innerHTML = (t.ports || []).map((p) => `<tr><td class="mono">${p.port}</td><td>${p.peer}</td><td class="num">${fmt(p.tx)}</td><td class="${p.up ? "" : "down"}">${p.up ? "OK" : "Broken"}</td></tr>`).join("");
      $("#groups").innerHTML = t.groups.length ? t.groups.map((g) => {
        const live = g.buckets.findIndex((b) => portUp[b.watch_port] !== false);
        const fl = snap && snap.flows.find((x) => x.id === g.flow);
        return `<div class="group"><b>${fl ? fl.name : "Backup group " + g.group_id}</b>` +
          g.buckets.map((b, i) => {
            const dead = portUp[b.watch_port] === false;
            return `<div class="bucket"><span>${i ? "Backup" : "Main"} route: out of port ${b.watch_port}</span><span class="tag ${dead ? "dead" : i === live ? "live" : ""}">${dead ? "cable broken" : i === live ? "in use" : "standing by"}</span></div>`;
          }).join("") + "</div>";
      }).join("") : `<p class="muted small">No backup routes here: instant backups are turned off, or no protected route passes through this switch.</p>`;
      $("#flows").innerHTML = t.flows.length ? t.flows.map((e) => `<tr><td>${e.name}<div class="sub">${e.role === "primary" ? "main route" : e.role === "detour" ? "backup route" : e.role}</div></td>
        <td><code>from port ${e.match.in_port}<br>${e.match.ipv4_src} → ${e.match.ipv4_dst}</code></td>
        <td><code>${e.actions.join("<br>")}</code></td><td class="num">${(e.packets || 0).toLocaleString()}</td></tr>`).join("")
        : `<tr><td colspan="4" class="muted">No rules on this switch.</td></tr>`;
    });
  }
  setInterval(() => tab === "how" && refreshOF(), 1500);

  // ---------------------------------------------------------------- toast + boot
  let tt;
  function toast(text, action, fn) {
    $("#toast-text").textContent = text; $("#toast-btn").textContent = action;
    $("#toast-btn").onclick = () => { $("#toast").hidden = true; fn(); };
    $("#toast").hidden = false; clearTimeout(tt); tt = setTimeout(() => ($("#toast").hidden = true), 8000);
  }
  showTab(location.hash.slice(1) || "overview", false);
  if (document.fonts) document.fonts.ready.then(moveLine);
  api("/api/meta").then((m) => {
    meta = m; buildDisasters(); buildOFMap();
    if (tab === "how") refreshOF();
    if (bench) renderOverview(bench);
  });
  connect();
  pollBench.shown = true;
  pollBench();
  // the "services moved" row needs the live service count; redraw once the first state arrives
  const waitSnap = setInterval(() => { if (snap && bench && meta) { renderOverview(bench); clearInterval(waitSnap); } }, 300);
})();
