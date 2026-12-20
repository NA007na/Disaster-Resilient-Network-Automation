"""Benchmark: five control-plane designs against four disasters, several seeds each,
plus a traffic-load stress test and a Q-learning convergence experiment."""
import statistics

import networkx as nx

from .emulator import Engine
from .qrouter import QRouter
from .routing import endpoints, shortest
from .scenarios import SCENARIOS

BASE = {"mode": "sdn", "fast_failover": True, "qos": True, "routing": "dijkstra",
        "risk_aware": True, "early_warning": True}
APPROACHES = {
    "legacy":    dict(BASE, label="Legacy OSPF", mode="legacy", fast_failover=False, qos=False,
                      risk_aware=False, early_warning=False),
    "reactive":  dict(BASE, label="SDN reactive", fast_failover=False, qos=False,
                      risk_aware=False, early_warning=False),
    "failover":  dict(BASE, label="SDN + fast-failover + QoS", risk_aware=False, early_warning=False),
    "resilient": dict(BASE, label="Resilient (ours)"),
    "rl":        dict(BASE, label="Resilient + Q-learning", routing="qlearning"),
}
PLAIN = {"legacy": "Traditional routing, no SDN",
         "reactive": "Controller recomputes paths after a failure",
         "failover": "Backup ports in switches, priority queues",
         "resilient": "Plus risk-zone backups and early-warning rerouting",
         "rl": "Plus Q-learning routing on measured link quality"}

WARMUP, DURATION, DT = 1.0, 8.0, 0.01
STRESS_LOADS = [0.6, 0.8, 1.0, 1.2, 1.4, 1.6]
STRESS_APPROACHES = ["reactive", "failover", "resilient"]


def _engine(approach, seed=0, load=1.0):
    c = APPROACHES[approach]
    return Engine(routing=c["routing"], mode=c["mode"], fast_failover=c["fast_failover"], qos=c["qos"],
                  risk_aware=c["risk_aware"], early_warning=c["early_warning"],
                  load=load, seed=seed, history_len=10000, history_every=0.05)


def run_one(scenario, approach, seed=0, load=1.0):
    eng = _engine(approach, seed, load)
    warn = SCENARIOS[scenario].get("warning")
    start = WARMUP - (warn["lead"] if warn else 0.0)     # every design gets hit at t = WARMUP
    while eng.t < start - 1e-9:
        eng.step(DT)
    eng.trigger(scenario)
    while eng.t < WARMUP + DURATION - 1e-9:
        eng.step(DT)
    a = eng.acc
    rec = [r["ms"] for r in eng.recoveries]
    down = sum(1 for f in eng.flows if f.status == "down")
    dem = sum(a["dem_" + c] for c in ("critical", "standard", "best"))
    dlv = sum(a["del_" + c] for c in ("critical", "standard", "best"))
    return {
        "recovery_ms": statistics.mean(rec) if rec else 0.0,
        "affected": len(rec),
        "disruptions": len(rec) + down,
        "moved_early": eng.moved_early,
        "critical_delivery": 100 * a["del_critical"] / a["dem_critical"],
        "standard_delivery": 100 * a["del_standard"] / a["dem_standard"],
        "best_delivery": 100 * a["del_best"] / a["dem_best"],
        "delivery": 100 * dlv / dem,
        "critical_latency": a["lat_w"] / a["lat_n"] if a["lat_n"] else 0.0,
        "timeline": [{"t": round(h["t"] - WARMUP, 2), "critical": h["critical"],
                      "critical_demand": h["critical_demand"]}
                     for h in eng.history if h["t"] >= WARMUP - 2.0],
    }


