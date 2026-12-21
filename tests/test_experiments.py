"""Offline checks for expansion, input budgets and numerical consistency."""

import csv
import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from planetary_transport.experiment_plan import DEFAULTS, load_plan, validate_config
from planetary_transport.experiment_results import (
    HEADERS,
    METRICS,
    _environment,
    aggregate,
)

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "plan.json"


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "trial.json"
        self.plan = json.loads(EXAMPLE.read_text())
        self.plan["max_total_events"] = 4096

    def load(self, **kwargs):
        self.path.write_text(json.dumps(self.plan), encoding="utf-8")
        return load_plan(self.path, **kwargs)

    def test_starter_replicates(self):
        plan = load_plan(EXAMPLE)
        self.assertEqual(plan.describe()["total_events"], 32)
        self.assertEqual([c["body"] for c in plan.cases.values()], ["vacuum", "moon"])
        self.assertEqual(plan.seeds, (23013, 23014))

    def test_factorial_and_single_axis_semantics(self):
        self.plan["vary"] = {"body": ["mars", "earth", "moon"], "height-m": [1000, 2000]}
        self.assertEqual(len(self.load().cases), 6)
        self.plan["mode"] = "one_at_a_time"
        rows = list(self.load().cases.values())
        self.assertEqual(
            [(c["body"], c["height-m"]) for c in rows],
            [("earth", 1000), ("mars", 1000), ("moon", 1000), ("earth", 2000)],
        )

    def test_total_event_and_run_caps_before_execution(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            self.load(max_events=31)
        with self.assertRaisesRegex(ValueError, "limit"):
            self.load(max_runs=3)
        self.plan["max_total_events"] = 31
        with self.assertRaisesRegex(ValueError, "budget"):
            self.load()
        self.plan["vary"] = {k: list(range(1, 151)) for k in ("rings", "time-bins", "layers", "energy-bins")}
        with self.assertRaisesRegex(ValueError, "limit"):
            self.load()

    def test_no_ambiguous_keys_or_seeds(self):
        self.path.write_text('{"events":1,"events":2}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            load_plan(self.path)
        for seeds in ([], [1, 1], [True], [0], [900000001], ["1"]):
            self.plan["seeds"] = seeds
            with self.subTest(seeds=seeds), self.assertRaises(ValueError):
                self.load()

    def test_invalid_options(self):
        self.plan["vary"] = {}
        for base in (
            {"out": "/tmp"},
            {"events": 2},
            {"seed": 3},
            {"bad": False},
            {"body": "moon;echo oops"},
            {"rings": 1.0},
            {"layers": 251},
            {"energy-mev": math.nan},
            {"energy-max-mev": math.inf},
            {"height-m": False},
            {"density-scale": 0},
            {"atmosphere": "none", "surface-pressure-pa": 100},
            {"ground": "ice", "water-fraction": 0.3},
            {"lower-ground": "ice"},
            {"upper-depth-m": 9.999},
            {"depth-m": 20},
            {"offset-x-m": 30000, "offset-y-m": 40000},
            {"direction": "cone", "tilt-deg": 85},
            {"direction": "isotropic", "tilt-deg": 2},
            {"azimuth-deg": 360},
            {"source": "mixed", "lines": "1:2"},
            {"lines": "0.0009:1"},
            {"lines": "1:0"},
            {"lines": "1:NaN"},
            {"lines": "1:2;exit"},
            {"lines": ",".join(["1:2"] * 1025)},
        ):
            self.plan["base"] = base
            with self.subTest(base=base), self.assertRaises(ValueError):
                self.load()

    def test_substrate_and_line_inputs(self):
        self.plan["base"].update(
            {
                "lines": "0.511:1,1.275:0.4",
                "upper-depth-m": 0.1,
                "lower-ground": "basalt",
                "lower-water-fraction": 0.10,
            }
        )
        self.plan["vary"] = {"body": ["mars", "moon"]}
        self.assertEqual(len(self.load().cases), 2)

    def test_inactive_dimensions_cannot_make_duplicate_cases(self):
        for mode in ("one_at_a_time", "factorial"):
            for base, axes in [
                ({"source": "mixed"}, {"energy-mev": [1, 2]}),
                ({"body": "earth"}, {"surface-pressure-pa": [0, 101325]}),
                ({"lines": "0.5:1"}, {"energy-mev": [1, 2]}),
                ({"direction": "isotropic"}, {"cone-deg": [15, 20]}),
                ({"body": "vacuum"}, {"depth-bins": [4, 8]}),
                ({"source": "gamma"}, {"mean-neutrons": [24, 48]}),
                ({"atmosphere": "none", "ground": "none"}, {"body": ["earth", "mars"]}),
                ({"lines": "1:1,2:2"}, {"lines": ["1:1,2:2", "1:2,2:4"]}),
                ({"trace-events": 0}, {"trace-limit": [10, 20]}),
            ]:
                self.plan.update(mode=mode, base=base, vary=axes)
                with self.subTest(mode=mode, axes=axes), self.assertRaisesRegex(ValueError, "equivalent"):
                    self.load()

    def test_scaled_line_weights_and_complete_metadata(self):
        valid = DEFAULTS | {"events": 5, "seed": 121, "lines": "1:1e308,2:1e308"}
        validate_config(valid)
        validate_config({k: v for k, v in valid.items() if not k.startswith("trace-")})
        for change in (
            {"events": 10000001},
            {"time-bins": 100000000},
            {"lines": "1:1e308,2:1e-308"},
            {"lines": "1:" + "0" * 65535 + "1"},
            {"trace-events": 6},
            {"trace-limit": 200001},
            {"trace-events": -1},
            {"direction": "cone", "cone-deg": 0},
            {"arbitrary": True},
        ):
            with self.assertRaises(ValueError):
                validate_config(valid | change)
        for key in ("body", "events", "seed", "trace-limit"):
            with self.assertRaises(ValueError):
                validate_config({k: v for k, v in valid.items() if k != key})

    def test_paired_uncertainty_uses_seed_means(self):
        self.plan["events"] = 2
        plan = self.load()
        raw = {}
        for case_index, case in enumerate(plan.cases):
            for seed, count in zip(plan.seeds, (2, 6)):
                raw[(case, seed)] = {"geant4": 1120, "totals": {k: count + 4 * case_index for k in METRICS}}
        summary = aggregate(plan, raw)
        value = summary["results"]["case-0002"]["per_event"]["gamma_down"]
        self.assertAlmostEqual(value["mean"], 4)
        self.assertAlmostEqual(value["se"], 1)
        self.assertEqual(value["paired_change_from_first"], {"mean": 2, "se": 0})
        self.plan["seeds"] = [plan.seeds[0]]
        single = aggregate(self.load(), raw)["results"]["case-0001"]["per_event"]["gamma_down"]
        self.assertIsNone(single["se"])

    def test_mass_integrates_subsurface_overlap_and_reconciles_dose(self):
        cfg = DEFAULTS | {
            "rings": 1,
            "layers": 1,
            "radius-m": 1,
            "ground-depth-m": 2,
            "depth-m": 1,
            "depth-bins": 1,
            "top-m": 1200.0,
            "upper-depth-m": 0.25,
        }
        env = {
            "ground": "concrete",
            "atmosphere": "earth",
            "column_kg_m2": 600,
            "ground_density_kg_m3": 1000,
            "subsurface": [
                {"top_m": 0, "bottom_m": 0.25, "density_kg_m3": 1000, "material": "concrete"},
                {"top_m": 0.25, "bottom_m": 2, "density_kg_m3": 2000, "material": "basalt"},
            ],
        }
        root = self.path.parent
        (root / "layers.csv").write_text(HEADERS["layers"] + "\n0,0,1200,0.5,250,20000\n")
        for density, expected in ((1750, True), (2000, False)):
            with (root / "ground.csv").open("w", newline="") as handle:
                handle.write(HEADERS["ground"] + "\n")
                mass = math.pi * density
                csv.writer(handle).writerow([0, 0, 0, 1, 0, 1, mass, 5e-12, 5e-12 / mass])
            if expected:
                _environment(root, cfg, env, 5e-12)
                with self.assertRaisesRegex(ValueError, "deposition"):
                    _environment(root, cfg, env, 0)
            else:
                with self.assertRaisesRegex(ValueError, "mass"):
                    _environment(root, cfg, env, 5e-12)
