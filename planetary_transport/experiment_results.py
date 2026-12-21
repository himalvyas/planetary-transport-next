"""Validate new transport shards and combine paired independent-seed estimates."""

from __future__ import annotations

import csv
import json
import math
import re
from hashlib import sha256
from pathlib import Path
from statistics import fmean, stdev

from .experiment_plan import (
    DEFAULTS,
    TRACE_KEYS,
    Plan,
    read_json,
    require,
    resolved,
    validate_config,
)

CHANNELS = tuple((p, d) for p in ("neutron", "gamma") for d in ("down", "up"))
HEADERS = {
    "events": "event,emitted_neutrons,emitted_gammas,projected_neutrons,projected_gammas,neutron_down,neutron_up,gamma_down,gamma_up,side_entries,ground_J",
    "radial": "particle,direction,ring,inner_m,outer_m,area_m2,entries,first_primary,first_secondary,repeat,below,above,late",
    "energy": "particle,direction,ring,bin,low_MeV,high_MeV,entries",
    "time": "particle,direction,ring,bin,low_ns,high_ns,entries",
    "ground": "ring,depth_bin,inner_m,outer_m,top_m,bottom_m,mass_kg,deposited_J,dose_Gy",
    "layers": "layer,low_m,high_m,density_kg_m3,temperature_K,pressure_Pa",
    "tracks": "event,track,parent,particle,step,x0_m,y0_m,z0_m,x1_m,y1_m,z1_m,t0_ns,t1_ns,e0_MeV,e1_MeV,process,material",
}
FILES = ("run.json", *(f"{name}.csv" for name in HEADERS if name != "tracks"))
METRICS = HEADERS["events"].split(",")[1:]