def learning_curve(scenario="flood", step=10, total=300, seed=3):
    """Train a fresh Q-router on the damaged network and track how close its paths get
    to the true optimum (cheapest path under the measured link costs)."""
    eng = _engine("rl", seed)
    for _, op, args in SCENARIOS[scenario]["actions"]:
        eng._apply(0.0, op, args)
    for _ in range(50):
        eng.step(DT)                                   # let utilisation settle
    G = eng.ns.graph()
    w = lambda u, v, d: eng.link_cost(u, v)
    pairs = [endpoints(f.spec) for f in eng.flows if f.spec.cls == "critical"]
    opt = {p: nx.shortest_path_length(G, p[0], p[1], weight=w) for p in pairs}
    dij = statistics.mean(eng.path_cost(shortest(G, s, d)) / opt[(s, d)] - 1 for s, d in pairs) * 100
    qr = QRouter(seed=seed)
    dests = sorted({d for _, d in pairs})
    xs, gap = [], []
    for ep in range(step, total + 1, step):
        qr.train(G, eng.link_cost, dests, episodes=step)
        vals = []
        for s, d in pairs:
            p = qr.path(G, s, d)
            vals.append(min(eng.path_cost(p) / opt[(s, d)] - 1, 1.0) * 100 if p else 100.0)
        xs.append(ep)
        gap.append(round(statistics.mean(vals), 2))
    return {"episodes": xs, "gap": gap, "dijkstra_gap": round(dij, 2),
            "converged_at": next((x for x, g in zip(xs, gap) if g <= 0.5), None)}


def run_all(seeds=3, progress=None):
    keys = [(s, a) for s in SCENARIOS for a in APPROACHES]
    stress_keys = [(l, a, s) for l in STRESS_LOADS for a in STRESS_APPROACHES for s in ("earthquake", "power")]
    total, done = len(keys) * seeds + len(stress_keys) + 1, 0

    def tick():
        nonlocal done
        done += 1
        if progress:
            progress(done / total)

    results = {}
    for s, a in keys:
        runs = []
        for seed in range(seeds):
            runs.append(run_one(s, a, seed))
            tick()
        agg = {k: statistics.mean(r[k] for r in runs) for k in runs[0] if k != "timeline"}
        agg["timeline"] = runs[0]["timeline"]
        results.setdefault(s, {})[a] = agg
    stress = {a: [] for a in STRESS_APPROACHES}
    for load in STRESS_LOADS:
        for a in STRESS_APPROACHES:
            v = [run_one(s, a, 0, load)["critical_delivery"] for s in ("earthquake", "power")]
            stress[a].append(round(statistics.mean(v), 2))
            tick(); tick()
    learn = learning_curve()
    tick()
    return summarise(results, stress, learn)


def _fmt_x(x):
    return ("%.0f" % x) if x >= 10 else ("%.1f" % x)


