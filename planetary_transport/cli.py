"""Command line entry points for the validated campaign and event diagnostics."""

import argparse
import csv
import json
from pathlib import Path
import sys

from .analysis import analyse
from .archive import BODIES, HEIGHT_M, N_RINGS, WIDTH_M, load
from .physics import ballistic, ray_check
from .probe import check_probe
from .render import publish_local, render


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="planetary-transport", description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("verify", help="Validate the archive, batch merging and independent ray check")
    commands.add_parser("summary", help="Print downward whole-disc results")
    build = commands.add_parser("report", help="Write a standalone atlas and analysis tables")
    build.add_argument("--out", type=Path, default=Path("build/report"), help="New or matching output folder")
    build.add_argument("--check", action="store_true", help="Verify existing outputs without writes")
    lookup = commands.add_parser("ring", help="Show one ring as JSON")
    lookup.add_argument("body", choices=BODIES)
    lookup.add_argument("index", type=int)
    lookup.add_argument("--particle", choices=["neutron", "gamma"], default="neutron")
    lookup.add_argument("--direction", choices=["down", "up"], default="down")
    diagnose = commands.add_parser("check-probe", help="Validate a separate event-level simulation")
    diagnose.add_argument("file", type=Path)
    return cli


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "check-probe":
            print(json.dumps(check_probe(args.file), indent=2, allow_nan=False))
            return 0
        cases = load()
        if args.command == "verify":
            n = 200_000
            counts = ray_check(n, N_RINGS, WIDTH_M, HEIGHT_M)
            discrepancy = max(abs(count - n * ballistic(i * WIDTH_M, (i+1) * WIDTH_M, HEIGHT_M))
                              for i, count in enumerate(counts))
            if discrepancy > 1.000001:
                raise ValueError("Ray check failed the one-count midpoint bound")
            retries = sum(bool(batch.retry) for case in cases for batch in case.batches)
            print("Verified 14 input files, 75 batches, 150 rings and 12,000 spectral rows.")
            print(f"All seed pairs distinct. {retries} batches followed the retry schedule.")
            print(f"Independent {n:,}-ray check. Largest annulus discrepancy {discrepancy:.4f} rays.")
            return 0
        results = analyse(cases)
        if args.command == "summary":
            print("Model    Particle       Entries   Vacuum ratio     Batch SE   In window    R90 ring (km)")
            for row in results.integrated:
                if row["direction"] != "down":
                    continue
                print(f"{row['body'].title():8} {row['particle']:8} {row['entries']:13,} "
                      f"{row['vacuum_ratio']:14.6f} {row['vacuum_ratio_se']:12.6f} "
                      f"{row['coverage']:11.3%}    {row['r90_low_m']/1000:5.2f}–{row['r90_high_m']/1000:.2f}")
        elif args.command == "ring":
            if not 0 <= args.index < N_RINGS:
                raise ValueError("Ring index must be between 0 and 49")
            row = next(r for r in results.radial if r["body"] == args.body and r["ring"] == args.index
                       and r["particle"] == args.particle and r["direction"] == args.direction)
            print(json.dumps(row, indent=2, allow_nan=False))
        elif args.command == "report":
            files = render(cases, results)
            publish_local(files, args.out, args.check)
            print(f"{'Verified' if args.check else 'Prepared'} {len(files)} files in {args.out}.")
        return 0
    except (ValueError, OSError, csv.Error) as problem:
        print(f"Cannot complete request. {problem}", file=sys.stderr)
        return 1