def digest(path: Path):
    require(not path.is_symlink() and path.is_file(), f"Expected a regular file at {path}")
    h = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _rows(root, name, expected):
    columns = HEADERS[name].split(",")
    count = 0
    with (root / (name + ".csv")).open("r", encoding="ascii", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        require(next(reader, None) == columns, f"Unexpected {name}.csv header")
        for count, row in enumerate(reader, 1):
            require(count <= expected and len(row) == len(columns), f"Malformed {name}.csv row {count}")
            yield count - 1, row
    require(count == expected, f"Expected {expected} rows in {name}.csv, found {count}")


def _count(s):
    require(len(s) <= 20 and s.isascii() and s.isdecimal(), f"Invalid count {s!r}")
    result = int(s)
    require(result < 2**64, "Count exceeds unsigned 64-bit range")
    return result


def _positive(s):
    x = float(s)
    require(0 < x < math.inf, f"Expected a positive finite value, got {s!r}")
    return x


def _zero_or_more(s):
    x = float(s)
    require(0 <= x < math.inf, f"Invalid value {s!r}")
    return x


def _close(s, expected, label):
    value = float(s)
    require(
        math.isfinite(value) and math.isclose(value, expected, rel_tol=1e-7),
        f"Invalid {label}: {value} instead of {expected}",
    )


def _events(path, cfg):
    totals = [0] * len(METRICS)
    emitted = []
    # Compensated sum limits error when a few histories dominate deposition.
    correction = 0.0
    for i, row in _rows(path, "events", cfg["events"]):
        require(row[0] == str(i), f"Unexpected event ID at {i}")
        numbers = list(map(_count, row[1:-1]))
        n, g, pn, pg = numbers[:4]
        if i < cfg.get("trace-events", 0):
            emitted.append({"neutron": n, "gamma": g})
        require(pn <= n and pg <= g, f"Projected primaries exceed emissions at event {i}")
        if cfg["source"] != "mixed":
            expected = (1, 0) if cfg["source"] == "neutron" else (0, 1)
            require((n, g) == expected, f"Inconsistent source for event {i}")
        else:
            require(
                (cfg["mean-neutrons"] or not n) and (cfg["mean-gammas"] or not g),
                "Emission from a zero-intensity component",
            )
        for k, x in enumerate(numbers):
            totals[k] += x
        term = _zero_or_more(row[-1]) - correction
        subtotal = totals[-1] + term
        correction = (subtotal - totals[-1]) - term
        totals[-1] = subtotal
    return dict(zip(METRICS, totals)), emitted


def _ring(cfg, i, row):
    width = cfg["radius-m"] / cfg["rings"]
    _close(row[0], i * width, "inner radius")
    _close(row[1], (i + 1) * width, "outer radius")
    return math.pi * (2 * i + 1) * width**2


def _faces(path, cfg, totals):
    rings = cfg["rings"]
    n = len(CHANNELS) * rings
    expected = {"energy": [], "time": []}
    faces = [0] * len(CHANNELS)
    primaries = [0] * len(CHANNELS)
    repeats = [0] * len(CHANNELS)
    for i, row in _rows(path, "radial", n):
        ch, ring = divmod(i, rings)
        require(row[:3] == [*CHANNELS[ch], str(ring)], "Unexpected radial index")
        _close(row[5], _ring(cfg, ring, row[3:5]), "annular area")
        entries, primary, secondary, repeat, below, above, late = map(_count, row[6:])
        require(entries == primary + secondary + repeat, "Entry partition mismatch")
        require(below + above <= entries and late <= entries, "Tail count exceeds entries")
        expected["energy"].append(entries - below - above)
        expected["time"].append(entries - late)
        faces[ch] += entries
        primaries[ch] += primary
        repeats[ch] += repeat
    for ch, pair in enumerate(CHANNELS):
        require(totals["_".join(pair)] == faces[ch], f"Inconsistent event and radial counts for {pair}")
        require(
            primaries[ch] <= totals["emitted_" + pair[0] + "s"],
            "Distinct initial crossings exceed primary emissions",
        )
        require(not repeats[ch] or repeats[ch] < faces[ch], "Repeat entries require an initial crossing")

    for name, counts in expected.items():
        bins = cfg[name + "-bins"]
        lo, hi = cfg["energy-min-mev"], cfg["energy-max-mev"]
        edges = [
            lo * (hi / lo) ** (i / bins) if name == "energy" else cfg["time-max-ns"] * i / bins
            for i in range(bins + 1)
        ]
        for i, row in _rows(path, name, n * bins):
            index, j = divmod(i, bins)
            ch, ring = divmod(index, rings)
            require(row[:4] == [*CHANNELS[ch], str(ring), str(j)], f"Unexpected {name} index")
            _close(row[4], edges[j], name + " lower edge")
            _close(row[5], edges[j + 1], name + " upper edge")
            require(float(row[5]) > float(row[4]), f"Empty {name} bin")
            counts[index] -= _count(row[6])
        require(not any(counts), f"{name} histogram and tails do not reconcile")


def _environment(path, cfg, env, total_joules):
    air, soil = resolved(cfg)
    require((env["atmosphere"], env["ground"]) == (air, soil), "Unexpected resolved environment")
    previous = column = 0.0
    layers = 0 if air == "none" else cfg["layers"]
    for i, row in _rows(path, "layers", layers):
        require(row[0] == str(i), "Unexpected layer index")
        _close(row[1], previous, "layer base")
        top = _positive(row[2])
        require(top > previous, "Non-positive layer thickness")
        column += (top - previous) * _positive(row[3])
        _positive(row[4])
        _positive(row[5])
        previous = top
    if layers:
        _close(previous, cfg["top-m"], "top of atmosphere")
    _close(env["column_kg_m2"], column, "atmospheric column")

    slabs = env["subsurface"]
    require(isinstance(slabs, list) and bool(slabs) == (soil != "none"), "Invalid subsurface")
    previous = 0.0
    segments = []
    boundary = cfg["upper-depth-m"] or cfg["ground-depth-m"]
    lower = "basalt" if cfg["lower-ground"] == "auto" else cfg["lower-ground"]
    for slab in slabs:
        _close(slab["top_m"], previous, "slab top")
        bottom = _positive(slab["bottom_m"])
        require(bottom > previous, "Non-positive slab thickness")
        require(not previous < boundary < bottom, "Subsurface layer crosses material boundary")
        require(
            slab["material"] == (soil if previous < boundary else lower), "Unexpected subsurface material"
        )
        segments.append((previous, bottom, _positive(slab["density_kg_m3"])))
        previous = bottom
    if segments:
        _close(previous, cfg["ground-depth-m"], "subsurface extent")
    _close(env["ground_density_kg_m3"], segments[0][2] if segments else 0, "top soil density")
    bins = cfg["depth-bins"]
    dz = cfg["depth-m"] / bins
    mass_per_area = [
        math.fsum(
            density * max(0, min((i + 1) * dz, end) - max(i * dz, start)) for start, end, density in segments
        )
        for i in range(bins)
    ]
    joules = []
    for i, row in _rows(path, "ground", bins * cfg["rings"] if segments else 0):
        ring, j = divmod(i, bins)
        require(row[:2] == [str(ring), str(j)], "Unexpected ground index")
        area = _ring(cfg, ring, row[2:4])
        _close(row[4], j * dz, "scoring depth start")
        _close(row[5], (j + 1) * dz, "scoring depth end")
        mass = _positive(row[6])
        _close(mass, area * mass_per_area[j], "scored mass")
        energy = _zero_or_more(row[7])
        _close(row[8], energy / mass, "absorbed dose")
        joules.append(energy)
    _close(math.fsum(joules), total_joules, "event and ground deposition")


def _trace(path, config, meta, remaining):
    """Trace rows are an optional capped prefix. Never count them as detector hits."""
    if "trace_events" not in meta["config"]:
        require(not remaining and "trace" not in meta, "Legacy output cannot contain traces")
        return
    info = meta["trace"]
    count, truncated = info["segments"], info["truncated"]
    limit = config["trace-limit"]
    require(
        type(count) is int and 0 <= count <= limit and type(truncated) is bool,
        "Invalid trace length or status",
    )
    require(not truncated or count == limit, "Truncated trace must reach the segment limit")
    if not remaining:
        require(count == 0 and not truncated, "Unexpected trace for disabled tracking")
        return
    last_event, tracks = -1, {}
    for _, row in _rows(path, "tracks", count):
        event, track, parent = map(_count, row[:3])
        particle, step = row[3], _count(row[4])
        require(last_event <= event < len(remaining), "Trace event outside requested prefix or out of order")
        require(
            parent < track < 2**31 and 0 < step < 2**31 and particle in ("neutron", "gamma"),
            "Invalid trace identifiers",
        )
        require(all(math.isfinite(float(x)) for x in row[5:11]), "Non-finite track coordinates")
        t0, t1, _, _ = map(_zero_or_more, row[11:15])
        require(t1 >= t0 or math.isclose(t1, t0, rel_tol=1e-10, abs_tol=1e-12), "Trace time reversed")
        require(all(s and s.isprintable() for s in row[15:]), "Invalid process or material")
        if event != last_event:
            tracks.clear()
            last_event = event
        if track not in tracks:
            require(step == 1, "Initial track step must be one")
            if parent == 0:
                remaining[event][particle] -= 1
                require(remaining[event][particle] >= 0, "Trace primaries exceed event emissions")
        else:
            old_parent, old_particle, old_step, old_t1 = tracks[track]
            require(
                (parent, particle, step) == (old_parent, old_particle, old_step + 1),
                "Inconsistent track identity or step",
            )
            require(
                t0 >= old_t1 or math.isclose(t0, old_t1, rel_tol=1e-10, abs_tol=1e-12),
                "Track moves backwards in time",
            )
        tracks[track] = (parent, particle, step, t1)


def validate(path: Path, cfg: dict) -> dict:
    """Validate all outputs before publication. Repeat on every resume."""
    try:
        return _validate(path, cfg)
    except (KeyError, TypeError, OverflowError, csv.Error, RecursionError) as error:
        raise ValueError(f"Malformed output in {path.name}: {error}") from error


def _check_receipt(path: Path, cfg: dict, result: dict) -> None:
    """Reconcile a detached sweep run with its own receipt.

    A detached copy can check its files, totals and run identifiers. Only the
    matrix runner can compare the recorded plan and binary digests to originals.
    """
    receipt = path / "receipt.json"
    if not receipt.exists() and not receipt.is_symlink():
        return
    require(
        not receipt.is_symlink() and receipt.is_file() and receipt.stat().st_size <= 65_536,
        "Expected a regular, bounded sweep receipt",
    )
    record = read_json(receipt.read_bytes())
    case = record.get("case")
    require(
        isinstance(case, str) and re.fullmatch(r"case-[0-9]{4}", case) and 1 <= int(case[5:]) <= 4096,
        "Invalid sweep receipt case",
    )
    for key in ("plan_sha256", "binary_sha256"):
        value = record.get(key)
        require(
            isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value),
            f"Invalid {key} in sweep receipt",
        )
    if re.fullmatch(r"case-[0-9]{4}-seed-[0-9]+", path.name):
        require(path.name == f"{case}-seed-{cfg['seed']}", "Sweep receipt and run directory disagree")
    expected = {
        "case": case,
        "seed": cfg["seed"],
        "plan_sha256": record["plan_sha256"],
        "binary_sha256": record["binary_sha256"],
        **result,
    }
    # Type-sensitive comparison, allowing formatting and key order to differ.
    require(
        json.dumps(record, sort_keys=True) == json.dumps(expected, sort_keys=True),
        "Sweep receipt disagrees with run metadata, file digests or totals",
    )


