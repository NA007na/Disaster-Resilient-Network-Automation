"""Discrete-time network emulator.

Runs the same routing, fast-failover and Q-learning code as the real
controller, against a fluid traffic model of the topology. It lets the whole
project run (and be benchmarked) on any laptop.

What is measured and what is modelled
-------------------------------------
* Path computation and Q-learning training times are measured for real.
* Failure detection and rule installation use timing models from the
  literature, stated below, because there is no physical hardware here:
    - Legacy distributed routing (OSPF-like): hello 1 s / dead 3 s, so a
      failure is noticed after 2-3 s, plus ~250 ms SPF and FIB update.
    - SDN reactive: OpenFlow PortStatus reaches the controller in 5-15 ms,
      then measured compute time, a 2 ms FlowMod round trip and 0.4 ms per
      switch updated.
    - SDN fast-failover groups: the switch swaps to its pre-installed backup
      bucket locally in 0.8-3 ms, with no controller round trip.
* Bandwidth is shared per link with strict priority queues when QoS is on
  (emergency, then standard, then best effort) or proportionally when off.
"""
import math
import random
import time
from collections import defaultdict, deque

from .netstate import NetState
from .qrouter import QRouter
from .routing import compile_tables, detours, endpoints, host_path, shortest
from .scenarios import SCENARIOS
from .topology import HOSTS, PORTS, SWITCH_ZONES, SWITCHES, ZONES, link_id, link_zones
from .traffic import CLASS_ORDER, CLASSES, FLOWS

LEGACY_DETECT = (2.0, 3.0)
LEGACY_SPF = 0.25
PORT_STATUS = (0.005, 0.015)
FLOW_MOD_RTT = 0.002
PER_SWITCH_INSTALL = 0.0004
FF_SWITCHOVER = (0.0008, 0.003)
LOSS_PENALTY_MS = 400.0
QL_PERIOD = 1.0
HYSTERESIS = 0.85
RISK_PENALTY_MS = 200.0     # extra cost on links in a zone under early warning

INF = math.inf


def queue_ms(rho):
    """Queueing delay (ms) on a link at offered load rho (M/M/1 shape, bounded buffer)."""
    if rho >= 1.0:
        return 30.0
    rho = max(0.0, rho)
    return min(30.0, 0.8 * rho / (1.0 - rho))


class FlowState:
    def __init__(self, spec):
        self.spec = spec
        self.path = None
        self.dets = {}
        self.out_from = -1.0
        self.out_until = -1.0
        self.status = "ok"
        self.method = "initial route"
        self.rate = 0.0
        self.delivered = 0.0
        self.latency = 0.0
        self.down_since = None
        self.delivered_mbit = 0.0


