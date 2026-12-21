"""Build, execute and audit the Geant4 process without invoking a command shell."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .experiment_results import validate


def configure_environment() -> str | None:
    """Read Geant4's own data paths. Only this process and children are affected."""
    config = shutil.which("geant4-config")
    if not config:
        return None
    prefix = subprocess.check_output([config, "--prefix"], text=True).strip()
    if "GEANT4_DATA_DIR" not in os.environ:
        lines = subprocess.check_output([config, "--datasets"], text=True).splitlines()
        for line in lines:
            parts = line.split(maxsplit=2)
            if len(parts) != 3:
                continue
            _, variable, directory = parts
            if variable.startswith("G4") and variable.endswith("DATA") and Path(directory).is_dir():
                os.environ.setdefault(variable, directory)
    return prefix


def _check_build_directory(source: Path, folder: Path) -> None:
    """Only initialise an empty directory or reuse this exact CMake project."""
    if folder.is_symlink() or source.resolve() == folder.resolve():
        raise ValueError("Use a separate build directory without a symlink")
    if not folder.exists():
        return
    if not folder.is_dir():
        raise ValueError("Expected a build directory")
    if not any(folder.iterdir()):
        return

    cache = folder / "CMakeCache.txt"
    if cache.is_symlink() or not cache.is_file():
        raise ValueError("Choose an empty build directory or a matching CMake build")
    # CMake writes unquoted internal paths. Spaces and '=' belong to the path.
    settings = {}
    with cache.open(encoding="utf-8", errors="surrogateescape") as stream:
        for line in stream:
            name, sep, value = line.rstrip("\r\n").partition("=")
            if sep and name in ("CMAKE_HOME_DIRECTORY:INTERNAL", "CMAKE_CACHEFILE_DIR:INTERNAL"):
                if name in settings or not value or not Path(value).is_absolute():
                    raise ValueError("Invalid CMake build paths")
                settings[name] = Path(value).resolve()
    if settings.get("CMAKE_HOME_DIRECTORY:INTERNAL") != source.resolve():
        raise ValueError("The existing CMake build belongs to a different source directory")
    if settings.get("CMAKE_CACHEFILE_DIR:INTERNAL", folder.resolve()) != folder.resolve():
        raise ValueError("The CMake cache was created for a different build directory")


def build(source: Path, folder: Path, jobs: int = 1) -> Path:
    if not (source / "CMakeLists.txt").is_file():
        raise ValueError("Point the build at the simulation source directory")
    if not shutil.which("cmake"):
        raise ValueError("CMake is required to build the transport engine")
    _check_build_directory(source, folder)
    if not 1 <= jobs <= 4:
        raise ValueError("Choose 1 to 4 build jobs")
    cfg = [
        "cmake",
        "-S",
        str(source),
        "-B",
        str(folder),
        "-DWITH_GEANT4=ON",
        "-DCMAKE_BUILD_TYPE=Release",
    ]
    prefix = configure_environment()
    prefixes = [prefix] if prefix else []
    # macOS installations with Qt support often need the matching keg-only prefix.
    if sys.platform == "darwin" and prefix and not os.environ.get("Qt5_DIR"):
        for home in ("/usr/local/opt/qt@5", "/opt/homebrew/opt/qt@5"):
            if Path(home, "lib/cmake/Qt5").is_dir():
                prefixes.append(home)
    if prefixes:
        cfg.append("-DCMAKE_PREFIX_PATH=" + ";".join(prefixes))
    subprocess.run(cfg, stdout=sys.stderr, check=True)
    subprocess.run(
        [
            "cmake",
            "--build",
            str(folder),
            "--config",
            "Release",
            "--target",
            "planetary-run",
            "--parallel",
            str(jobs),
        ],
        stdout=sys.stderr,
        check=True,
    )
    name = "planetary-run.exe" if os.name == "nt" else "planetary-run"
    for path in [folder / name, folder / "Release" / name]:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"Could not locate {name} in {folder}")


def validate_existing(folder: Path):
    """Check schema, counts, material masses, bins and units in a finished run."""
    marker = folder / "run.json"
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 1048576:
        raise ValueError("Expected a regular, bounded run.json")
    config = json.loads(marker.read_text(encoding="utf-8"))["config"]
    if not isinstance(config, dict):
        raise ValueError("Missing run configuration")
    if not config.keys() >= {"events", "seed"}:
        raise ValueError("Run needs both events and seed")
    settings = {k.replace("_", "-"): v for k, v in config.items()}
    return validate(folder, settings)


def run_once(binary: Path, flags: list[str], *, timeout: float | None = None) -> dict:
    """Run an argument vector and return verified metrics from a new directory."""
    if flags.count("--out") != 1 or flags[-1] == "--out":
        raise ValueError("Provide one --out NEW_DIRECTORY")
    folder = Path(flags[flags.index("--out") + 1])
    if os.path.lexists(folder):
        raise FileExistsError(f"Choose a new output directory. Already exists: {folder}")
    env = {**os.environ, "G4FORCENUMBEROFTHREADS": "1", "OMP_NUM_THREADS": "1"}
    # Geant4 can write long physics tables and cleanup messages. Keep process
    # diagnostics off stdout so the caller can consume one JSON object.
    with tempfile.TemporaryFile("w+b") as log:
        proc = subprocess.run(
            [str(binary.resolve()), *flags],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            timeout=timeout,
            check=False,
        )
        size = log.tell()
        if proc.returncode:
            log.seek(0)
            prefix = log.read(1600)
            log.seek(max(1600, size - 1600))
            tail = log.read()
            raise RuntimeError(
                f"Geant4 exited {proc.returncode}\n"
                + (prefix + (b"\n...\n" if size > 3200 else b"") + tail).decode(errors="replace")
            )
        log.seek(max(0, size - 4096))
        if b"G4Cache" in log.read():
            print("Geant4 emitted G4Cache cleanup warnings. Checking all result files.", file=sys.stderr)
    return validate_existing(folder)