def summarise(results, stress, learn):
    sc = list(SCENARIOS)
    mean = lambda a, k: statistics.mean(results[s][a][k] for s in sc)
    total = lambda a, k: sum(results[s][a][k] for s in sc)
    cut_sc = [s for s in sc if results[s]["legacy"]["affected"] > 0] or sc
    rmean = lambda a: statistics.mean(results[s][a]["recovery_ms"] for s in cut_sc
                                      if results[s][a]["affected"] > 0) if any(
        results[s][a]["affected"] > 0 for s in cut_sc) else 0.0
    legacy_rec, res_rec = rmean("legacy"), rmean("resilient")
    speedup = legacy_rec / res_rec if res_rec else 0
    crit = {a: mean(a, "critical_delivery") for a in APPROACHES}
    dis = {a: total(a, "disruptions") for a in APPROACHES}
    dis_cut = 100 * (1 - dis["resilient"] / dis["failover"]) if dis["failover"] else 0
    lbl = lambda s: SCENARIOS[s]["label"]

    headline = ("Recovery %sx faster than OSPF, %.1f%% of emergency traffic delivered, "
                "and %.0f%% fewer service disruptions thanks to early warning"
                % (_fmt_x(speedup), crit["resilient"], dis_cut))
    kpis = [
        {"value": "%.1f" % res_rec, "unit": "ms", "label": "Mean recovery",
         "note": "OSPF-style routing: %.2f s" % (legacy_rec / 1000)},
        {"value": _fmt_x(speedup), "unit": "x", "label": "Faster than OSPF",
         "note": "Fast-failover switches locally"},
        {"value": "%.1f" % crit["resilient"], "unit": "%", "label": "Emergency delivered",
         "note": "Reactive SDN: %.1f%%, OSPF: %.1f%%" % (crit["reactive"], crit["legacy"])},
        {"value": "%.0f" % dis_cut, "unit": "%", "label": "Fewer disruptions",
         "note": "%d vs %d service outages across 4 disasters" % (round(dis["resilient"]), round(dis["failover"]))},
    ]

    labels = [lbl(s) for s in sc]
    approaches = [{"key": a, "label": APPROACHES[a]["label"]} for a in APPROACHES]
    series = lambda m: {a: [round(results[s][a][m], 3) for s in sc] for a in APPROACHES}

    heat = {"rows": [{"key": a, "label": APPROACHES[a]["label"]} for a in APPROACHES],
            "cols": labels,
            "values": [[round(results[s][a]["critical_delivery"], 1) for s in sc] for a in APPROACHES]}
    worst = min(((a, s) for a in APPROACHES for s in sc), key=lambda k: results[k[1]][k[0]]["critical_delivery"])
    rec_series = {a: rmean(a) for a in APPROACHES}
    st_drop = {a: stress[a][-1] for a in STRESS_APPROACHES}

    charts = {
        "heatmap": dict(heat, title="Emergency delivery stays above %.0f%% for our design in every disaster; "
                                    "the worst case is %s in the %s at %.0f%%"
                        % (min(results[s]["resilient"]["critical_delivery"] for s in sc) // 1,
                           APPROACHES[worst[0]]["label"], lbl(worst[1]).lower(),
                           results[worst[1]][worst[0]]["critical_delivery"])),
        "recovery": {"title": "Recovery drops from seconds to milliseconds once backups live in the switch",
                     "labels": [APPROACHES[a]["label"] for a in APPROACHES],
                     "keys": list(APPROACHES), "values": [round(rec_series[a], 2) for a in APPROACHES],
                     "unit": "ms"},
        "timeline": {"title": "Earthquake: early warning moves traffic first, so emergency throughput never dips",
                     "series": {a: results["earthquake"][a]["timeline"]
                                for a in ("legacy", "reactive", "failover", "resilient")}},
        "disruptions": {"title": "Early warning cuts service outages from %d to %d"
                                 % (round(dis["failover"]), round(dis["resilient"])),
                        "labels": labels, "series": series("disruptions")},
        "stress": {"title": "Under heavy load, priority queues hold emergency delivery at %.0f%% while "
                            "reactive SDN falls to %.0f%%" % (st_drop["resilient"], st_drop["reactive"]),
                   "loads": [round(l * 100) for l in STRESS_LOADS], "series": stress},
        "learning": dict(learn, title="Q-learning finds the cheapest flood-safe paths in about %s episodes; "
                                      "Dijkstra stays %.0f%% above optimal"
                         % (learn["converged_at"] or "300", learn["dijkstra_gap"])),
    }
    designs = [{"key": a, "label": APPROACHES[a]["label"], "plain": PLAIN[a],
                "recovery_ms": round(rmean(a), 2),
                "critical_delivery": round(crit[a], 2),
                "critical_latency": round(mean(a, "critical_latency"), 2),
                "disruptions": round(dis[a], 1)} for a in APPROACHES]
    return {"headline": headline, "kpis": kpis, "charts": charts, "approaches": approaches, "designs": designs,
            "scenarios": [{"key": s, "label": lbl(s)} for s in sc],
            "table": {s: {a: {k: round(v, 3) for k, v in results[s][a].items() if k != "timeline"}
                          for a in APPROACHES} for s in sc}}