def _validate(path: Path, cfg: dict) -> dict:
    validate_config(cfg)
    require(not path.is_symlink() and path.is_dir(), f"Invalid output directory {path}")
    cfg = {k: DEFAULTS[k] for k in TRACE_KEYS} | cfg
    files = (*FILES, "tracks.csv") if cfg["trace-events"] else FILES
    require(
        {p.name for p in path.iterdir()}
        in (set(files), set(files) | {"receipt.json"}, set(files) | {"SHA256SUMS"}),
        f"Missing or unexpected run files under {path}",
    )
    marker = path / "run.json"
    require(
        not marker.is_symlink() and marker.is_file() and marker.stat().st_size <= 1_048_576,
        "Missing or oversized completion record",
    )
    hashes = {k: digest(path / k) for k in files}
    checksums = path / "SHA256SUMS"
    if checksums.exists() or checksums.is_symlink():
        expected = "".join(f"{h}  {n}\n" for n, h in sorted(hashes.items())).encode("ascii")
        require(
            not checksums.is_symlink()
            and checksums.is_file()
            and checksums.stat().st_size == len(expected)
            and checksums.read_bytes() == expected,
            "Exported files differ from their checksum manifest",
        )
    meta = read_json((path / "run.json").read_bytes())
    require(
        type(meta["schema_version"]) is int and meta["schema_version"] == 1 and meta["status"] == "complete",
        "Incomplete simulation",
    )
    require(
        type(meta["events_completed"]) is int and meta["events_completed"] == cfg["events"],
        "Wrong number of events completed",
    )
    require(
        isinstance(meta["config"], dict) and not any("-" in k for k in meta["config"]),
        "Invalid configuration echo",
    )
    echo = {k.replace("_", "-"): v for k, v in meta["config"].items()}
    validate_config(echo)
    require(
        cfg == ({k: DEFAULTS[k] for k in TRACE_KEYS} | echo),
        "Configuration echo does not match requested run",
    )
    totals, remaining = _events(path, cfg)
    _trace(path, cfg, meta, remaining)
    _faces(path, cfg, totals)
    _environment(path, cfg, meta["resolved"], totals["ground_J"])
    require(type(meta["geant4"]) is int and meta["geant4"] > 0, "Invalid Geant4 version")
    result = {"geant4": meta["geant4"], "files": hashes, "totals": totals}
    _check_receipt(path, cfg, result)
    return result


def _estimate(values):
    return {"mean": fmean(values), "se": stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None}


def aggregate(plan: Plan, verified: dict) -> dict:
    """Use each distinct seed once. Compare cases using paired per-seed differences."""
    versions = {v["geant4"] for v in verified.values()}
    require(len(versions) == 1, "Cannot combine different Geant4 versions")
    cases = {}
    first = next(iter(plan.cases))
    for name in plan.cases:
        runs = {str(seed): verified[(name, seed)]["totals"] for seed in plan.seeds}
        metrics = {}
        for key in METRICS:
            values = [runs[str(s)][key] / plan.events for s in plan.seeds]
            baseline = [verified[(first, s)]["totals"][key] / plan.events for s in plan.seeds]
            metrics[key] = {
                **_estimate(values),
                "positive_replicates": sum(x > 0 for x in values),
                "paired_change_from_first": _estimate([a - b for a, b in zip(values, baseline)]),
            }
        cases[name] = {"totals_by_seed": runs, "per_event": metrics}
    return {
        "geant4": versions.pop(),
        "first_case": first,
        "replicates": len(plan.seeds),
        "se_method": "Sample SD of seed means divided by sqrt(replicates). Null for one replicate. Zero spread does not exclude rare events.",
        "results": cases,
    }
