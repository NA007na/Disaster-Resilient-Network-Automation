# Disaster Resilient Network Automation

**Course:** MCN331TA, Network Automation and Software Defined Networks (M.Tech, Semester III)
**Component:** Experiential Learning, final submission

> **Note:** this report describes the original project, including the live Mininet / os-ken mode. The simplified repository keeps only the emulator and dashboard; the live-mode code is in the original repository (Gyrusk/Disaster-Resilient-Network-Automation).

---

## 1. Abstract

When a disaster strikes, communication links and switches fail just as hospitals, fire crews and relief camps need the network most. Traditional distributed routing (OSPF) notices a failure only after its dead timer runs out, which takes seconds, and it treats a telemedicine stream the same as residential video. This project builds a **disaster-aware, self-healing Software Defined Network** with five parts:

1. **Early-warning rerouting.** Seismic alerts, flood forecasts and grid alerts arrive seconds before the damage. The controller marks the threatened zone as risky and moves traffic out of it before impact (make-before-break).
2. **Risk-zone (SRLG) aware protection.** Links and switches that share a geographic risk are grouped into shared risk link groups. Backup paths avoid the risk zone of the element they protect, so a single disaster cannot break both.
3. **OpenFlow 1.3 fast-failover groups.** Every switch already holds a backup port for each protected hop, so traffic moves onto the backup in milliseconds without waiting for the controller.
4. **Priority queues.** Emergency traffic is marked with DSCP EF and served first when the surviving links are congested.
5. **A Q-learning router** that learns link costs from measured delay, load and loss, and so avoids links that are still up but are damaged.

A three-tab dashboard shows the city map with the network, a benchmark, and the OpenFlow rules on each switch. The same controller logic runs on the built-in emulator and, in live mode, as an os-ken controller over Mininet and Open vSwitch with real iperf traffic.

Across four disaster scenarios, the design restored traffic in **2.0 ms on average, 1378 times faster than OSPF-style reconvergence (2.79 s)**, delivered **99.3% of emergency traffic** (75.2% for OSPF), and cut service outages from 20 to 4. All 4 remaining outages are in the cascade scenario, which has no warning.

## 2. Problem statement

Design and implement an automated network control system that:

- acts on disaster early warnings before the damage arrives,
- detects link and switch failures caused by a disaster,
- keeps backup paths out of the same risk zone as the primary,
- restores connectivity for critical services faster than distributed routing,
- keeps emergency traffic flowing when the surviving capacity is not enough for everyone, and
- learns to avoid links that are degraded but still up.

## 3. Mapping to the syllabus

| Unit | Topic in the syllabus | Where it appears in this project |
|---|---|---|
| I | Centralized vs distributed control planes, convergence time, high availability | The OSPF-style baseline versus the centralised controller; recovery time is the main metric |
| II | SDN operation, controller, OpenFlow 1.0 to 1.3 (groups, multiple tables, meters, queues) | `controller/resilient_controller.py`: proactive FlowMods, **fast-failover GroupMods**, `set_queue`, PortStatus, port and flow statistics |
| III | SDN via APIs, network automation | Northbound REST and WebSocket API (`dashboard/server.py`); disasters are automated through an agent API |
| IV | SDN in service provider and carrier networks, global network view, consistent policy | Global view of a city-wide network with shared risk link groups (as carriers use for diverse routing); the same QoS policy compiled into every switch |
| V | AI-enabled SDN, reinforcement learning for routing | `core/qrouter.py`: Q-routing with measured cost |

| Course outcome | How it is shown |
|---|---|
| CO1 | Measured comparison of distributed and centralized recovery |
| CO2 | Working OpenFlow 1.3 controller with groups and queues |
| CO3 | API-driven automation, northbound interface |
| CO4 | Q-learning routing and a carrier-style use case |

## 4. Architecture

![Architecture](architecture.svg)

| Plane | Component | Role |
|---|---|---|
| Application | Dashboard (FastAPI, WebSocket, Chart.js) | Three tabs: City (map, disasters, live KPIs), Results (benchmark), OpenFlow (rules per switch) |
| Application | Disaster simulator (`core/scenarios.py`, Mininet agent) | Early warning, then timed failures: switch down, link cut, degraded link |
| Control | Resilient controller (os-ken / Ryu) | Network state, routing, protection, QoS, monitoring |
| Data | 9 Open vSwitch switches in Mininet, or the built-in emulator | Forwarding with flow tables, FF groups, htb queues |

### Topology

The topology is a **wheel**. Eight edge switches form a ring (100 Mbps, 5 ms), and a central core switch `s5` has a 200 Mbps, 2 ms spoke to each of them. In normal operation traffic takes the fast core. The earthquake scenario destroys the core and forces all traffic onto the ring, where capacity is scarce.

