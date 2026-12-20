"""Shared network specification.

One source of truth for the switches, hosts, links and OpenFlow port numbers.
The emulator, the routing compiler and the dashboard all import it.

Topology: a "wheel" - eight edge switches on a ring (100 Mbps, 5 ms) plus a
central core switch s5 with a spoke to every ring switch (200 Mbps, 2 ms).
Normal traffic prefers the fast core; when a disaster takes the core out,
everything must survive on the ring.
"""

SWITCHES = {
    "s1": {"dpid": 1, "label": "North-West", "x": 230, "y": 140},
    "s2": {"dpid": 2, "label": "North", "x": 500, "y": 95},
    "s3": {"dpid": 3, "label": "North-East", "x": 770, "y": 140},
    "s4": {"dpid": 4, "label": "West", "x": 165, "y": 320},
    "s5": {"dpid": 5, "label": "Central core", "x": 500, "y": 320},
    "s6": {"dpid": 6, "label": "East", "x": 835, "y": 320},
    "s7": {"dpid": 7, "label": "South-West", "x": 230, "y": 500},
    "s8": {"dpid": 8, "label": "South", "x": 500, "y": 545},
    "s9": {"dpid": 9, "label": "South-East", "x": 770, "y": 500},
}

# Each host hangs off one switch on port 1.
HOSTS = {
    "ctrl":   {"label": "Control Room",  "ip": "10.0.0.1", "switch": "s1", "x": 120, "y": 30,  "kind": "ctrl"},
    "hospA":  {"label": "Hospital A",    "ip": "10.0.0.2", "switch": "s3", "x": 880, "y": 30,  "kind": "hosp"},
    "hospB":  {"label": "Hospital B",    "ip": "10.0.0.3", "switch": "s7", "x": 110, "y": 610, "kind": "hosp"},
    "fire":   {"label": "Fire Station",  "ip": "10.0.0.4", "switch": "s4", "x": 15,  "y": 320, "kind": "fire"},
    "relief": {"label": "Relief Camp",   "ip": "10.0.0.5", "switch": "s9", "x": 890, "y": 610, "kind": "camp"},
    "dc":     {"label": "Data Center",   "ip": "10.0.0.6", "switch": "s6", "x": 985, "y": 320, "kind": "dc"},
    "res":    {"label": "Homes",         "ip": "10.0.0.7", "switch": "s8", "x": 500, "y": 655, "kind": "home"},
}
for _i, (_h, _spec) in enumerate(HOSTS.items(), start=1):
    _spec["mac"] = "00:00:00:00:00:%02x" % _i

RING_BW, RING_DELAY = 100, 5      # Mbps, ms
SPOKE_BW, SPOKE_DELAY = 200, 2

_RING = ["s1", "s2", "s3", "s6", "s9", "s8", "s7", "s4"]

# (a, b, bandwidth Mbps, one-way delay ms, kind). Order fixes port numbers.
LINKS = []
for _i in range(len(_RING)):
    LINKS.append((_RING[_i], _RING[(_i + 1) % len(_RING)], RING_BW, RING_DELAY, "ring"))
for _s in _RING:
    LINKS.append((_s, "s5", SPOKE_BW, SPOKE_DELAY, "spoke"))

HOST_PORT = 1


def link_id(a, b):
    return "-".join(sorted((a, b), key=lambda s: int(s[1:])))


def _assign_ports():
    ports, nxt = {}, {s: 2 for s in SWITCHES}
    for a, b, *_ in LINKS:
        ports[(a, b)] = nxt[a]
        nxt[a] += 1
        ports[(b, a)] = nxt[b]
        nxt[b] += 1
    return ports


PORTS = _assign_ports()                      # (switch, neighbour) -> port on switch
_NEIGHBOUR_ON_PORT = {(s, p): n for (s, n), p in PORTS.items()}
DPID_TO_SWITCH = {v["dpid"]: k for k, v in SWITCHES.items()}
IP_TO_HOST = {v["ip"]: k for k, v in HOSTS.items()}


# Risk zones (SRLGs, shared risk link groups). The operator lists which switches
# and fibre spans share a physical risk: the same fault line, floodplain or
# power substation. One disaster can take all of them at once, so backups and
# early-warning reroutes avoid the whole group, not just one link.
# Every link that touches a zone switch is also in that zone.
ZONES = {
    "central": {"label": "Central fault line", "switches": ["s5"],
                "links": [("s2", "s3"), ("s3", "s5"), ("s2", "s5")]},
    "south":   {"label": "Southern floodplain", "switches": [],
                "links": [("s7", "s8"), ("s8", "s9"), ("s5", "s7"), ("s4", "s7"), ("s5", "s8")]},
    "east":    {"label": "East power substation", "switches": [],
                "links": [("s3", "s6"), ("s5", "s6"), ("s3", "s5")]},
}

SWITCH_ZONES = {s: {z for z, v in ZONES.items() if s in v["switches"]} for s in SWITCHES}
LINK_ZONES = {}
for _a, _b, *_rest in LINKS:
    LINK_ZONES[link_id(_a, _b)] = {z for z, v in ZONES.items()
                                   if link_id(_a, _b) in {link_id(*l) for l in v["links"]}
                                   or _a in v["switches"] or _b in v["switches"]}

# where to draw each zone on the dashboard map: a circle around its members
for _z in ZONES.values():
    _pts = [(SWITCHES[s]["x"], SWITCHES[s]["y"]) for s in _z["switches"]]
    _pts += [((SWITCHES[a]["x"] + SWITCHES[b]["x"]) / 2, (SWITCHES[a]["y"] + SWITCHES[b]["y"]) / 2)
             for a, b in _z["links"]]
    _cx = sum(p[0] for p in _pts) / len(_pts)
    _cy = sum(p[1] for p in _pts) / len(_pts)
    _z.update(x=round(_cx), y=round(_cy),
              r=round(max(((p[0] - _cx) ** 2 + (p[1] - _cy) ** 2) ** 0.5 for p in _pts) + 70))


def link_zones(a, b):
    return LINK_ZONES.get(link_id(a, b), set())


def port_to(switch, neighbour):
    return PORTS[(switch, neighbour)]


def neighbour_on_port(switch, port):
    return _NEIGHBOUR_ON_PORT.get((switch, port))


def switch_of(host):
    return HOSTS[host]["switch"]


def hosts_on(switch):
    return [h for h, v in HOSTS.items() if v["switch"] == switch]
