"""Traffic classes and the demand matrix used by the emulator."""
from dataclasses import dataclass

# DSCP marks follow RFC 4594 conventions: EF for emergency, AF31 for standard.
CLASSES = {
    "critical": {"label": "Emergency", "dscp": 46, "queue": 1},
    "standard": {"label": "Standard", "dscp": 26, "queue": 2},
    "best":     {"label": "Best effort", "dscp": 0, "queue": 3},
}
CLASS_ORDER = ["critical", "standard", "best"]


@dataclass(frozen=True)
class FlowSpec:
    id: str
    name: str
    src: str
    dst: str
    cls: str
    mbps: float


FLOWS = [
    FlowSpec("f1", "Telemedicine video",      "ctrl",   "hospA",  "critical", 20),
    FlowSpec("f2", "Ambulance dispatch",      "hospB",  "ctrl",   "critical", 20),
    FlowSpec("f3", "Fire crew radio",         "fire",   "ctrl",   "critical", 10),
    FlowSpec("f4", "Relief logistics",        "relief", "dc",     "critical", 15),
    FlowSpec("f5", "Emergency coordination",  "ctrl",   "dc",     "critical", 25),
    FlowSpec("f6", "Patient records sync",    "dc",     "hospA",  "standard", 30),
    FlowSpec("f7", "Supply database",         "dc",     "relief", "standard", 20),
    FlowSpec("f8", "Residential internet",    "res",    "dc",     "best",     90),
    FlowSpec("f9", "Public information site", "res",    "ctrl",   "best",     40),
]
FLOW_BY_ID = {f.id: f for f in FLOWS}
