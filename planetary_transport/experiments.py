"""Preview, run and resume a bounded matrix of planetary-run simulations.

    python3 -m planetary_transport.experiments examples/plan.json --dry-run
    python3 -m planetary_transport.experiments examples/plan.json \
        --binary build/planetary-run --out runs/control

A matching invocation checks the content of committed runs and executes only
missing replicates. A changed executable, plan or shard requires a separate
output directory. Failed attempts stay isolated from committed results.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp
from threading import Event

from .experiment_plan import Plan, load_plan, require
from .experiment_results import aggregate, digest, validate


def _json(obj):
    return (json.dumps(obj, allow_nan=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _same(path, data):
    require(
        not path.is_symlink()
        and path.is_file()
        and path.stat().st_size == len(data)
        and path.read_bytes() == data,
        f"Missing or changed {path.name}. Use a new output folder.",
    )


@contextmanager
def _session(root: Path, plan: Plan, identity: dict):
    """Lock an owned directory for the lifetime of this process. No stale PID files."""
    require(not root.is_symlink(), "Output may not be a symlink")
    root.mkdir(exist_ok=True, parents=True)
    manifest = root / "manifest.json"
    runs = root / "runs"
    staging = root / "attempts"
    raw = _json(identity)
    if not any(root.iterdir()):
        # The first writer exclusively claims a new directory. Never adopt files.
        with manifest.open("xb") as fp:
            fp.write(raw)
        with (root / "plan.json").open("xb") as fp:
            fp.write(plan.raw)
        runs.mkdir()
        staging.mkdir()
    _same(manifest, raw)
    _same(root / "plan.json", plan.raw)
    for path in (runs, staging):
        require(path.is_dir() and not path.is_symlink(), f"Invalid workspace component {path.name}")
    with manifest.open("rb") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Could not lock output. Another runner may be active.") from error
        yield


def _command(binary: Path, output: Path, config: dict):
    args = [str(binary), "--out", str(output)]
    for key, value in sorted(config.items()):
        if value != "":
            args.extend((f"--{key}", str(value)))
    return args


def _launch(args, attempt: Path, cancel: Event, timeout: float | None):
    """Never pass plan values to a shell. Ensure cancellation reaps child processes."""
    log = attempt / "process.log"
    start = time.monotonic()
    with (
        log.open("xb") as stream,
        subprocess.Popen(
            args,
            cwd=attempt,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            env={**os.environ, "G4FORCENUMBEROFTHREADS": "1", "OMP_NUM_THREADS": "1"},
        ) as process,
    ):
        try:
            while process.poll() is None:
                if cancel.is_set():
                    raise InterruptedError("Experiment cancelled")
                if timeout is not None and time.monotonic() - start > timeout:
                    raise TimeoutError(f"Run exceeded {timeout:g} seconds. See {log}")
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        require(process.returncode == 0, f"Simulator exited with status {process.returncode}. See {log}")


def _job_name(key):
    name, seed = key
    return f"{name}-seed-{seed}"


def _receipt(key, result, identity):
    return _json(
        {
            "case": key[0],
            "seed": key[1],
            "binary_sha256": identity["binary_sha256"],
            "plan_sha256": identity["plan_sha256"],
            **result,
        }
    )


def execute(
    plan: Plan,
    binary: Path,
    root: Path,
    workers: int = 1,
    timeout: float | None = None,
) -> dict:
    """Commit each fully checked output with a single same-volume directory rename."""
    require(type(workers) is int and 1 <= workers <= 4, "Choose one to four workers")
    require(timeout is None or 0 < timeout < math.inf, "Timeout must be positive and finite")
    binary = binary.resolve(strict=True)
    require(binary.is_file() and os.access(binary, os.X_OK), "Binary must be executable")
    root = root.absolute()
    identity = plan.describe() | {"binary_sha256": digest(binary)}
    jobs = {
        (name, seed): config | {"seed": seed, "events": plan.events}
        for name, config in plan.cases.items()
        for seed in plan.seeds
    }
    runs = root / "runs"
    summary = root / "summary.json"
    cancel = Event()

    def launch(key):
        if cancel.is_set():
            return None
        label = _job_name(key)
        target = runs / label
        attempt = Path(mkdtemp(prefix=label + "-", dir=root / "attempts"))
        output = attempt / "output"
        try:
            require(digest(binary) == identity["binary_sha256"], "Executable changed during run")
            _launch(_command(binary, output, jobs[key]), attempt, cancel, timeout)
            result = validate(output, jobs[key])
            require(digest(binary) == identity["binary_sha256"], "Executable changed during run")
            with (output / "receipt.json").open("xb") as fp:
                fp.write(_receipt(key, result, identity))
            require(not os.path.lexists(target), f"Refusing to replace {target}")
            output.rename(target)
            return result
        except Exception as error:
            cancel.set()
            raise ValueError(f"{label} failed. Inspect {attempt}. {error}") from error

    with _session(root, plan, identity):
        known = {_job_name(key) for key in jobs}
        require(all(child.name in known for child in runs.iterdir()), "Unexpected run in output folder")
        verified = {}
        for key, cfg in jobs.items():
            job = runs / _job_name(key)
            if os.path.lexists(job):
                result = validate(job, cfg)
                _same(job / "receipt.json", _receipt(key, result, identity))
                verified[key] = result
        pending = [key for key in jobs if key not in verified]
        require(not pending or not os.path.lexists(summary), "Summary present but a run is missing")
        print(f"{len(verified)} verified, {len(pending)} to run", file=sys.stderr, flush=True)
        if pending:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                try:
                    futures = {pool.submit(launch, key): key for key in pending}
                    for future in as_completed(futures):
                        key = futures[future]
                        result = future.result()
                        if result is not None:
                            verified[key] = result
                            print(f"Committed {_job_name(key)}", file=sys.stderr, flush=True)
                except BaseException:
                    cancel.set()
                    raise
        require(len(verified) == len(jobs), "Incomplete matrix")
        combined = identity | aggregate(plan, verified)
        raw = _json(combined)
        if os.path.lexists(summary):
            _same(summary, raw)
        else:
            with NamedTemporaryFile(dir=root / "attempts", delete=False) as fp:
                fp.write(raw)
            # A hard link atomically publishes the file but cannot overwrite an existing path.
            tmp = Path(fp.name)
            os.link(tmp, summary)
            tmp.unlink()
        return combined


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("plan", type=Path)
    parser.add_argument("--binary", type=Path, help="Path to the planetary-run executable")
    parser.add_argument("--out", type=Path, help="New output directory or matching interrupted experiment")
    parser.add_argument(
        "--dry-run", action="store_true", help="Validate and print the plan without writing files"
    )
    parser.add_argument(
        "--workers", type=int, choices=range(1, 5), default=1, help="Concurrent processes (default 1)"
    )
    parser.add_argument("--timeout", type=float, help="Time limit in seconds per new simulation")
    parser.add_argument("--max-runs", type=int, default=256, help="Run budget, default 256 and at most 4096")
    parser.add_argument(
        "--max-events", type=int, help="Additional hard cap on total events in the complete matrix"
    )
    args = parser.parse_args(argv)
    try:
        plan = load_plan(args.plan, args.max_runs, args.max_events)
        require(args.timeout is None or 0 < args.timeout < math.inf, "Timeout must be positive and finite")
        if args.dry_run:
            data = plan.describe()
        else:
            require(args.binary and args.out, "--binary and --out are required unless previewing")
            data = execute(plan, args.binary, args.out, args.workers, args.timeout)
        sys.stdout.write(_json(data).decode("utf-8"))
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Re-run the same command to resume.", file=sys.stderr)
        return 130
    except (ValueError, OSError, KeyError, TypeError, OverflowError, csv.Error, RecursionError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
