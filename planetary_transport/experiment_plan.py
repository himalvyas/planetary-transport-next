"""Strict, bounded JSON experiment plans for planetary-run. Python 3.10+."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from functools import lru_cache
from hashlib import sha256
from itertools import chain, product
from pathlib import Path

# Defaults are expanded, recorded and passed explicitly. The C++ process must
# echo these settings in its completion record before a run can be committed.
_GROUND = ("auto", "concrete", "silica", "regolith", "basalt", "ice", "sand")
CHOICES = {
    "body": ("earth", "mars", "moon", "vacuum"),
    "source": ("gamma", "neutron", "mixed"),
    "direction": ("isotropic", "downward", "vertical", "cone"),
    "physics": ("FTFP_BERT_HP", "QGSP_BERT_HP", "FTFP_BERT"),
    "atmosphere": ("auto", "earth", "mars", "none"),
    "ground": (*_GROUND, "none"),
    "lower-ground": _GROUND,
}
# (default, minimum, maximum). Integer defaults denote integer-only flags.
LIMITS = {
    "energy-mev": (1.0, 0.001, 100),
    "cone-deg": (15.0, 0, 90),
    "height-m": (1000.0, 1, 70000),
    "mean-neutrons": (24.0, 0, 1000),
    "mean-gammas": (36.0, 0, 1000),
    "temperature-mev": (1.3, 0.05, 10),
    "density-scale": (1.0, 0.1, 3),
    "scale-height-scale": (1.0, 0.75, 2),
    "ground-density-scale": (1.0, 0.25, 2),
    "water-fraction": (0.0, 0, 0.5),
    "layers": (50, 1, 250),
    "top-m": (50000.0, 1000, 70000),
    "radius-m": (49000.0, 1, 49000),
    "rings": (50, 1, 500),
    "depth-m": (0.02, 0.0001, 1000),
    "depth-bins": (4, 1, 200),
    "energy-min-mev": (0.001, 1e-9, 1e4),
    "energy-max-mev": (20.0, 1e-9, 1e4),
    "energy-bins": (80, 1, 500),
    "time-max-ns": (100000.0, 0.001, 1e12),
    "time-bins": (20, 1, 500),
    "detector-mm": (10.0, 0.01, 100),
    "surface-pressure-pa": (0.0, 0, 120000),
    "surface-temperature-k": (0.0, 0, 325),
    "ground-depth-m": (10.0, 0.1, 1000),
    "upper-depth-m": (0.0, 0, 1000),
    "lower-density-scale": (1.0, 0.25, 2),
    "lower-water-fraction": (0.0, 0, 0.5),
    "offset-x-m": (0.0, -49000, 49000),
    "offset-y-m": (0.0, -49000, 49000),
    "disc-radius-m": (0.0, 0, 49000),
    "tilt-deg": (0.0, 0, 90),
    "azimuth-deg": (0.0, 0, 360),
    "trace-events": (0, 0, 1000),
    "trace-limit": (20000, 1, 200000),
}
DEFAULTS = {k: v[0] for k, v in {**CHOICES, **LIMITS}.items()} | {"lines": ""}
TRACE_KEYS = {"trace-events", "trace-limit"}
TOP_KEYS = {"version", "mode", "events", "seeds", "max_total_events", "base", "vary"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"Duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _finite_literal(token):
    value = float(token)
    require(math.isfinite(value), "JSON values must be finite")
    return value


def read_json(raw: bytes) -> dict:
    obj = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique,
        parse_float=_finite_literal,
        parse_constant=_finite_literal,
    )
    require(isinstance(obj, dict), "Expected a JSON object")
    return obj


def _integer(n, lo, hi, key):
    require(type(n) is int and lo <= n <= hi, f"{key} must be an integer in [{lo}, {hi}]")
    return n


@lru_cache(maxsize=32)
def _spectrum(value: str):
    """Mirror the scaled line sampler, including double-precision CDF checks."""
    require(len(value) <= 65536, "Line specification exceeds 65536 characters")
    lines = value.split(",")
    require(len(lines) <= 1024, "At most 1024 lines allowed")
    energies, weights = [], []
    for item in lines:
        pair = item.split(":")
        require(
            len(pair) == 2
            and all(re.fullmatch(r"[+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", s) for s in pair),
            "Expected positive energy:weight pairs",
        )
        energy, weight = map(float, pair)
        require(0.001 <= energy <= 100 and 0 < weight < math.inf, "Invalid line energy or weight")
        energies.append(energy)
        weights.append(Decimal.from_float(weight))
    with localcontext() as ctx:
        ctx.prec = 36
        largest = max(weights)
        scaled = [w / largest for w in weights]
        total, prefix, previous = sum(scaled), Decimal(0), 0.0
        mass = {}
        for i, (energy, w) in enumerate(zip(energies, scaled)):
            prefix += w
            bound = float(prefix / total)
            require(
                bound > previous and (i + 1 == len(weights) or bound < 1),
                "Line weights cannot be resolved at double precision",
            )
            previous = bound
            mass[energy] = mass.get(energy, Decimal(0)) + w
        return tuple(sorted((e, float(w / total)) for e, w in mass.items()))


def _value(key, value):
    require(key in DEFAULTS, f"Unknown or reserved flag {key!r}")
    if key in CHOICES:
        require(value in CHOICES[key], f"Unsupported {key}: {value!r}")
        return value
    if key == "lines":
        require(isinstance(value, str), "lines must be a string of energy:weight pairs")
        if value:
            _spectrum(value)
        return value
    default, lo, hi = LIMITS[key]
    if type(default) is int:
        return _integer(value, lo, hi, key)
    require(type(value) in (int, float) and lo <= value <= hi, f"{key} must be in [{lo}, {hi}]")
    return float(value)


def resolved(config):
    body = config["body"]
    air, soil = config["atmosphere"], config["ground"]
    if air == "auto":
        air = body if body in ("earth", "mars") else "none"
    if soil == "auto":
        soil = {"earth": "concrete", "mars": "silica", "moon": "regolith", "vacuum": "none"}[body]
    return air, soil


def _check(c):
    if c["source"] == "mixed":
        require(
            not c["lines"] and c["mean-neutrons"] + c["mean-gammas"] > 0,
            "Mixed sources require a positive mean and no line spectrum",
        )
    require(c["energy-max-mev"] / c["energy-min-mev"] >= 1.000001, "Energy window is too narrow")
    require(c["tilt-deg"] < 90 and c["azimuth-deg"] < 360, "Angles outside valid range")
    if c["direction"] not in ("vertical", "cone"):
        require(not (c["tilt-deg"] or c["azimuth-deg"]), "Tilt and azimuth require vertical or cone")
    if c["direction"] == "cone":
        require(
            0 < c["cone-deg"] <= 90 - c["tilt-deg"],
            "Cone must have a positive half angle and not cross the horizon",
        )
    require(
        math.hypot(c["offset-x-m"], c["offset-y-m"]) + c["disc-radius-m"] < 49000,
        "Source disc extends beyond the world",
    )
    air, ground = resolved(c)
    p, t = c["surface-pressure-pa"], c["surface-temperature-k"]
    if air == "none":
        require(
            not p and not t and c["density-scale"] == c["scale-height-scale"] == 1,
            "Atmospheric perturbations require an atmosphere",
        )
    else:
        p0, p1, t0, t1 = (20000, 120000, 250, 325) if air == "earth" else (100, 2000, 150, 300)
        require(
            (not p or p0 <= p <= p1) and (not t or t0 <= t <= t1),
            f"Invalid pressure or temperature for {air}",
        )
    upper, depth = c["upper-depth-m"], c["ground-depth-m"]
    require(c["depth-m"] <= depth, "Scoring depth exceeds ground depth")
    if ground == "none":
        require(
            not upper and not c["water-fraction"] and c["ground-density-scale"] == 1,
            "Soil perturbations require ground",
        )
    if upper:
        require(0.025 <= upper <= depth - 0.025, "Subsurface layer too thin")
    else:
        require(
            c["lower-ground"] == "auto" and c["lower-density-scale"] == 1 and not c["lower-water-fraction"],
            "Specify upper-depth-m to enable lower soil",
        )
    for material, water in ((ground, c["water-fraction"]), (c["lower-ground"], c["lower-water-fraction"])):
        require(material != "ice" or not water, "Ice cannot have additional water")


def validate_config(config: dict) -> None:
    """Check one complete hyphenated C++ configuration before allocating any arrays."""
    full = set(DEFAULTS) | {"seed", "events"}
    require(
        isinstance(config, dict) and set(config) in (full, full - TRACE_KEYS),
        "Missing or unexpected configuration flags",
    )
    _integer(config["events"], 1, 10_000_000, "events")
    _integer(config["seed"], 1, 900_000_000, "seed")
    for key in DEFAULTS.keys() & config.keys():
        _value(key, config[key])
    require(config.get("trace-events", 0) <= config["events"], "Cannot trace more events than requested")
    _check(config)


def _effective(config):
    """Collapse ignored flags and automatic sites to identify duplicate experiments."""
    c = config.copy()
    if not c.get("trace-events"):
        c.pop("trace-limit", None)
    air, soil = resolved(c)
    c.pop("body")
    c["atmosphere"], c["ground"] = air, soil
    if air == "none":
        for key in ("top-m", "layers"):
            c.pop(key)
    else:
        # The engine applies density-scale to the chosen surface pressure.
        p0, t0 = (101325, 288.15) if air == "earth" else (636, 210)
        c["surface-pressure-pa"] = (c["surface-pressure-pa"] or p0) * c.pop("density-scale")
        c["surface-temperature-k"] = c["surface-temperature-k"] or t0
    if soil == "none":
        for key in ("depth-m", "depth-bins", "ground-depth-m"):
            c.pop(key)
    if c["upper-depth-m"] and c["lower-ground"] == "auto":
        c["lower-ground"] = "basalt"
    if c["direction"] != "cone":
        c.pop("cone-deg")
    if not c["tilt-deg"]:
        c.pop("azimuth-deg")
    if c["source"] == "mixed":
        c.pop("energy-mev")
        if not c["mean-neutrons"]:
            c.pop("temperature-mev")
    else:
        for key in ("temperature-mev", "mean-neutrons", "mean-gammas"):
            c.pop(key)
        energy = c.pop("energy-mev")
        c["lines"] = _spectrum(c["lines"]) if c["lines"] else ((energy, 1.0),)
    return tuple(sorted(c.items()))


@dataclass(frozen=True)
class Plan:
    raw: bytes
    seeds: tuple[int, ...]
    events: int
    cases: dict[str, dict]
    mode: str
    budget: int

    def describe(self):
        runs = len(self.cases) * len(self.seeds)
        return {
            "schema_version": 1,
            "plan_sha256": sha256(self.raw).hexdigest(),
            "mode": self.mode,
            "seeds": list(self.seeds),
            "events_per_run": self.events,
            "runs": runs,
            "total_events": self.events * runs,
            "max_total_events": self.budget,
            "cases": self.cases,
        }


def load_plan(path: Path, max_runs: int = 256, max_events: int | None = None) -> Plan:
    """Expand exact factorial levels or distinct perturbations around the base."""
    with path.open("rb") as source:
        raw = source.read(1_048_577)
    require(len(raw) <= 1_048_576, "Plan exceeds 1 MiB")
    p = read_json(raw)
    require(set(p) == TOP_KEYS, f"Expected exactly these plan keys: {sorted(TOP_KEYS)}")
    _integer(p["version"], 1, 1, "version")
    _integer(max_runs, 1, 4096, "max-runs")
    events = _integer(p["events"], 1, 10_000_000, "events")
    budget = _integer(p["max_total_events"], 1, 10_000_000 * 4096, "max_total_events")
    require(isinstance(p["seeds"], list) and p["seeds"], "Provide explicit replicate seeds")
    seeds = tuple(_integer(n, 1, 900_000_000, "seed") for n in p["seeds"])
    require(len(set(seeds)) == len(seeds), "Duplicate replicate seeds")
    require(isinstance(p["base"], dict) and isinstance(p["vary"], dict), "base and vary must be objects")
    base = DEFAULTS | {k: _value(k, v) for k, v in p["base"].items()}
    axes = {}
    for key, values in sorted(p["vary"].items()):
        require(isinstance(values, list) and values, f"Empty or malformed axis {key!r}")
        levels = [_value(key, v) for v in values]
        require(len(levels) == len(set(levels)), f"Duplicate level in {key!r}")
        axes[key] = levels
    mode = p["mode"]
    require(mode in ("factorial", "one_at_a_time"), "Unknown matrix mode")
    if mode == "factorial":
        size = math.prod(len(levels) for levels in axes.values())
        configs = (base | dict(zip(axes, row)) for row in product(*axes.values()))
    else:
        size = 1 + sum(v != base[k] for k, levels in axes.items() for v in levels)
        changes = ({k: v} for k, levels in axes.items() for v in levels if v != base[k])
        configs = chain((base,), (base | change for change in changes))
    runs = size * len(seeds)
    require(runs <= max_runs, f"Matrix needs {runs} runs, over the limit of {max_runs}")
    require(
        events * runs <= budget and (max_events is None or events * runs <= max_events),
        f"Matrix needs {events * runs} events, over the event budget",
    )
    cases, effective = {}, {}
    for i, config in enumerate(configs, 1):
        # Keep manifests and command lines compatible with the trace-free engine.
        if not (TRACE_KEYS & (p["base"].keys() | axes.keys())):
            config = {k: v for k, v in config.items() if k not in TRACE_KEYS}
        validate_config(config | {"seed": seeds[0], "events": events})
        signature = _effective(config)
        require(
            signature not in effective,
            f"Cases {effective.get(signature)} and {i} are equivalent. Check inactive or redundant sweep axes.",
        )
        effective[signature] = i
        cases[f"case-{i:04}"] = config
    return Plan(raw, seeds, events, cases, mode, budget)