Seven sites are attached to the edge switches: Control Room, Hospital A, Hospital B, Fire Station, Relief Camp, Data Center and Homes. The network is drawn over a city map with three risk zones:

| Zone | Members | Disaster |
|---|---|---|
| Central fault line | switch `s5`; links `s2–s3`, `s3–s5`, `s2–s5` (and every link touching `s5`) | Earthquake |
| Southern floodplain | links `s7–s8`, `s8–s9`, `s5–s7`, `s4–s7`, `s5–s8` | Flood |
| East power substation | links `s3–s6`, `s5–s6`, `s3–s5` | Power outage | Nine flows run between them in three classes:

| Class | DSCP | Queue | Flows |
|---|---|---|---|
| Emergency | 46 (EF) | 1 | Telemedicine video, ambulance dispatch, fire crew radio, relief logistics, emergency coordination |
| Standard | 26 (AF31) | 2 | Patient records sync, supply database |
| Best effort | 0 | 3 | Residential internet, public information site |

## 5. Methods

### 5.1 Proactive paths and per-hop protection

For every flow the controller computes a primary path. For every hop `u → v` on that path it also computes a **detour** from `u` to the destination that avoids the link `u–v` and, if `v` is not the destination, the whole switch `v`. Each detour becomes an OpenFlow **fast-failover group** at `u`:

```
group 3 (type FF):
  bucket 1  watch_port=3  → output:3      primary
  bucket 2  watch_port=7  → output:7      backup
```

When port 3 loses carrier, the switch uses bucket 2 on its own, with no controller round trip. Detour entries further along the path match on `in_port`, so they never clash with the primary entries. The controller then receives the PortStatus message and moves the flows onto the globally best path, adding the new rules before it removes the old ones (make-before-break).

### 5.2 Risk-zone (SRLG) aware detours

A detour that is merely link-disjoint can still run through the same disaster area. For example, the shortest backup for `s6–s3` goes through `s5`, and both are fed by the east substation. When the protected hop belongs to the zones `Z`, every edge on the detour graph gets the cost

```
cost(a,b) = delay(a,b) + 1000 · (number of elements of (a,b) that share a zone in Z)
```

The large penalty makes the detour use as few shared-risk elements as possible, and zero when the topology allows it. A penalty is used instead of removing those elements, so that a detour still exists when every alternative shares some risk. In the power outage, plain fast-failover loses 5 services because their backups run through the same substation area; the resilient design, with risk-aware detours and early warning, loses none.

### 5.3 Early warning

Each scenario has a warning with a lead time (3 s for the earthquake and flood, 2 s for the power outage), modelled on real systems such as seismic early warning. When the warning arrives:

1. The zone is marked risky, and every risky link gets a 200 ms cost penalty (routing still uses it if there is no alternative).
2. The controller recomputes all paths and moves flows out of the zone make-before-break, including new risk-aware detours.
3. The damage arrives `lead` seconds later. Flows already outside the zone are not affected.

In live mode, the dashboard issues the warning and tells the Mininet agent to apply the damage after the lead time. The controller sees the warning in its next report to the dashboard, which happens every second, and reroutes.

### 5.4 QoS

Every flow entry starts with `set_queue:<class>`. Mininet creates an OVS `linux-htb` QoS on every port with three queues at priorities 0, 1 and 2. In the emulator the same policy is modelled as strict priority sharing of each link.

### 5.5 Q-learning routing

This is the Q-routing formulation by Boyan and Littman. `Q[d][x][y]` is the learned cost of reaching destination `d` from switch `x` through neighbour `y`:

```
Q[d][x][y] ← Q[d][x][y] + α · ( c(x,y) + min_z Q[d][y][z] − Q[d][x][y] )

c(x,y) = delay(x,y) + queueing(utilisation) + 400 ms · loss(x,y) + 200 ms · risky(x,y)
```

- Settings: α = 0.6, ε-greedy exploration with ε = 0.2, optimistic initial values.
- Training: 300 episodes per destination at start, a 60-episode warm retrain after each topology change, and 40 episodes every second after that.
- Path changes use a 15% hysteresis so that flows do not oscillate between paths.
- In live mode, loss is measured from port statistics: packets sent on one end of a link versus packets received on the other.

Plain Dijkstra only knows the configured delay. In the flood scenario it keeps Hospital B's ambulance dispatch on the short link `s5–s7`, which is losing 12% of its packets. The Q-router moves that flow to `s4–s7`.

### 5.6 Recovery-time model (emulator)

