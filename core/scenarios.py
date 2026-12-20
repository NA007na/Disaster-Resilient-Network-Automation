"""Disaster scenarios: timed failure actions relative to the moment of impact.

zone      the geographic risk zone the disaster hits (see topology.ZONES)
epicenter where the earthquake ripple is drawn on the map
warning   an early-warning signal that arrives `lead` seconds before impact
          (seismic early warning, flood forecast, grid alert). Cascading
          failures come with no warning.
"""

SCENARIOS = {
    "earthquake": {
        "label": "Earthquake",
        "summary": "The central core switch s5 collapses and the s2-s3 fibre is cut.",
        "zone": "central",
        "epicenter": {"x": 560, "y": 230},
        "warning": {"label": "Seismic early warning", "lead": 3.0},
        "actions": [(0.0, "fail_switch", ("s5",)), (0.0, "fail_link", ("s2", "s3"))],
    },
    "flood": {
        "label": "Flood",
        "summary": "Two southern ring links go under water; s5-s7 and s4-s7 run degraded and lossy.",
        "zone": "south",
        "warning": {"label": "Flood forecast", "lead": 3.0},
        "actions": [
            (0.0, "fail_link", ("s7", "s8")),
            (0.0, "fail_link", ("s8", "s9")),
            (0.0, "degrade_link", ("s5", "s7", 0.12, 3.0)),
            (0.0, "degrade_link", ("s4", "s7", 0.01, 1.5)),
        ],
    },
    "power": {
        "label": "Power outage",
        "summary": "Links s3-s6 and s5-s6 lose power; the data center hangs on a single ring link.",
        "zone": "east",
        "warning": {"label": "Grid instability alert", "lead": 2.0},
        "actions": [(0.0, "fail_link", ("s3", "s6")), (0.0, "fail_link", ("s5", "s6"))],
    },
    "cascade": {
        "label": "Cascading failures",
        "summary": "Four links fail one after another, 1.5 s apart, with no warning.",
        "zone": None,
        "actions": [
            (0.0, "fail_link", ("s2", "s5")),
            (1.5, "fail_link", ("s5", "s9")),
            (3.0, "fail_link", ("s4", "s5")),
            (4.5, "fail_link", ("s1", "s4")),
        ],
    },
}
