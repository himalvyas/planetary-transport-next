"""Load and validate the March 2026 campaign, with no network or application state."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re

DATA = Path(__file__).parent / "data"
BODIES = ("earth", "mars", "moon")
CHANNELS = ("N_down", "N_up", "G_down", "G_up")
N_RINGS, N_BINS, N_BATCHES = 50, 80, 25
WIDTH_M, HEIGHT_M = 980.0, 1000.0
BATCH_EVENTS = 10_000
ENERGY_MIN, ENERGY_MAX = 0.001, 20.0
DENSITY = {"earth": 2300.0, "mars": 2320.0, "moon": 1600.0}
TOTALS = ("events", "emitted_neutrons", "emitted_gammas")
AIR = tuple("air" + key for key in CHANNELS)
NORMALISED = ("fluenceNdown_per_m2_per_emittedN", "fluenceGdown_per_m2_per_emittedG",
              "fluenceNup_per_m2_per_emittedN", "fluenceGup_per_m2_per_emittedG")
BatchCounts = tuple[int, int, int, int]


class ArchiveError(ValueError):
    """The campaign failed a consistency or integrity check."""


def require(test: bool, message: str) -> None:
    if not test:
        raise ArchiveError(message)


@dataclass(frozen=True)
class Ring:
    index: int
    area: float
    mass: float
    joules: float
    counts: BatchCounts
    spectra: tuple[tuple[int, ...], ...]

    @property
    def edges_m(self) -> tuple[float, float]:
        return (self.index * WIDTH_M, (self.index + 1) * WIDTH_M)


@dataclass(frozen=True)
class Batch:
    index: int
    seeds: tuple[int, int]
    retry: int
    emitted: tuple[int, int]
    counts: tuple[BatchCounts, ...]
    joules: tuple[float, ...]


@dataclass(frozen=True)
class Case:
    body: str
    events: int
    emitted: tuple[int, int]
    edges: tuple[float, ...]
    rings: tuple[Ring, ...]
    batches: tuple[Batch, ...]


def verify_hashes(root: Path) -> None:
    files = {"batch_rings.csv", "batches.csv"}
    for body in BODIES:
        files.add(f"runinfo{body}_prod.txt")
        files.update(f"{prefix}_{body}_prod.csv" for prefix in ("results_air", "results_ground", "spectra_air"))
    lines = (root / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    for line in lines:
        digest, _, name = line.partition("  ")
        require(name in files, f"Unexpected or repeated manifest entry {name!r}")
        files.remove(name)
        actual = hashlib.sha256((root / name).read_bytes()).hexdigest()
        require(digest == actual, f"Checksum mismatch in {name}")
    require(not files, f"Missing manifest entries {sorted(files)}")


def _read(path: Path, columns: tuple[str, ...], size: int) -> list[dict[str, str]]:
    with path.open(encoding="ascii", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        require(tuple(reader.fieldnames or ()) == columns, f"Unexpected headers in {path.name}")
        rows = list(reader)
    require(len(rows) == size, f"Expected {size} rows in {path.name}, got {len(rows)}")
    for i, row in enumerate(rows, start=2):
        require(None not in row and all(row.values()), f"Malformed row {i} in {path.name}")
    return rows


def _count(value: str, label: str) -> int:
    require(value.isascii() and value.isdecimal(), f"Invalid integer for {label}")
    return int(value)


def _number(value: str, label: str) -> float:
    x = float(value)
    require(math.isfinite(x) and x >= 0, f"Invalid number for {label}")
    return x


def _close(value: str | float, expected: float, label: str, tol: float = 2e-9) -> None:
    require(math.isclose(float(value), expected, rel_tol=tol, abs_tol=0.0),
            f"{label} mismatch, expected {expected}, got {value}")


def _merged(root: Path, body: str) -> tuple[tuple[int, int], tuple[float, ...], tuple[Ring, ...]]:
    tag = f"{body}_prod"
    meta = (root / f"runinfo{tag}.txt").read_text(encoding="ascii").splitlines()
    require(meta == [f"tag = {tag}", f"planet = {body}", "physics = FTFP_BERT_HP",
                     "macro = (merged chunked run)", "event = 250000", "chunks = 25",
                     "threads = 10"], f"Unexpected run metadata for {body}")
    geom = ("ring", "rmid_m", "area_m2")
    air = _read(root / f"results_air_{tag}.csv",
                (*geom, *AIR, *TOTALS[1:], "events", *NORMALISED), N_RINGS)
    ground = _read(root / f"results_ground_{tag}.csv",
                   (*geom, "ground_edep_J", "ground_mass_kg", "dose_Gy"), N_RINGS)
    spec = _read(root / f"spectra_air_{tag}.csv",
                 ("ring", "E_low_MeV", "E_high_MeV", *("spec" + key for key in CHANNELS)),
                 N_RINGS * N_BINS)
    emitted = tuple(_count(air[0][key], key) for key in TOTALS[1:])
    require(min(emitted) > 0, "Non-positive emitted total")
    edges = (float(spec[0]["E_low_MeV"]), *(float(b["E_high_MeV"]) for b in spec[:N_BINS]))
    for i, energy in enumerate(edges):
        _close(energy, ENERGY_MIN * (ENERGY_MAX / ENERGY_MIN) ** (i / N_BINS), f"Energy edge {i}")
    result = []
    for i, (a, g) in enumerate(zip(air, ground)):
        label = f"{body} ring {i}"
        require(a["ring"] == g["ring"] == str(i), f"{label} order")
        require(tuple(_count(a[k], label) for k in TOTALS) ==
                (N_BATCHES * BATCH_EVENTS, *emitted), f"{label} inconsistent totals")
        area = _number(a["area_m2"], label)
        _close(area, math.pi * WIDTH_M**2 * (2 * i + 1), f"{label} area")
        _close(g["area_m2"], area, f"{label} ground area")
        for row in (a, g):
            _close(row["rmid_m"], WIDTH_M * (i + 0.5), f"{label} radius")
        joules = _number(g["ground_edep_J"], label)
        mass = _number(g["ground_mass_kg"], label)
        # The ground mass uses the actual volumes with micrometre gaps.
        low = i * WIDTH_M + (5e-7 if i else 0)
        high = (i + 1) * WIDTH_M - (5e-7 if i < N_RINGS - 1 else 0)
        _close(mass, math.pi * (high**2 - low**2) * 0.02 * DENSITY[body], f"{label} mass")
        _close(g["dose_Gy"], joules / mass, f"{label} dose")
        counts = tuple(_count(a[k], label) for k in AIR)
        bins = spec[i * N_BINS:(i + 1) * N_BINS]
        for j, row in enumerate(bins):
            require(row["ring"] == str(i) and float(row["E_low_MeV"]) == edges[j] and
                    float(row["E_high_MeV"]) == edges[j + 1], f"{label} energy bin {j}")
        spectra = []
        for ch, key in enumerate(CHANNELS):
            species, direction = key.split("_")
            ref = a[f"fluence{species}{direction}_per_m2_per_emitted{species}"]
            _close(ref, counts[ch] / (emitted[ch // 2] * area), f"{label} {key} normalisation")
            hist = tuple(_count(row[f"spec{key}"], label) for row in bins)
            require(sum(hist) <= counts[ch], f"{label} too many in-window counts for {key}")
            spectra.append(hist)
        result.append(Ring(i, area, mass, joules, counts, tuple(spectra)))
    return emitted, edges, tuple(result)


def seed_pair(body: str, index: int, retry: int) -> tuple[int, int]:
    """Recreate the original run_batch.py derivation, including retry tags."""
    tag = f"{body}_prod_chunk{index:03d}"
    payload = f"424242|FTFP_BERT_HP|{body}|{tag}|{index}|{N_BATCHES}"
    if retry:
        payload += f"|retry={retry}"
    digest = hashlib.sha256(payload.encode("ascii")).digest()
    a, b = (int.from_bytes(digest[i:i + 8], "big") % 900_000_000 + 1 for i in (0, 8))
    return a, b if b != a else b % 900_000_000 + 1


def _batches(root: Path) -> dict[str, tuple[Batch, ...]]:
    size = N_BATCHES * len(BODIES)
    metadata = _read(root / "batches.csv",
                     ("body", "batch", *TOTALS, "seed1", "seed2", "air_sha256", "ground_sha256"), size)
    rings = _read(root / "batch_rings.csv", ("body", "batch", "ring", *AIR, "ground_edep_J"), size * N_RINGS)
    seeds_seen, fingerprints, series = set(), set(), set()
    data = {body: [] for body in BODIES}
    for pos, meta in enumerate(metadata):
        body, index = BODIES[pos // N_BATCHES], pos % N_BATCHES + 1
        label = f"{body} batch {index}"
        key = body, str(index)
        require((meta["body"], meta["batch"]) == key, f"{label} metadata order")
        events, n, g = (_count(meta[k], label) for k in TOTALS)
        require(events == BATCH_EVENTS and min(n, g) > 0, f"{label} totals")
        seeds = _count(meta["seed1"], label), _count(meta["seed2"], label)
        require(seeds not in seeds_seen, f"{label} duplicate seed pair")
        retry = next((k for k in range(32) if seed_pair(body, index, k) == seeds), None)
        require(retry is not None, f"{label} seeds outside the archived schedule")
        seeds_seen.add(seeds)
        for name in ("air_sha256", "ground_sha256"):
            digest = meta[name]
            require(re.fullmatch(r"[a-f0-9]{64}", digest) is not None, f"{label} invalid hash")
            require(digest not in fingerprints, f"{label} repeated raw file")
            fingerprints.add(digest)
        counts, energy = [], []
        for r, row in enumerate(rings[pos * N_RINGS:(pos + 1) * N_RINGS]):
            require((row["body"], row["batch"], row["ring"]) == (*key, str(r)),
                    f"{label} expected ring {r}")
            counts.append(tuple(_count(row[k], label) for k in AIR))
            energy.append(_number(row["ground_edep_J"], label))
        signature = tuple(counts)
        require(signature not in series, f"{label} repeated radial count series")
        series.add(signature)
        data[body].append(Batch(index, seeds, retry, (n, g), signature, tuple(energy)))
    return {body: tuple(items) for body, items in data.items()}


def validate_merge(case: Case) -> None:
    """Reconcile every batch observable with the separately archived merged files."""
    require(len(case.batches) == N_BATCHES and case.events == N_BATCHES * BATCH_EVENTS,
            f"{case.body} incorrect campaign size")
    for i, total in enumerate(case.emitted):
        require(sum(b.emitted[i] for b in case.batches) == total, f"{case.body} emitted count mismatch")
    for i, ring in enumerate(case.rings):
        for ch, total in enumerate(ring.counts):
            actual = sum(b.counts[i][ch] for b in case.batches)
            require(total == actual, f"{case.body} ring {i} {CHANNELS[ch]} count mismatch")
        _close(math.fsum(b.joules[i] for b in case.batches), ring.joules,
               f"{case.body} ring {i} deposition", tol=1e-12)


def load(root: Path = DATA) -> tuple[Case, ...]:
    """Fail closed on incomplete data, changed bytes, schema drift or inconsistent tallies."""
    verify_hashes(root)
    batches = _batches(root)
    cases = []
    for body in BODIES:
        emitted, edges, rings = _merged(root, body)
        case = Case(body, N_BATCHES * BATCH_EVENTS, emitted, edges, rings, batches[body])
        validate_merge(case)
        cases.append(case)
    return tuple(cases)
