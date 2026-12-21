"""Exercise the runner with a tiny, deterministic stand-in. Geant4 is optional."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from planetary_transport.experiment_plan import load_plan
from planetary_transport.experiment_results import HEADERS, validate
from planetary_transport.experiments import execute

# This fixture impersonates an external program and deliberately knows only
# the tiny vacuum example. It writes independently specified counts and edges.
STAND_IN = """#!/usr/bin/env python3
import json, math, os, sys, time
from pathlib import Path

headers = HEADERS_LITERAL
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
out = Path(args.pop("--out"))
out.mkdir()
config = {"lines": ""}
for key, value in args.items():
    try:
        value = json.loads(value)
    except ValueError:
        pass
    config[key[2:].replace("-", "_")] = value
if os.environ.get("SIM_FAIL") == str(config["seed"]):
    (out/"partial").touch()
    sys.exit(19)
if os.environ.get("SIM_SLEEP"):
    time.sleep(10)
bad = os.environ.get("SIM_CORRUPT")
rows = {key: [header] for key, header in headers.items() if key != "tracks"}
rows["events"] += [f"{i},0,1,0,1,0,0,1,0,0,0" for i in range(2)]
for index, channel in enumerate(("neutron,down", "neutron,up", "gamma,down", "gamma,up")):
    tally = 2 if index == 2 else 0
    rows["radial"].append(f"{channel},0,0,1,{math.pi},{tally},{tally},0,0,0,0,0")
    for name in ("time", "energy"):
        count = tally + int(bad == name)
        a, b = (0, 100) if name == "time" else (0.001, 20)
        rows[name].append(f"{channel},0,0,{a},{b},{count}")
for key, table in rows.items():
    (out / (key+".csv")).write_text(chr(10).join(table) + chr(10))
if bad == "config":
    config["seed"] += 1
if bad != "missing":
    metadata = {"schema_version":1, "status":"complete", "events_completed":2, "config":config,
        "geant4":1120, "resolved":{"atmosphere":"none","ground":"none","subsurface":[],"column_kg_m2":0,"ground_density_kg_m3":0}}
    if "trace_events" in config:
        segments = []
        if config["trace_events"]:
            segments = ["0,1,0,gamma,1,-1,0,1,0,0,1,0,2,1,1,Transportation,Vacuum",
                        "0,1,0,gamma,2,0,0,1,0,0,0,2,3,1,0.8,compt,Concrete",
                        "0,2,1,neutron,1,0,0,0,0,1,0,3,4,0.1,0.05,elastic,Concrete"]
        kept = segments[:config["trace_limit"]]
        metadata["trace"] = {"segments": len(kept), "truncated": len(kept)<len(segments)}
        if config["trace_events"]:
            (out/"tracks.csv").write_text(chr(10).join([headers["tracks"], *kept]) + chr(10))
    (out/"run.json").write_text(json.dumps(metadata))
