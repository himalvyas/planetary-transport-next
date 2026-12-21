"""Offline release boundaries for builds, detached runs, replay and the Mac launcher."""

import copy
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import simulate
from planetary_transport.experiment_plan import DEFAULTS
from planetary_transport.experiment_results import HEADERS
from planetary_transport.experiments import _receipt
from planetary_transport.native import build, validate_existing
from planetary_transport.replay import freeze
from planetary_transport.replay import main as replay
from planetary_transport.studio_server import example, payload, zip_bytes

ROOT = Path(__file__).resolve().parents[1]


def vacuum(folder):
    """One gamma ray, one annulus and no real simulation dependency."""
    folder.mkdir()
    config = DEFAULTS | {
        "events": 1,
        "seed": 21,
        "body": "vacuum",
        "source": "gamma",
        "direction": "vertical",
        "rings": 1,
        "radius-m": 1,
        "energy-bins": 1,
        "time-bins": 1,
        "time-max-ns": 10000,
    }
    record = {
        "schema_version": 1,
        "status": "complete",
        "geant4": 1120,
        "events_completed": 1,
        "config": {key.replace("-", "_"): value for key, value in config.items()},
        "resolved": {
            "ground": "none",
            "atmosphere": "none",
            "column_kg_m2": 0,
            "ground_density_kg_m3": 0,
            "subsurface": [],
        },
        "trace": {"segments": 0, "truncated": False},
    }
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    rows = {name: [header] for name, header in HEADERS.items() if name != "tracks"}
    rows["events"].append("0,0,1,0,1,0,0,1,0,0,0")
    for channel in ("neutron,down", "neutron,up", "gamma,down", "gamma,up"):
        n = int(channel == "gamma,down")
        rows["radial"].append(f"{channel},0,0,1,{math.pi},{n},{n},0,0,0,0,0")
        rows["energy"].append(f"{channel},0,0,0.001,20,{n}")
        rows["time"].append(f"{channel},0,0,0,10000,{n}")
    for key, contents in rows.items():
        (folder / (key + ".csv")).write_text("\n".join(contents) + "\n", encoding="ascii")
    return validate_existing(folder)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source = sample"
        self.source.mkdir()
        (self.source / "CMakeLists.txt").touch()
        self.build = self.root / "build with spaces"
        self.build.mkdir()
        self.folder = self.root / "detached run"

    def test_reuse_only_matching_cmake_build(self):
        cache = self.build / "CMakeCache.txt"
        unrelated = self.build / "notes.txt"
        unrelated.write_text("preserve")
        with (
            patch("planetary_transport.native.shutil.which", return_value="cmake"),
            patch("planetary_transport.native.configure_environment", return_value=None),
            patch("planetary_transport.native.subprocess.run") as run,
        ):
            with self.assertRaisesRegex(ValueError, "empty"):
                build(self.source, self.build)
            cache.write_text(f"CMAKE_HOME_DIRECTORY:INTERNAL={self.root}\n")
            with self.assertRaisesRegex(ValueError, "different source"):
                build(self.source, self.build)
            home = f"CMAKE_HOME_DIRECTORY:INTERNAL={self.source}\n"
            cache.write_text(home + f"CMAKE_CACHEFILE_DIR:INTERNAL={self.root}\n")
            with self.assertRaisesRegex(ValueError, "different build"):
                build(self.source, self.build)
            run.assert_not_called()
            cache.write_text(home + f"CMAKE_CACHEFILE_DIR:INTERNAL={self.build}\n")
            exe = self.build / ("planetary-run.exe" if os.name == "nt" else "planetary-run")
            exe.touch()
            self.assertEqual(build(self.source, self.build), exe.resolve())
            self.assertEqual(run.call_count, 2)
            self.assertIn(str(self.build), run.call_args_list[0].args[0])
            self.assertEqual(unrelated.read_text(), "preserve")

    @unittest.skipIf(os.name == "nt", "POSIX symlink permissions")
    def test_cli_preserves_terminal_symlink_for_guard(self):
        destination = self.root / "build-link"
        destination.symlink_to(self.build, target_is_directory=True)
        with (
            patch("planetary_transport.native.shutil.which", return_value="cmake"),
            patch("planetary_transport.native.subprocess.run") as run,
            redirect_stderr(io.StringIO()) as error,
        ):
            self.assertEqual(simulate.main(["--build-dir", str(destination), "build"]), 1)
            self.assertIn("symlink", error.getvalue())
            run.assert_not_called()
            self.assertEqual(list(self.build.iterdir()), [])

    def test_standalone_receipt_and_replay_reject_changed_files(self):
        result = vacuum(self.folder)
        marker = self.folder / "receipt.json"
        identity = {"plan_sha256": "a" * 64, "binary_sha256": "b" * 64}
        marker.write_bytes(_receipt(("case-0001", 21), result, identity))
        self.assertEqual(validate_existing(self.folder), result)
        original = json.loads(marker.read_bytes())
        for field, value in [
            ("seed", 22),
            ("geant4", 999),
            ("files", {}),
            ("totals", {}),
            ("case", "other"),
            ("binary_sha256", "invalid"),
            ("plan_sha256", "invalid"),
        ]:
            marker.write_text(json.dumps(original | {field: value}))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "receipt"):
                validate_existing(self.folder)
        marker.write_text(json.dumps(original))
        energy = self.folder / "energy.csv"
        # An innocuous formatting change leaves the physics unchanged and the hash different.
        energy.write_bytes(energy.read_bytes().replace(b",20,", b",20.0,"))
        output = self.root / "changed.html"
        with self.assertRaisesRegex(ValueError, "receipt"):
            replay([str(self.folder), "--out", str(output)])
        self.assertFalse(output.exists())

    def test_unreadable_and_oversized_receipts_are_not_trusted(self):
        vacuum(self.folder)
        receipt = self.folder / "receipt.json"
        receipt.write_bytes(b"x" * 65_537)
        with self.assertRaisesRegex(ValueError, "bounded"):
            validate_existing(self.folder)
        receipt.unlink()
        if os.name != "nt":
            receipt.symlink_to(self.root / "absent")
            with self.assertRaisesRegex(ValueError, "receipt"):
                validate_existing(self.folder)

    def test_zip_round_trip_preserves_checksums_and_exports(self):
        result = vacuum(self.folder)
        archive = zip_bytes(self.folder, result["files"])
        exported = self.root / "extracted"
        exported.mkdir()
        with zipfile.ZipFile(io.BytesIO(archive)) as zip_file:
            for name in [*result["files"], "SHA256SUMS"]:
                (exported / name).write_bytes(zip_file.read(name))
        self.assertEqual(validate_existing(exported), result)
        output = self.root / "clean.html"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(replay([str(exported), "--out", str(output)]), 0)
        self.assertIn(b"embedded-run", output.read_bytes())
        with self.assertRaises(FileExistsError):
            replay([str(exported), "--out", str(output)])

    def test_private_annotations_stay_out_of_html_and_public_metadata(self):
        result = vacuum(self.folder)
        marker = self.folder / "run.json"
        run = json.loads(marker.read_bytes())
        run["local_note"] = "MY-PRIVATE-NOTE"
        run["resolved"]["note"] = "MY-PRIVATE-NOTE"
        run["trace"]["annotation"] = "MY-PRIVATE-NOTE"
        marker.write_text(json.dumps(run))
        with self.assertRaisesRegex(ValueError, "changed"):
            payload(self.folder, result)
        clean = payload(self.folder, validate_existing(self.folder))
        self.assertNotIn("MY-PRIVATE-NOTE", json.dumps(clean))
        self.assertNotIn(b"MY-PRIVATE-NOTE", freeze(clean))
        self.assertIn("MY-PRIVATE-NOTE", marker.read_text())

    def test_sample_with_annotations_still_exports_the_same_payload(self):
        source = example()
        annotated = copy.deepcopy(source)
        for obj in (
            annotated,
            annotated["run"],
            annotated["run"]["config"],
            annotated["run"]["resolved"]["subsurface"][0],
            annotated["tracks"][0],
            annotated["files"],
            annotated["energy"],
            annotated["ground"][0],
        ):
            obj["extra"] = "MY-PRIVATE-NOTE"
        self.assertEqual(freeze(source), freeze(annotated))
        self.assertIn("extra", annotated)

    @unittest.skipIf(os.name == "nt", "Mac launcher uses bash")
    def test_launcher_flags_survive_missing_and_present_tools(self):
        checkout = self.root / "planetary-transport-next"
        checkout.mkdir()
        script = checkout / "Open Studio.command"
        shutil.copyfile(ROOT / script.name, script)
        (checkout / "simulate.py").write_text("import json,sys\nprint(json.dumps(sys.argv[1:]))\n")
        tools = self.root / "bin"
        tools.mkdir()
        (tools / "python3").symlink_to(sys.executable)
        (tools / "dirname").symlink_to(shutil.which("dirname"))
        flags = ["--no-open", "--port", "46100"]

        def run(launcher, *args):
            proc = subprocess.run(
                ["/bin/bash", str(launcher), *args],
                env={"HOME": str(self.root), "PATH": str(tools), "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
            )
            return json.loads(proc.stdout.splitlines()[-1])

        self.assertEqual(run(script, *flags), ["studio", "--preview", *flags])
        for tool in ("cmake", "geant4-config"):
            (tools / tool).symlink_to(shutil.which("true"))
        self.assertEqual(run(script, *flags), ["studio", *flags])
        self.assertEqual(run(script, "--preview", *flags), ["studio", "--preview", *flags])
