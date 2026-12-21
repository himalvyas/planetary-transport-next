"""Exercise the compiled engine against independently calculable experiments."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from .native import run_once
from .vacuum import flight_time_ns, ring_probabilities


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _compare_count(observed, trials, p, label):
    # Wide diagnostic guard for a stochastic test, not an inference interval.
    # Impossible outcomes and deterministic predictions allow no discrepancy.
    if not (0 <= p <= 1 and 0 <= observed <= trials):
        raise ValueError(f"Invalid count comparison for {label}")
    allowed = 0 if p in (0.0, 1.0) else 7 * math.sqrt(trials * p * (1 - p)) + 2
    _check(
        abs(observed - trials * p) <= allowed,
        f"{label} has {observed} counts, expected {trials * p:.3f} within {allowed:.3f}",
    )


def _rows(folder, name):
    with (folder / (name + ".csv")).open(encoding="ascii", newline="") as handle:
        return list(csv.DictReader(handle))


def _vacuum(folder: Path):
    meta = json.loads((folder / "run.json").read_text())
    cfg = meta["config"]
    _check(
        meta["resolved"]["ground"] == meta["resolved"]["atmosphere"] == "none", "Expected empty space"
    )
    rows = _rows(folder, "radial")
    downward = [r for r in rows if r["direction"] == "down" and r["particle"] == "gamma"]
    edges = [0.0] + [float(r["outer_m"]) for r in downward]
    for row, p in zip(downward, ring_probabilities(cfg, edges), strict=True):
        _compare_count(int(row["first_primary"]), cfg["events"], p, "ring " + row["ring"])
    for r in rows:
        _check(int(r["repeat"]) == int(r["first_secondary"]) == 0, "Spurious vacuum track")
        if r["direction"] == "up" or r["particle"] == "neutron":
            _check(int(r["entries"]) == 0, "Unexpected vacuum return or neutron")
    for e in _rows(folder, "events"):
        _check(int(e["projected_gammas"]) == int(e["gamma_down"]), "Lost or duplicated ray")
        _check(float(e["ground_J"]) == 0, "Vacuum deposition")
    if cfg["direction"] == "vertical":
        arrival = flight_time_ns(cfg)
        observed = sum(int(r["entries"]) for r in downward)
        expected_late = observed if arrival >= cfg["time_max_ns"] else 0
        _check(sum(int(r["late"]) for r in downward) == expected_late, "Late tally")
        count = sum(
            int(r["entries"])
            for r in _rows(folder, "time")
            if float(r["low_ns"]) <= arrival < float(r["high_ns"])
        )
        _check(count == observed - expected_late, "Flight time inconsistent with light speed")
    return downward


def _run(binary, destination, **parameters):
    cfg = {
        "body": "vacuum",
        "physics": "FTFP_BERT",
        "source": "gamma",
        "events": 2048,
        "seed": 85113,
        "rings": 6,
        "energy_bins": 5,
        "time_bins": 10,
        "depth_bins": 4,
        "height_m": 40.011,
        "radius_m": 30,
        "time_max_ns": 500,
        **parameters,
    }
    flags = ["--out", str(destination)]
    for key, value in cfg.items():
        flags += ["--" + key.replace("_", "-"), str(value)]
    result = run_once(binary, flags, timeout=300)
    echoed = json.loads((destination / "run.json").read_text())["config"]
    _check(all(echoed[key] == value for key, value in cfg.items()), "Native flag changed")
    return result


def check_engine(binary: Path) -> None:
    """Live controls, using fresh temporary folders and a pinned seed per case."""
    with TemporaryDirectory(prefix="transport-check-") as temp:
        d = Path(temp)
        beam = dict(
            direction="vertical",
            tilt_deg=20,
            azimuth_deg=40,
            offset_x_m=-4,
            offset_y_m=2,
            disc_radius_m=7,
            lines="0.1:1,1.1:2,10:1",
            energy_min_mev=0.25,
            energy_max_mev=4.0,
        )
        first = _run(binary, d / "beam", **beam)
        radial = _vacuum(d / "beam")
        hits = first["totals"]["gamma_down"]
        _check(hits == 2048, "The projected disc must lie inside the detector")
        for tail in ("below", "above"):
            _compare_count(sum(int(r[tail]) for r in radial), hits, 0.25, tail)
        _check(
            all(
                float(r["low_MeV"]) <= 1.1 < float(r["high_MeV"])
                for r in _rows(d / "beam", "energy")
                if int(r["entries"])
            ),
            "A spectral line fell outside the expected energy bin",
        )
        print("PASS  tilted finite source, flight time and spectral tails", flush=True)

        repeat = _run(binary, d / "replay", **beam)
        _check(first["files"] == repeat["files"], "Same-seed replay changed")
        print("PASS  identical seed and settings reproduce all seven files", flush=True)

        sphere = _run(binary, d / "sphere", direction="isotropic", events=4096)
        _vacuum(d / "sphere")
        # A 30 m detector under a 40 m point source captures (1 - 4/5)/2.
        n = sphere["totals"]["gamma_down"]
        _compare_count(n, 4096, 0.1, "Isotropic acceptance")
        print(f"PASS  solid angle, {n} of 4096 photons on the disc (expected 10%)", flush=True)

        _run(binary, d / "cone", direction="cone", cone_deg=25, events=1024)
        _vacuum(d / "cone")
        print("PASS  cone probabilities across virtual rings", flush=True)

        _run(binary, d / "late", direction="vertical", events=8, time_max_ns=10)
        _vacuum(d / "late")
        print("PASS  late arrivals remain in the all-time count", flush=True)

        soil = dict(
            body="moon",
            ground="ice",
            upper_depth_m=0.065,
            lower_ground="basalt",
            ground_depth_m=2.0,
            depth_m=0.2,
            direction="vertical",
            offset_x_m=2,
            height_m=10.0,
            events=48,
        )
        test = _run(binary, d / "interface", **soil)
        spec = json.loads((d / "interface" / "run.json").read_text())["resolved"]["subsurface"]
        _check(len(spec) == 2, "Missing substrate")
        actual = sum(float(r["mass_kg"]) for r in _rows(d / "interface", "ground"))
        expected = (
            math.pi * 30**2 * (spec[0]["density_kg_m3"] * 0.065 + spec[1]["density_kg_m3"] * 0.135)
        )
        _check(math.isclose(actual, expected, rel_tol=1e-11), "Integrated detector mass")
        _check(test["totals"]["ground_J"] > 0, "No energy deposited in the surface")
        print("PASS  material interface inside a depth bin, energy and mass balance", flush=True)

        columns = []
        for pressure in (350, 700):
            target = d / str(pressure)
            _run(
                binary,
                target,
                body="mars",
                surface_pressure_pa=pressure,
                ground="none",
                layers=12,
                events=8,
                direction="vertical",
            )
            columns.append(
                sum(
                    float(r["density_kg_m3"]) * (float(r["high_m"]) - float(r["low_m"]))
                    for r in _rows(target, "layers")
                )
            )
        _check(
            columns[0] > 0 and math.isclose(columns[1], 2 * columns[0], rel_tol=1e-10),
            "Pressure scaling did not reach the transport profile",
        )
        print("PASS  atmospheric column doubles at fixed temperature profile", flush=True)