| Design | Detection | Repair |
|---|---|---|
| Legacy OSPF | dead timer, 2 to 3 s (hello 1 s, dead 3 s) | SPF and FIB update, 250 ms |
| SDN reactive | PortStatus, 5 to 15 ms | measured compute time, 2 ms FlowMod RTT, 0.4 ms per switch |
| SDN with fast-failover | loss of carrier at the switch | bucket switchover, 0.8 to 3 ms |

Path computation and Q-learning training times are measured; the detection timers are modelled. In live mode everything is measured on the real Mininet network.

## 6. Results

The benchmark ran 4 disasters × 5 designs × 3 runs in the emulator, plus a load stress test (60% to 160% of normal traffic, earthquake and power outage) and a Q-learning convergence curve. Every design gets the same warning, but only the resilient designs act on it; metrics are counted from the moment of impact. The raw data is in `docs/benchmark_results.json`.

| Design | Mean recovery | Emergency delivered | Emergency latency | Service outages |
|---|---|---|---|---|
| Legacy OSPF | 2.79 s | 75.2% | 18.0 ms | 20 |
| SDN reactive | 13.7 ms | 91.1% | 19.2 ms | 20 |
| SDN + fast-failover + QoS | 6.2 ms | 99.3% | 8.9 ms | 20 |
| **Resilient (ours)** | **2.0 ms** | **99.3%** | **9.2 ms** | **4** |
| Resilient + Q-learning | 2.0 ms | 99.9% | 9.5 ms | 4 |

Service outages per disaster:

| Design | Earthquake | Flood | Power outage | Cascade |
|---|---|---|---|---|
| Legacy, reactive, fast-failover | 11 | 0 | 5 | 4 |
| Resilient (ours) | **0** | 0 | **0** | 4 |

What the results show:

- **Early warning.** In the earthquake, all 9 flows leave the fault zone during the 3 s warning, so none is hit. The same quake causes 11 outages for every design that waits for the failure. Overall outages drop by 80%, from 20 to 4; all 4 that remain are in the cascade, which has no warning.
- **Recovery.** Fast-failover recovers 452 times faster than OSPF and 2.2 times faster than a reactive controller. With risk-aware detours, backups no longer die in the same disaster, so the resilient design averages 2.0 ms: 1378 times faster than OSPF.
- **Priority queues.** In the earthquake all traffic squeezes onto the 100 Mbps ring. Under 160% load, priority queues keep emergency delivery at 100%, while the reactive design falls to 67%.
- **Q-learning.** In the flood, Q-learning raises ambulance dispatch delivery from 97.3% to 99.8% by routing around the lossy link `s5–s7`. Dijkstra cannot see that loss. The Q-router reaches the optimal flood paths in about 90 training episodes per destination, while Dijkstra's paths stay 52% above the optimal cost.

![Results](images/results.png)

## 7. Implementation

| File | Purpose |
|---|---|
| `core/topology.py` | Topology, OpenFlow port numbers and risk zones, shared by Mininet, the controller and the emulator |
| `core/routing.py` | Dijkstra, per-hop (risk-aware) detours, flow and group table compiler |
| `core/scenarios.py` | Disasters: warning, lead time, zone and timed failures |
| `core/qrouter.py` | Q-learning router |
| `core/emulator.py` | Discrete-time emulator with fluid traffic model and priority sharing |
| `core/experiments.py` | Benchmark runner |
| `dashboard/` | FastAPI backend and the web dashboard (`city.js` draws the city map) |
| `tests/test_core.py` | Unit tests |

## 8. Limitations and future work

- Detection and installation times in the emulator are modelled from typical values; they are not measured on hardware.
- Warnings are scripted with fixed lead times, and risk zones are drawn by hand. Future work: take alerts from a real feed (for example a seismic early-warning API) and derive zones from GIS data.
- Protection covers single failures per hop. Multiple simultaneous failures fall back to controller rerouting. Future work: multi-bucket groups or segment-routing based TI-LFA.
- The controller is a single point of failure. Future work: a distributed controller cluster (ONOS or OpenDaylight) with state replication.
- Q-learning cost weights are hand-tuned. Future work: deep RL (DQN) using traffic-matrix features.

## 9. References

1. T. D. Nadeau and K. Gray, *SDN: Software Defined Networks*, O'Reilly, 2013.
2. P. Goransson and C. Black, *Software Defined Networks: A Comprehensive Approach*, Morgan Kaufmann, 2014.
3. F. Hu (ed.), *Network Innovation through OpenFlow and SDN*, CRC Press, 2014.
4. Open Networking Foundation, *OpenFlow Switch Specification 1.3.5*, 2015.
5. J. A. Boyan and M. L. Littman, "Packet routing in dynamically changing networks: a reinforcement learning approach", NIPS, 1994.
6. S. Sharma et al., "OpenFlow: meeting carrier-grade recovery requirements", *Computer Communications*, 2013.
