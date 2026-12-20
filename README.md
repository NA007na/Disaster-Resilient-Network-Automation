# Disaster Resilient Network Automation

An SDN controller for a city network that **sees the disaster coming and routes around it**. When an earthquake warning, flood forecast or grid alert arrives, it moves traffic out of the risk zone before impact. If something still breaks, backup ports already installed in the switches take over in milliseconds. Hospitals, fire crews and relief camps get priority throughout.

Everything runs in a built-in Python emulator with a web dashboard, so it works on Windows, macOS or Linux with no Mininet or admin rights.

![Earthquake warning: traffic leaves the risk zone before impact](docs/images/warning.png)

## Quick start

### Run in your browser (no install)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/NA007na/Disaster-Resilient-Network-Automation?quickstart=1)

Click the button, then **Create codespace**. After about a minute the requirements are installed, the dashboard starts on its own, and a browser tab opens with it. If no tab opens, go to the **Ports** tab and click the globe icon next to port 8000. Stop the codespace when you're done (github.com/codespaces → **…** → **Stop**) so it doesn't use up your free hours.

### Run on your own computer

Needs **Python 3.10+** (and internet on the first run to install packages).

```bash
git clone https://github.com/NA007na/Disaster-Resilient-Network-Automation.git
cd Disaster-Resilient-Network-Automation

# macOS / Linux
bash scripts/run_dashboard.sh

# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\run_dashboard.ps1
```

The script creates `.venv`, installs `requirements.txt` and opens **http://localhost:8000**. Pass another port if 8000 is busy (`bash scripts/run_dashboard.sh 8001` or `-Port 8001`).

Manual install:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip
.venv/bin/python -m uvicorn dashboard.server:app --port 8000
```

**Two-minute demo:** on **Live demo**, pick **Earthquake** and press **Start disaster**. Traffic leaves the danger area during the warning and nothing is cut. Then open **Change the network**, turn **Early warning** off and run it again to watch the backups take over. **Reset** restores everything.

## How it works

![Architecture](docs/architecture.svg)

1. **Proactive paths.** 9 service flows are routed across a 9-switch "wheel": a core switch plus a ring of edge switches.
2. **Risk zones (SRLGs).** Three zones share a risk: the central fault line, the southern floodplain and the east substation.
3. **Fast-failover backups.** Each hop gets a pre-installed OpenFlow 1.3 fast-failover detour that avoids the same risk zone, so a switch recovers on its own without asking the controller.
4. **Early warning.** A warning makes links in its zone expensive (+200 ms), and flows move out make-before-break before the disaster hits.
5. **Priority queues.** Emergency > standard > best effort, so emergency traffic survives congestion.
6. **Q-learning (optional).** Learns link costs from measured delay, load and loss, and routes around links that are up but lossy.

| Disaster | Warning | What fails |
|---|---|---|
| Earthquake | 3 s seismic alert | Core switch `s5` and link `s2–s3` |
| Flood | 3 s flood forecast | Two southern links cut, two lossy |
| Power outage | 2 s grid alert | Links on the east substation side |
| Cascade | none | Four links fail 1.5 s apart |

## Results

4 disasters × 5 designs × 3 runs (re-run it from the **Results** tab; saved in [docs/benchmark_results.json](docs/benchmark_results.json)).

| Design | Recovery | Emergency delivered | Service outages |
|---|---|---|---|
| Legacy OSPF | 2.79 s | 75.2% | 20 |
| SDN, reactive controller | 13.7 ms | 91.1% | 20 |
| SDN + fast-failover + QoS | 6.2 ms | 99.3% | 20 |
| **Ours: + risk zones + early warning** | **2.0 ms** | **99.3%** | **4** |
| Ours + Q-learning | 2.0 ms | 99.9% | 4 |

The 4 remaining outages are all in the cascade, which has no warning. Path computation and learning are timed for real; failure-detection timers are modelled (OSPF dead timer 2–3 s, PortStatus 5–15 ms, fast-failover 1–3 ms). Details are in the [project report](docs/REPORT.md).

| Overview | Live demo |
|---|---|
| ![Overview](docs/screenshots/ui-overview.jpg) | ![Live demo](docs/screenshots/ui-live-demo.jpg) |
| **How it works** | **Results** |
| ![How it works](docs/screenshots/ui-how-it-works.jpg) | ![Results](docs/screenshots/ui-results.jpg) |

## Project layout

```
core/        topology + risk zones, routing + failover compiler, Q-learning, emulator, benchmark
dashboard/   FastAPI backend (server.py) and web UI (static/)
scripts/     one-command launchers for the dashboard
tests/       unit tests:  python -m unittest discover tests
docs/        report, architecture diagram, images, saved benchmark
```

## Course

MCN331TA, Network Automation and Software Defined Networks (M.Tech). Covers centralized vs distributed control and convergence (Unit I), OpenFlow 1.3 groups and queues (Unit II), API-driven automation (Unit III), city-scale use cases with SRLGs (Unit IV) and reinforcement-learning routing (Unit V).

*Simplified from [Gyrusk/Disaster-Resilient-Network-Automation](https://github.com/Gyrusk/Disaster-Resilient-Network-Automation), which also has a live Mininet + os-ken mode.*
