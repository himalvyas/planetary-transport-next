"""Check new event-level diagnostic data separately from the historical campaign."""

import csv
import math
from pathlib import Path

from .archive import BODIES, require

FIELDS = ("emitted", "projected", "down", "up", "primary", "secondary", "repeat",
          "below", "above", "changed_sign")
METADATA = ("body", "geant4", "seed", "requested")
TALLIES = tuple(f"{p}_{field}" for p in ("N", "G") for field in FIELDS)
COLUMNS = (*METADATA, "event", *TALLIES, "ground_J")


def check_probe(path: Path) -> dict:
    """Reject incomplete files, mixed configurations and broken partitions."""
    totals = dict.fromkeys(TALLIES, 0)
    meta, events = {}, 0
    joules = 0.0
    with path.open(encoding="ascii", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        require(tuple(reader.fieldnames or ()) == COLUMNS, "Unexpected probe schema")
        for row in reader:
            require(None not in row and all(row.values()), f"Malformed event {events}")
            require(row["event"] == str(events), f"Out-of-order event {events}")
            current = {k: row[k] for k in METADATA}
            if not meta:
                meta = current
                require(meta["body"] in (*BODIES, "vacuum"), "Unknown probe environment")
                for key in ("geant4", "seed", "requested"):
                    require(meta[key].isdecimal() and int(meta[key]) > 0, f"Invalid {key}")
            require(current == meta, "Mixed probe runs")
            for p in ("N", "G"):
                require(all(row[f"{p}_{field}"].isdecimal() for field in FIELDS), "Invalid event tally")
                scores = {f: int(row[f"{p}_{f}"]) for f in FIELDS}
                down, up = scores["down"], scores["up"]
                require(down == scores["primary"] + scores["secondary"] + scores["repeat"],
                        f"Unbalanced downward {p} entries at event {events}")
                require(not scores["repeat"] or scores["primary"] + scores["secondary"] > 0,
                        f"Repeated {p} entry without a first entry at event {events}")
                require(max(scores["projected"], scores["primary"]) <= scores["emitted"],
                        "More primary tracks than emissions")
                require(max(scores["below"] + scores["above"], scores["changed_sign"]) <= down + up,
                        "Too many flagged entries")
                if meta["body"] == "vacuum":
                    require(scores["projected"] == scores["primary"] and not
                            (scores["secondary"] or up or scores["changed_sign"]),
                            "Vacuum rays and first entries disagree")
                for field, value in scores.items():
                    totals[f"{p}_{field}"] += value
            energy = float(row["ground_J"])
            require(0 <= energy < math.inf, "Invalid deposition")
            require(energy == 0 or meta["body"] != "vacuum", "Deposition without a ground slab")
            joules += energy
            events += 1
    require(meta and int(meta["requested"]) == events, "Incomplete probe run")
    require(math.isfinite(joules), "Non-finite total energy")
    return {**meta, "events": events, **totals, "ground_J": joules}