"""


@unittest.skipIf(os.name == "nt", "POSIX test executable uses an interpreter directive")
class ExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.binary = root / "runner ; with spaces"
        self.binary.write_text(STAND_IN.replace("HEADERS_LITERAL", repr(HEADERS)), encoding="utf-8")
        self.binary.chmod(0o700)
        self.path = root / "plan.json"
        self.path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "mode": "factorial",
                    "events": 2,
                    "seeds": [21, 22],
                    "base": {
                        "direction": "vertical",
                        "body": "vacuum",
                        "radius-m": 1,
                        "rings": 1,
                        "time-max-ns": 100,
                        "time-bins": 1,
                        "energy-bins": 1,
                    },
                    "vary": {},
                    "max_total_events": 4,
                }
            )
        )
        self.out = root / "output with spaces"
        self.first = self.out / "runs" / "case-0001-seed-21"
        self.plan = load_plan(self.path)

    def test_failure_resume_and_no_clobber(self):
        with patch.dict(os.environ, SIM_FAIL="22"), self.assertRaisesRegex(ValueError, "status 19"):
            execute(self.plan, self.binary, self.out)
        self.assertFalse((self.out / "summary.json").exists())
        self.assertEqual(list((self.out / "runs").iterdir()), [self.first])
        committed = (self.first / "run.json").stat().st_mtime_ns
        with patch.dict(os.environ, SIM_FAIL="21"):
            result = execute(self.plan, self.binary, self.out)
        self.assertEqual(1, result["results"]["case-0001"]["per_event"]["gamma_down"]["mean"])
        self.assertEqual(committed, (self.first / "run.json").stat().st_mtime_ns)
        with patch.dict(os.environ, SIM_FAIL="22"):
            self.assertEqual(execute(self.plan, self.binary, self.out), result)
        old = (self.out / "summary.json").read_bytes()
        (self.first / "time.csv").write_bytes(
            (self.first / "time.csv").read_bytes().replace(b",100,", b",100.0,")
        )
        with self.assertRaisesRegex(ValueError, "receipt"):
            execute(self.plan, self.binary, self.out)
        self.assertEqual((self.out / "summary.json").read_bytes(), old)

    def test_refuses_different_executable_or_plan(self):
        execute(self.plan, self.binary, self.out)
        self.path.write_bytes(self.path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "manifest"):
            execute(load_plan(self.path), self.binary, self.out)
        self.binary.write_bytes(self.binary.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "manifest"):
            execute(self.plan, self.binary, self.out)

    def test_invalid_simulator_output_is_never_published(self):
        for defect in ("energy", "time", "missing", "config"):
            with self.subTest(defect=defect), patch.dict(os.environ, SIM_CORRUPT=defect):
                with self.assertRaises(ValueError):
                    execute(self.plan, self.binary, self.out)
                self.assertFalse(self.first.exists())
                self.assertFalse((self.out / "summary.json").exists())

    def traces(self, limit):
        plan = json.loads(self.path.read_text())
        plan["seeds"] = [21]
        plan["base"].update({"trace-events": 1, "trace-limit": limit})
        self.path.write_text(json.dumps(plan))
        active = load_plan(self.path)
        result = execute(active, self.binary, self.out)
        self.assertEqual(result["results"]["case-0001"]["totals_by_seed"]["21"]["gamma_down"], 2)
        return active.cases["case-0001"] | {"seed": 21, "events": 2}

    def test_optional_trace_limits_reconcile_when_truncated(self):
        config = self.traces(2)
        self.assertIn("tracks.csv", validate(self.first, config)["files"])
        metadata = self.first / "run.json"
        fields = json.loads(metadata.read_text())
        fields["trace"]["segments"] = 1
        metadata.write_text(json.dumps(fields))
        with self.assertRaisesRegex(ValueError, "Truncated"):
            validate(self.first, config)

    def test_invalid_tracks_and_missing_trace_file_rejected(self):
        config = self.traces(4)
        trace = self.first / "tracks.csv"
        rows = trace.read_text().splitlines()
        for row, column, value in (
            (2, 0, "1"),
            (2, 1, "0"),
            (2, 2, "1"),
            (2, 3, "proton"),
            (2, 4, "3"),
            (2, 6, "nan"),
            (2, 8, "inf"),
            (2, 11, "0"),
            (2, 12, "1"),
            (2, 13, "-1"),
            (2, 14, "nan"),
            (3, 2, "0"),
            (3, 15, ""),
        ):
            changed = rows.copy()
            fields = changed[row].split(",")
            fields[column] = value
            changed[row] = ",".join(fields)
            trace.write_text("\n".join(changed) + "\n")
            with self.subTest(column=column, value=value), self.assertRaises(ValueError):
                validate(self.first, config)
        trace.unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            validate(self.first, config)

    def test_preinstalled_summary_is_never_replaced(self):
        with patch.dict(os.environ, SIM_FAIL="21"), self.assertRaises(ValueError):
            execute(self.plan, self.binary, self.out)
        marker = self.out / "summary.json"
        marker.write_text("keep me")
        with self.assertRaisesRegex(ValueError, "Summary"):
            execute(self.plan, self.binary, self.out)
        self.assertEqual(marker.read_text(), "keep me")

    @unittest.skipIf(os.name == "nt", "Uses POSIX advisory file locks")
    def test_output_is_exclusively_locked(self):
        from planetary_transport.experiments import _session

        with (
            _session(self.out, self.plan, {}),
            self.assertRaisesRegex(ValueError, "lock"),
            _session(self.out, self.plan, {}),
        ):
            self.fail("A competing writer acquired the same directory")

    def test_timeout_and_worker_bounds(self):
        for workers in (0, 5, True):
            with self.assertRaises(ValueError):
                execute(self.plan, self.binary, self.out, workers)
        with patch.dict(os.environ, SIM_SLEEP="1"), self.assertRaisesRegex(ValueError, "exceeded"):
            execute(self.plan, self.binary, self.out, timeout=0.05)
        self.assertFalse(self.first.exists())

    def test_foreign_folder_and_symlink_are_never_used(self):
        self.out.mkdir()
        (self.out / "unrelated.txt").write_text("keep me")
        with self.assertRaises(ValueError):
            execute(self.plan, self.binary, self.out)
        self.assertEqual([p.name for p in self.out.iterdir()], ["unrelated.txt"])
        link = self.out.parent / "redirect"
        link.symlink_to(self.out, target_is_directory=True)
        with self.assertRaises(ValueError):
            execute(self.plan, self.binary, link)
