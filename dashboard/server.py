"""Dashboard backend: runs the emulator in real time and serves the web UI.

Run:  python -m uvicorn dashboard.server:app --port 8000
"""
import asyncio
import json
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.emulator import Engine  # noqa: E402
from core.experiments import APPROACHES, run_all  # noqa: E402
from core.scenarios import SCENARIOS  # noqa: E402
from core.topology import LINKS, SWITCHES, ZONES  # noqa: E402

TICK, PUSH = 0.1, 0.25          # simulation step and push interval (seconds)
STATIC = Path(__file__).resolve().parent / "static"
CONFIG_KEYS = ("routing", "mode", "fast_failover", "qos", "load", "risk_aware", "early_warning")

engine = Engine()
lock = threading.Lock()
clients = set()
bench = {"running": False, "progress": 0.0, "result": None, "error": None, "started": None, "seconds": None}

# Show the saved benchmark straight away, so the Results tab is never empty.
try:
    bench["result"] = json.loads((ROOT / "docs" / "benchmark_results.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    pass


def snapshot():
    with lock:
        return engine.snapshot()


async def loop():
    """Advance the emulator and push the state to every open browser."""
    last = last_push = time.monotonic()
    while True:
        await asyncio.sleep(TICK)
        now = time.monotonic()
        with lock:
            engine.step(min(now - last, 0.5))
        last = now
        if clients and now - last_push >= PUSH:
            last_push = now
            msg = json.dumps(snapshot())
            for ws in list(clients):
                try:
                    await ws.send_text(msg)
                except Exception:  # noqa: BLE001
                    clients.discard(ws)


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(loop())
    yield
    task.cancel()


app = FastAPI(title="Disaster Resilient Network Automation", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/meta")
def meta():
    return {"scenarios": [{"key": k, "label": v["label"], "summary": v["summary"], "zone": v["zone"],
                           "warning": v.get("warning")} for k, v in SCENARIOS.items()],
            "approaches": [{"key": k, "label": v["label"]} for k, v in APPROACHES.items()],
            "zoneLabel": {k: v["label"] for k, v in ZONES.items()},
            "zoneSwitches": {k: sorted(set(v["switches"]) | {s for l in v["links"] for s in l})
                             for k, v in ZONES.items()},
            "sw": {k: {"x": v["x"], "y": v["y"], "label": v["label"]} for k, v in SWITCHES.items()},
            "links": [[a, b] for a, b, *_ in LINKS]}


@app.get("/api/state")
def state():
    return snapshot()


@app.post("/api/config")
def config(body: dict):
    changes = {k: body[k] for k in CONFIG_KEYS if k in body}
    if "load" in changes:
        changes["load"] = max(0.3, min(2.0, float(changes["load"])))
    with lock:
        engine.configure(**changes)
        return {"ok": True, "config": engine.cfg}


@app.post("/api/disaster")
def disaster(body: dict):
    name = body.get("scenario")
    if name not in SCENARIOS:
        raise HTTPException(400, "unknown scenario")
    with lock:
        engine.trigger(name)
    return {"ok": True}


@app.post("/api/restore")
def restore():
    with lock:
        engine.restore()
    return {"ok": True}


@app.post("/api/toggle")
def toggle(body: dict):
    kind = body.get("kind")
    with lock:
        if kind == "link":
            engine.toggle_link(body["a"], body["b"])
        elif kind == "switch":
            engine.toggle_switch(body["id"])
        else:
            raise HTTPException(400, "kind must be link or switch")
    return {"ok": True}


@app.get("/api/flowtables")
def flowtables():
    with lock:
        return engine.flow_tables()


def _bench_worker(seeds):
    try:
        bench["result"] = run_all(seeds=seeds, progress=lambda p: bench.__setitem__("progress", p))
    except Exception as exc:  # noqa: BLE001
        bench["error"] = repr(exc)
    finally:
        bench["running"] = False
        bench["seconds"] = round(time.time() - bench["started"], 1)


@app.post("/api/benchmark")
def start_benchmark(body: dict | None = None):
    if bench["running"]:
        return {"ok": False, "running": True}
    seeds = max(1, min(int((body or {}).get("seeds", 3)), 10))
    bench.update(running=True, progress=0.0, error=None, started=time.time(), seconds=None)
    threading.Thread(target=_bench_worker, args=(seeds,), daemon=True).start()
    return {"ok": True}


@app.get("/api/benchmark")
def benchmark_status():
    return bench


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    clients.add(sock)
    try:
        await sock.send_text(json.dumps(snapshot()))
        while True:
            await sock.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(sock)