class Engine:
    def __init__(self, routing="dijkstra", mode="sdn", fast_failover=True, qos=True,
                 load=1.0, seed=7, history_len=240, history_every=0.25,
                 risk_aware=True, early_warning=True):
        self.cfg = {"routing": routing, "mode": mode, "fast_failover": fast_failover,
                    "qos": qos, "load": load, "risk_aware": risk_aware, "early_warning": early_warning}
        self.risk = None                # zone under an active early warning
        self.impact_t = None
        self.warning = None
        self.moved_early = 0
        self.rng = random.Random(seed)
        self.t = 0.0
        self.ns = NetState()
        self.flows = [FlowState(f) for f in FLOWS]
        self.qr = QRouter(seed=seed)
        self.events = deque(maxlen=150)
        self.history = deque(maxlen=history_len)
        self.history_every = history_every
        self._next_hist = 0.0
        self.recoveries = []
        self.pending = []
        self.scenario = None
        self.scenario_t = None
        self.offered = {}               # directed hop -> offered load / capacity
        self.util = {}                  # directed hop -> carried load / capacity
        self._next_learn = QL_PERIOD
        self.tables = {}
        self.acc = defaultdict(float)   # accumulators for benchmarks
        self.last_compute_ms = 0.0
        if self._ql():
            self.qr.train(self._graph(), self.link_cost, self._dests(), episodes=300)
        self._route_all()
        self.log("info", "Controller up, %d flows installed" % len(self.flows))

    # ---- helpers -------------------------------------------------------
    def _ql(self):
        return self.cfg["routing"] == "qlearning" and self.cfg["mode"] == "sdn"

    def _dests(self):
        return sorted({endpoints(f.spec)[1] for f in self.flows}, key=lambda s: int(s[1:]))

    def demand(self, fs):
        return fs.spec.mbps * self.cfg["load"]

    def log(self, kind, text, at=None):
        self.events.appendleft({"t": round(self.t if at is None else at, 3), "kind": kind, "text": text})

    def _risky(self, a, b):
        z = self.risk
        return bool(z) and (z in link_zones(a, b) or z in SWITCH_ZONES[a] or z in SWITCH_ZONES[b])

    def _graph(self):
        """Routing graph. Under an early warning, links in the threatened zone get a
        large cost, so paths leave the zone whenever another way exists."""
        G = self.ns.graph()
        if self.risk:
            for a, b, d in G.edges(data=True):
                if self._risky(a, b):
                    d["delay"] += RISK_PENALTY_MS
        return G

    def _dets(self, G, path):
        aware = self.cfg["risk_aware"] and self.cfg["mode"] == "sdn"
        return detours(G, path, risk_aware=aware)

    def link_cost(self, a, b):
        L = self.ns.link(a, b)
        return (L["delay"] * L["delay_mult"]
                + queue_ms(min(self.offered.get((a, b), 0.0), 0.95))
                + L["loss"] * LOSS_PENALTY_MS
                + (RISK_PENALTY_MS if self._risky(a, b) else 0.0))

    def path_cost(self, path):
        return sum(self.link_cost(a, b) for a, b in zip(path, path[1:]))

    def _compute(self, spec, G):
        s, d = endpoints(spec)
        if self._ql():
            p = self.qr.path(G, s, d)
            if p:
                return p
        return shortest(G, s, d)

    def _route_all(self):
        G = self._graph()
        for fs in self.flows:
            fs.path = self._compute(fs.spec, G)
            fs.dets = self._dets(G, fs.path) if fs.path else {}
        self._compile()

    def _compile(self):
        self.tables = compile_tables([(fs.spec, fs.path, fs.dets) for fs in self.flows],
                                     self.cfg["fast_failover"] and self.cfg["mode"] == "sdn",
                                     self.cfg["qos"])

    # ---- configuration -------------------------------------------------
    def configure(self, **kw):
        changed = {k: v for k, v in kw.items() if k in self.cfg and v is not None and self.cfg[k] != v}
        self.cfg.update(changed)
        if not changed:
            return
        if "risk_aware" in changed:
            G = self._graph()
            for fs in self.flows:
                if fs.path:
                    fs.dets = self._dets(G, fs.path)
        if "routing" in changed or "mode" in changed:
            if self._ql():
                self.qr.train(self._graph(), self.link_cost, self._dests(), episodes=300)
                self.log("info", "Q-learning router trained in %.0f ms" % self.qr.last_train_ms)
            self._optimize(self.t, reason="routing changed")
        self._compile()
        names = {"routing": "Routing", "mode": "Control plane", "fast_failover": "Fast-failover",
                 "qos": "QoS queues", "load": "Traffic load",
                 "risk_aware": "Risk-zone backup paths", "early_warning": "Early warning response"}
        for k, v in changed.items():
            val = ("on" if v else "off") if isinstance(v, bool) else (
                "%d%%" % round(v * 100) if k == "load" else str(v))
            self.log("info", "%s set to %s" % (names[k], val))

    # ---- disasters -----------------------------------------------------
    def _proactive(self):
        return self.cfg["early_warning"] and self.cfg["mode"] == "sdn"

    def trigger(self, name):
        """Start a disaster. If it has an early warning, impact comes `lead` seconds later
        for every design; only designs with early warning enabled act on it."""
        sc = SCENARIOS[name]
        warn = sc.get("warning")
        lead = warn["lead"] if warn else 0.0
        self.scenario, self.scenario_t = name, self.t
        self.impact_t = self.t + lead
        self.recoveries = []
        self.moved_early = 0
        self.warning = dict(warn, zone=sc["zone"]) if warn else None
        if warn:
            self.log("warn", "%s: %s impact in %.0f s" % (warn["label"], sc["label"].lower(), lead))
            if self._proactive():
                self.risk = sc["zone"]
                if self._ql():
                    self.qr.train(self._graph(), self.link_cost, self._dests(), episodes=120)
                self.moved_early = self._optimize(self.t, reason="early warning")
        self.pending.append((self.impact_t, "impact", (sc["label"],)))
        for delay, op, args in sc["actions"]:
            self.pending.append((self.impact_t + delay, op, args))
        self.pending.sort(key=lambda e: e[0])

    def restore(self):
        self.pending = [p for p in self.pending if p[1] == "optimize"]
        self.ns.restore_all()
        self.risk, self.warning, self.impact_t = None, None, None
        self.log("ok", "Network restored, all links and switches back up")
        self._on_change(self.t)
        self._optimize(self.t, reason="restore")
        self.scenario = None
        self.recoveries = []

    def toggle_link(self, a, b):
        L = self.ns.link(a, b)
        if L["up"] and L["loss"] == 0:
            self._apply(self.t, "fail_link", (a, b))
        else:
            L["up"], L["loss"], L["delay_mult"] = True, 0.0, 1.0
            self.log("ok", "Link %s-%s repaired" % (a, b))
            self._on_change(self.t)
            self._optimize(self.t, reason="repair")

    def toggle_switch(self, s):
        if self.ns.switch_up[s]:
            self._apply(self.t, "fail_switch", (s,))
        else:
            self.ns.set_switch(s, True)
            self.log("ok", "Switch %s repaired" % s)
            self._on_change(self.t)
            self._optimize(self.t, reason="repair")

    def _apply(self, at, op, args):
        if op == "fail_switch":
            s = args[0]
            if not self.ns.switch_up[s]:
                return
            self.ns.set_switch(s, False)
            self.log("fail", "Switch %s (%s) failed" % (s, SWITCHES[s]["label"]), at)
        elif op == "fail_link":
            a, b = args
            if not self.ns.link(a, b)["up"]:
                return
            self.ns.set_link(a, b, False)
            self.log("fail", "Link %s-%s cut" % (a, b), at)
        elif op == "degrade_link":
            a, b, loss, mult = args
            self.ns.degrade_link(a, b, loss, mult)
            self.log("warn", "Link %s-%s degraded, %d%% loss" % (a, b, round(loss * 100)), at)
        elif op == "optimize":
            self._optimize(at, reason=args[0])
            return
        elif op == "impact":
            self.log("fail", "%s strikes" % args[0], at)
            return
        self._on_change(at)

    def _on_change(self, at):
        """React to a topology change: fast-failover, controller reroute, or legacy reconvergence."""
        t0 = time.perf_counter()
        G = self._graph()
        if self._ql():
            self.qr.train(G, self.link_cost, self._dests(), episodes=60)
        self.last_compute_ms = (time.perf_counter() - t0) * 1000
        mode, ff = self.cfg["mode"], self.cfg["fast_failover"]
        need_opt = False
        for fs in self.flows:
            if fs.path and self.ns.path_usable(fs.path):
                continue
            c0 = time.perf_counter()
            new = self._compute(fs.spec, G)
            compute_ms = self.last_compute_ms + (time.perf_counter() - c0) * 1000
            name = fs.spec.name
            if new is None:
                if fs.status != "down":
                    fs.status, fs.path, fs.dets = "down", None, {}
                    fs.down_since, fs.out_from, fs.out_until = at, at, INF
                    fs.method = "no path"
                    iso = [HOSTS[h]["label"] for h in (fs.spec.src, fs.spec.dst)
                           if not self.ns.switch_up[HOSTS[h]["switch"]]]
                    self.log("warn", "%s: no path left%s" % (name, (", " + " and ".join(iso) + " cut off") if iso else ""), at)
                continue

            was_down = fs.status == "down"
            brk = self.ns.first_break(fs.path) if fs.path else -1
            data_path, method = new, None
            if mode == "legacy":
                dur = self.rng.uniform(*LEGACY_DETECT) + LEGACY_SPF
                method = "OSPF reconvergence"
            else:
                cand = None
                if ff and fs.path and brk in fs.dets:
                    cand = fs.path[:brk] + fs.dets[brk]
                    if not self.ns.path_usable(cand):
                        cand = None
                if cand and not was_down:
                    dur = self.rng.uniform(*FF_SWITCHOVER)
                    data_path, method = cand, "fast-failover"
                    need_opt = True
                else:
                    dur = (self.rng.uniform(*PORT_STATUS) + compute_ms / 1000.0
                           + FLOW_MOD_RTT + PER_SWITCH_INSTALL * len(new))
                    method = "controller reroute"

            if fs.out_until > at and fs.out_until != INF:      # hit again while still recovering
                fs.out_until = max(fs.out_until, at + dur)
            else:
                if not was_down:
                    fs.out_from = at
                fs.out_until = at + dur
            fs.path, fs.method, fs.status = data_path, method, "recovering"
            fs.dets = self._dets(G, data_path) if method != "fast-failover" else {}
            if was_down:
                self.log("ok", "%s: path found again after %.1f s" % (name, at - fs.down_since), at)
                fs.down_since = None
                continue
            ms = dur * 1000
            self.recoveries.append({"t": round(at, 3), "flow": fs.spec.id, "name": name,
                                    "cls": fs.spec.cls, "ms": ms, "method": method})
            where = (" at %s" % fs.path[brk]) if method == "fast-failover" and brk >= 0 else ""
            dur_txt = ("%.2f s" % dur) if dur >= 1 else ("%.1f ms" % ms)
            self.log("ok" if dur < 1 else "warn", "%s: %s%s, %s" % (name, method, where, dur_txt), at)
        if need_opt:
            # the controller hears about the failure and moves detoured flows to optimal paths
            delay = self.rng.uniform(*PORT_STATUS) + FLOW_MOD_RTT + self.last_compute_ms / 1000.0
            self.pending.append((at + delay, "optimize", ("after fast-failover",)))
            self.pending.sort(key=lambda e: e[0])
        if self._ql():
            self._optimize(at, reason="learning", quiet=True)
        self._compile()

    def _optimize(self, at, reason="", quiet=False):
        """Make-before-break move of healthy flows onto better paths (no outage)."""
        G = self._graph()
        moved = 0
        for fs in self.flows:
            if fs.status == "down" or not fs.path:
                continue
            best = self._compute(fs.spec, G)
            if best and best == fs.path:
                if fs.method == "fast-failover" or not fs.dets:
                    fs.dets = self._dets(G, best)       # re-arm the backup buckets
                    if fs.method == "fast-failover":
                        fs.method = "controller optimised"
                continue
            if not best:
                continue
            usable = self.ns.path_usable(fs.path)
            if usable and fs.method != "fast-failover" and self.path_cost(best) > HYSTERESIS * self.path_cost(fs.path):
                continue
            fs.path, fs.dets = best, self._dets(G, best)
            if fs.method == "fast-failover":
                fs.method = "controller optimised"
            moved += 1
        if moved:
            self._compile()
            if not quiet or reason == "learning":
                what = {"learning": "Q-learning moved %d flow%s to lower-cost paths",
                        "early warning": "Moved %d flow%s out of the danger zone before impact",
                        "after fast-failover": "Controller re-optimised %d detoured flow%s"}.get(
                    reason, "Re-optimised %d flow%s")
                self.log("ok" if reason == "early warning" else "info",
                         what % (moved, "" if moved == 1 else "s"), at)
        return moved

    # ---- simulation step -------------------------------------------------
    def step(self, dt):
        t0, t1 = self.t, self.t + dt
        while self.pending and self.pending[0][0] < t1:
            at, op, args = self.pending.pop(0)
            self._apply(at, op, args)
        self.t = t1
        self._allocate(t0, t1, dt)
        for fs in self.flows:
            if fs.status == "recovering" and self.t >= fs.out_until:
                fs.status = "ok"
        if self._ql() and self.t >= self._next_learn:
            self._next_learn = self.t + QL_PERIOD
            self.qr.train(self._graph(), self.link_cost, self._dests(), episodes=40)
            self._optimize(self.t, reason="learning", quiet=True)
        if self.t >= self._next_hist:
            self._next_hist = self.t + self.history_every
            self.history.append(self._history_point())

    def _allocate(self, t0, t1, dt):
        qos = self.cfg["qos"]
        groups = [[c] for c in CLASS_ORDER] if qos else [CLASS_ORDER]
        active = [fs for fs in self.flows if fs.path and fs.status != "down"]
        hops = {fs.spec.id: list(zip(fs.path, fs.path[1:])) for fs in active}
        cap = lambda h: self.ns.link(*h)["bw"]
        offered_cls = defaultdict(lambda: defaultdict(float))
        for fs in active:
            for h in hops[fs.spec.id]:
                offered_cls[h][fs.spec.cls] += self.demand(fs)
        remaining, carried = {}, defaultdict(float)
        for fs in self.flows:
            fs.rate = fs.delivered = 0.0
        for grp in groups:
            gflows = [fs for fs in active if fs.spec.cls in grp]
            off = defaultdict(float)
            for fs in gflows:
                for h in hops[fs.spec.id]:
                    off[h] += self.demand(fs)
            scale = {h: min(1.0, max(0.0, remaining.get(h, cap(h))) / o) if o > 0 else 1.0
                     for h, o in off.items()}
            for fs in gflows:
                fs.rate = self.demand(fs) * min((scale[h] for h in hops[fs.spec.id]), default=1.0)
            for fs in gflows:
                for h in hops[fs.spec.id]:
                    remaining[h] = remaining.get(h, cap(h)) - fs.rate
                    carried[h] += fs.rate

        self.offered = {h: sum(v.values()) / cap(h) for h, v in offered_cls.items()}
        self.util = {h: carried[h] / cap(h) for h in carried}
        prio = {c: i for i, c in enumerate(CLASS_ORDER)}
        for fs in self.flows:
            d = self.demand(fs)
            if fs.status == "down" or not fs.path:
                fs.latency = 0.0
            else:
                lat, survive = 0.0, 1.0
                for h in hops[fs.spec.id]:
                    L = self.ns.link(*h)
                    if qos:
                        o = sum(v for c, v in offered_cls[h].items() if prio[c] <= prio[fs.spec.cls])
                    else:
                        o = sum(offered_cls[h].values())
                    lat += L["delay"] * L["delay_mult"] + queue_ms(o / L["bw"])
                    survive *= 1.0 - L["loss"]
                fs.latency = lat + 0.1          # host access links
                overlap = max(0.0, min(t1, fs.out_until) - max(t0, fs.out_from))
                avail = 1.0 - min(1.0, overlap / dt)
                fs.delivered = fs.rate * avail * survive
            fs.delivered_mbit += fs.delivered * dt
            # benchmark accumulators (only after a disaster was triggered)
            if self.impact_t is not None and t0 >= self.impact_t - 1e-9:
                c = fs.spec.cls
                self.acc["dem_" + c] += d * dt
                self.acc["del_" + c] += fs.delivered * dt
                if c == "critical" and fs.delivered > 0:
                    self.acc["lat_w"] += fs.latency * fs.delivered * dt
                    self.acc["lat_n"] += fs.delivered * dt

    # ---- reporting -------------------------------------------------------
    def class_totals(self):
        out = {c: {"delivered": 0.0, "demand": 0.0} for c in CLASS_ORDER}
        for fs in self.flows:
            out[fs.spec.cls]["delivered"] += fs.delivered
            out[fs.spec.cls]["demand"] += self.demand(fs)
        return out

    def _history_point(self):
        ct = self.class_totals()
        crit = [fs for fs in self.flows if fs.spec.cls == "critical" and fs.delivered > 0]
        lat = sum(f.latency for f in crit) / len(crit) if crit else 0.0
        return {"t": round(self.t, 2),
                "critical": round(ct["critical"]["delivered"], 2),
                "standard": round(ct["standard"]["delivered"], 2),
                "best": round(ct["best"]["delivered"], 2),
                "critical_demand": round(ct["critical"]["demand"], 2),
                "critical_latency": round(lat, 2)}

    def snapshot(self):
        ct = self.class_totals()
        crit_flows = [fs for fs in self.flows if fs.spec.cls == "critical"]
        live_crit = [f for f in crit_flows if f.delivered > 0]
        rec = self.recoveries
        nodes = [{"id": s, "kind": "switch", "label": v["label"], "x": v["x"], "y": v["y"],
                  "up": self.ns.switch_up[s]} for s, v in SWITCHES.items()]
        nodes += [{"id": h, "kind": "host", "label": v["label"], "x": v["x"], "y": v["y"], "icon": v["kind"],
                   "switch": v["switch"], "ip": v["ip"], "up": self.ns.switch_up[v["switch"]]}
                  for h, v in HOSTS.items()]
        links = []
        for L in self.ns.links.values():
            a, b = L["a"], L["b"]
            links.append({"id": L["id"], "a": a, "b": b, "bw": L["bw"], "kind": L["kind"],
                          "up": self.ns.link_usable(a, b), "cut": not L["up"],
                          "loss": L["loss"], "degraded": L["loss"] > 0 or L["delay_mult"] > 1,
                          "util": round(max(self.util.get((a, b), 0.0), self.util.get((b, a), 0.0)), 3)})
        flows = [{"id": fs.spec.id, "name": fs.spec.name, "src": fs.spec.src, "dst": fs.spec.dst,
                  "cls": fs.spec.cls, "demand": round(self.demand(fs), 2),
                  "rate": round(fs.delivered, 2), "latency": round(fs.latency, 2),
                  "status": fs.status, "method": fs.method,
                  "path": host_path(fs.spec, fs.path) if fs.path else []} for fs in self.flows]
        return {
            "source": "emulator",
            "t": round(self.t, 2),
            "config": dict(self.cfg),
            "scenario": self.scenario,
            "scenario_label": SCENARIOS[self.scenario]["label"] if self.scenario else None,
            "zones": ZONES,
            "zone": SCENARIOS[self.scenario]["zone"] if self.scenario else None,
            "epicenter": SCENARIOS[self.scenario].get("epicenter") if self.scenario else None,
            "warning": ({"label": self.warning["label"], "zone": self.warning["zone"],
                         "impact_in": round(max(0.0, self.impact_t - self.t), 2),
                         "acted": self._proactive(), "moved": self.moved_early}
                        if self.warning and self.impact_t is not None else None),
            "nodes": nodes, "links": links, "flows": flows,
            "kpis": {
                "critical_delivery": round(100 * ct["critical"]["delivered"] / max(ct["critical"]["demand"], 1e-9), 2),
                "critical_latency": round(sum(f.latency for f in live_crit) / len(live_crit), 2) if live_crit else None,
                "last_recovery_ms": round(rec[-1]["ms"], 2) if rec else None,
                "mean_recovery_ms": round(sum(r["ms"] for r in rec) / len(rec), 2) if rec else None,
                "recovered": len(rec),
                "links_down": self.ns.links_down(), "links_total": len(self.ns.links),
                "switches_down": self.ns.switches_down(),
                "flows_ok": sum(1 for f in self.flows if f.status == "ok"),
                "flows_total": len(self.flows),
                "throughput": round(sum(v["delivered"] for v in ct.values()), 1),
            },
            "learning": {"episodes": self.qr.total_episodes,
                         "last_train_ms": round(self.qr.last_train_ms, 1)} if self._ql() else None,
            "events": list(self.events)[:40],
            "history": list(self.history),
        }

    def flow_tables(self):
        """OpenFlow tables with byte/packet counters derived from delivered traffic."""
        by_flow = {fs.spec.id: fs for fs in self.flows}
        out = {}
        for s in SWITCHES:
            tbl = self.tables.get(s, {"flows": [], "groups": []})
            rows = []
            for e in sorted(tbl["flows"], key=lambda e: (-e["priority"], e["flow"])):
                fs = by_flow[e["flow"]]
                on_path = fs.path and s in fs.path
                active = on_path and (e["role"] == "primary" or fs.method == "fast-failover")
                byts = int(fs.delivered_mbit * 125000) if active else 0
                rows.append(dict(e, name=fs.spec.name, cls=fs.spec.cls,
                                 bytes=byts, packets=byts // 1200))
            host = next((h for h, v in HOSTS.items() if v["switch"] == s), None)
            ports = [{"port": 1, "peer": HOSTS[host]["label"] if host else "-", "up": self.ns.switch_up[s],
                      "tx": round(sum(f.delivered for f in self.flows
                                      if f.path and f.path[-1] == s), 1)}] if host else []
            for (a, b), p in sorted(PORTS.items(), key=lambda kv: kv[1]):
                if a != s:
                    continue
                ports.append({"port": p, "peer": b, "up": self.ns.link_usable(a, b),
                              "tx": round(self.util.get((a, b), 0.0) * self.ns.link(a, b)["bw"], 1),
                              "util": round(self.util.get((a, b), 0.0), 3)})
            out[s] = {"flows": rows, "groups": tbl["groups"], "up": self.ns.switch_up[s],
                      "label": SWITCHES[s]["label"], "dpid": "of:%016x" % SWITCHES[s]["dpid"],
                      "ports": ports}
        return out
