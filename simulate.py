#!/usr/bin/env python3
"""Run a fresh simulation, validate native physics controls or execute a parameter sweep.

    python3 simulate.py studio
    python3 simulate.py demo
    python3 simulate.py run --body moon --events 50 --out runs/moon
    python3 simulate.py run --help
    python3 simulate.py check
    python3 simulate.py sweep examples/plan.json --dry-run
    python3 simulate.py sweep examples/plan.json --out runs/plan
    python3 simulate.py validate runs/moon
    python3 simulate.py replay runs/moon --out moon.html

Global options precede the command. Supply --binary PATH to use an existing build.
"""

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from planetary_transport import experiments
from planetary_transport.native import (
    build,
    configure_environment,
    run_once,
    validate_existing,
)

ROOT = Path(__file__).resolve().parent
DEMO = [
    "--body",
    "mars",
    "--physics",
    "FTFP_BERT",
    "--events",
    "64",
    "--seed",
    "317",
    "--source",
    "gamma",
    "--lines",
    "0.511:2,1.275:1",
    "--height-m",
    "60",
    "--direction",
    "cone",
    "--cone-deg",
    "18",
    "--tilt-deg",
    "8",
    "--disc-radius-m",
    "1",
    "--surface-pressure-pa",
    "650",
    "--layers",
    "20",
    "--ground",
    "sand",
    "--upper-depth-m",
    "0.08",
    "--lower-ground",
    "basalt",
    "--lower-water-fraction",
    "0.05",
    "--radius-m",
    "50",
    "--rings",
    "10",
    "--depth-m",
    "0.3",
    "--depth-bins",
    "6",
    "--time-max-ns",
    "1500",
    "--time-bins",
    "30",
    "--energy-bins",
    "48",
]


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--binary", type=Path, help="Existing planetary-run executable")
    cli.add_argument("--build-dir", type=Path, default=ROOT / "build" / "native")
    cli.add_argument("--jobs", type=int, choices=(1, 2, 3, 4), default=1, help="CMake build workers")
    cli.add_argument(
        "command",
        choices=("build", "run", "demo", "sweep", "validate", "check", "studio", "replay"),
        nargs="?",
        default="demo",
    )
    cli.add_argument("args", nargs=argparse.REMAINDER)
    options = cli.parse_args(argv)
    cmd, args = options.command, options.args
    try:
        if cmd == "replay":
            from planetary_transport.replay import main as replay

            return replay(args)
        if cmd == "studio":
            from planetary_transport.studio_server import serve

            if "--preview" in args or "--help" in args or "-h" in args:
                return serve(None, args)
        if cmd == "validate":
            if len(args) != 1:
                cli.error("validate takes one completed run directory")
            info = validate_existing(Path(args[0]))
            print(json.dumps(info, indent=2, allow_nan=False))
            return 0
        if cmd == "sweep" and ("--dry-run" in args or "--help" in args):
            return experiments.main(args)
        if cmd in ("build", "check") and args:
            cli.error(f"{cmd} takes no additional arguments")
        if cmd == "demo" and args and (len(args) != 2 or args[0] != "--out"):
            cli.error("demo takes an optional --out NEW_DIRECTORY. For custom settings use run.")
        if cmd == "sweep" and any(x.split("=")[0] == "--binary" for x in args):
            cli.error("Provide --binary before sweep")
        if options.binary:
            configure_environment()
            binary = options.binary.resolve(strict=True)
        else:
            binary = build(ROOT / "simulation", options.build_dir.absolute(), options.jobs)
        if cmd == "studio":
            return serve(binary, args)
        if cmd == "build":
            print(binary)
            return 0
        if cmd == "sweep":
            return experiments.main([*args, "--binary", str(binary)])
        if cmd == "check":
            from planetary_transport.controls import check_engine

            check_engine(binary)
            return 0
        if cmd == "demo":
            if not args:
                args = ["--out", datetime.now().strftime("runs/mars-%Y%m%d-%H%M%S-%f")]
            args = DEMO + args
        if args == ["--help"] or not args:
            return subprocess.run([str(binary), "--help"]).returncode
        info = run_once(binary, args)
        result = {
            "output": args[args.index("--out") + 1],
            "geant4": info["geant4"],
            "totals": info["totals"],
        }
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Incomplete runs have no final run.json.", file=sys.stderr)
        return 130
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        TypeError,
        csv.Error,
        OverflowError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Cannot complete {cmd}. {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
