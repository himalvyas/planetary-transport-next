"""Local, single-user Geant4 workbench with bounded, cancellable simulations."""

from __future__ import annotations

import argparse
import csv
import io
import json
import secrets
import tempfile
import threading
import time
import webbrowser
from collections import OrderedDict
from functools import partial
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .experiment_plan import DEFAULTS, read_json, validate_config
from .experiment_results import digest, validate
from .experiments import _command, _launch

ASSETS = Path(__file__).with_name("studio")
STATIC = {"style.css": "text/css", "app.js": "text/javascript", "tracks.js": "text/javascript"}
PRESET = dict(
    body="mars",
    source="mixed",
    direction="cone",
    **{
        "events": 24,
        "seed": 317,
        "physics": "FTFP_BERT_HP",
        "height-m": 120,
        "disc-radius-m": 4,
        "mean-neutrons": 2,
        "mean-gammas": 4,
        "cone-deg": 35,
        "ground": "sand",
        "upper-depth-m": 0.08,
        "lower-ground": "basalt",
        "layers": 20,
        "rings": 20,
        "radius-m": 160.0,
        "depth-bins": 12,
        "depth-m": 0.3,
        "energy-bins": 48,
        "time-bins": 60,
        "time-max-ns": 20000.0,
        "trace-events": 8,
        "trace-limit": 8000,
    },
)


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def bounded(raw):
    """Keep interactive runs small. Larger campaigns use the command line."""
    cfg = DEFAULTS | {"events": 48, "seed": 317, "trace-limit": 8000} | raw
    validate_config(cfg)
    for key, bound in {
        "events": 4096,
        "trace-events": 200,
        "trace-limit": 12000,
        "rings": 100,
        "depth-bins": 60,
        "layers": 100,
        "energy-bins": 200,
        "time-bins": 200,
    }.items():
        if cfg[key] > bound:
            raise ValueError(f"Use {key} <= {bound} here. Larger runs use the command line.")
    if cfg["source"] == "mixed" and cfg["events"] * (cfg["mean-neutrons"] + cfg["mean-gammas"]) > 4096:
        raise ValueError("Reduce source means or events to at most 4096 expected primaries.")
    return cfg


def rows(folder, name):
    with (folder / (name + ".csv")).open(encoding="ascii", newline="") as f:
        for row in csv.DictReader(f):
            yield {
                k: v
                if k in ("particle", "direction", "process", "material")
                else int(v)
                if v.isdecimal()
                else float(v)
                for k, v in row.items()
            }


def public_run(meta):
    """Expose only engine fields, even when an owner annotated their local run."""
    run = {key: meta[key] for key in ("schema_version", "status", "geant4", "events_completed")}
    keys = {key.replace("-", "_") for key in DEFAULTS} | {"events", "seed"}
    run["config"] = {key: value for key, value in meta["config"].items() if key in keys}
    if "trace" in meta:
        run["trace"] = {key: meta["trace"][key] for key in ("segments", "truncated")}
    site = meta["resolved"]
    run["resolved"] = {
        key: site[key] for key in ("atmosphere", "ground", "column_kg_m2", "ground_density_kg_m3")
    }
    run["resolved"]["subsurface"] = [
        {key: slab[key] for key in ("top_m", "bottom_m", "density_kg_m3", "material")}
        for slab in site["subsurface"]
    ]
    return run


def payload(folder: Path, checked: dict):
    """Condense only additive tallies. Retain trace coordinates at recorded precision."""
    with (folder / "run.json").open("rb") as f:
        raw = f.read(1_048_577)
    if sha256(raw).hexdigest() != checked["files"]["run.json"]:
        raise ValueError("Run metadata changed during export")
    meta = public_run(read_json(raw))
    d = {
        "run": meta,
        "totals": checked["totals"],
        "files": checked["files"],
        "radial": list(rows(folder, "radial")),
        "layers": list(rows(folder, "layers")),
        "tracks": list(rows(folder, "tracks")) if (folder / "tracks.csv").exists() else [],
    }
    for name in ("energy", "time"):
        hist = {}
        for r in rows(folder, name):
            key = r["particle"] + "_" + r["direction"]
            bins = hist.setdefault(key, [0] * meta["config"][name + "_bins"])
            bins[r["bin"]] += r["entries"]
        d[name] = hist
    depths = {}
    for r in rows(folder, "ground"):
        layer = depths.setdefault(
            r["depth_bin"], dict(top=r["top_m"], bottom=r["bottom_m"], joules=0.0, kg=0.0)
        )
        layer["joules"] += r["deposited_J"]
        layer["kg"] += r["mass_kg"]
    d["ground"] = list(depths.values())
    return d


def example():
    data = read_json((ASSETS / "sample.json").read_bytes())
    fields = data.pop("track_fields")
    data["tracks"] = [dict(zip(fields, row, strict=True)) for row in data["tracks"]]
    return data


def zip_bytes(folder, file_hashes):
    buffer = io.BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as z:
        for name, expected in sorted(file_hashes.items()):
            raw = (folder / name).read_bytes()
            if sha256(raw).hexdigest() != expected:
                raise ValueError("Run changed during export")
            z.writestr(name, raw)
        z.writestr("SHA256SUMS", "".join(f"{h}  {n}\n" for n, h in sorted(file_hashes.items())))
    return buffer.getvalue()


class Session:
    """A run has one writer. Results become visible only after reconciliation."""

    def __init__(self, folder: Path, binary: Path | None):
        self.folder = folder
        self.binary = binary.resolve() if binary is not None else None
        self.fingerprint = digest(self.binary) if binary is not None else "preview"
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.worker = None
        self.active = None
        self.cache = OrderedDict()
        self.last = {"state": "idle"}

    def state(self):
        with self.lock:
            return self.last.copy()

    def start(self, raw):
        if self.binary is None:
            raise ValueError("Preview mode. Start the native engine to run new settings.")
        cfg = bounded(raw)
        key = sha256(self.fingerprint.encode() + encode(cfg)).hexdigest()
        with self.lock:
            if self.active is not None:
                raise ValueError("A run is already active")
            if digest(self.binary) != self.fingerprint:
                raise ValueError("The executable changed. Restart the workbench.")
            if key in self.cache:
                self.cache.move_to_end(key)
                self.last = {"state": "ready", "id": key, "cached": True}
            else:
                self.active = key
                self.last = {"state": "running", "id": key}
                self.cancelled.clear()
                self.worker = threading.Thread(target=self._execute, args=(cfg, key), daemon=False)
                self.worker.start()
            return self.last.copy()

    def _execute(self, cfg, key):
        started = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(dir=self.folder) as attempt:
                work = Path(attempt)
                folder = work / "run"
                _launch(_command(self.binary, folder, cfg), work, self.cancelled, 300)
                checked = validate(folder, cfg)
                if digest(self.binary) != self.fingerprint:
                    raise ValueError("The executable changed during this run")
                data = encode(payload(folder, checked))
                raw = zip_bytes(folder, checked["files"])
            final = {
                "state": "ready",
                "id": key,
                "cached": False,
                "seconds": round(time.monotonic() - started, 2),
            }
        except Exception as exc:
            # Do not expose machine paths or stale temporary log locations in the UI.
            reason = str(exc).split(" See ")[0].replace(str(self.folder), "(temporary run)")
            final = {"state": "error", "error": reason[:300]}
        with self.lock:
            if self.cancelled.is_set():
                final = {"state": "cancelled"}
            elif final["state"] == "ready":
                self.cache[key] = (data, raw)
                while len(self.cache) > 4:
                    self.cache.popitem(last=False)
            self.last, self.active = final, None

    def stop(self):
        with self.lock:
            if self.active is not None:
                self.cancelled.set()
            return self.last.copy()

    def get(self, key, archive=False):
        with self.lock:
            if key not in self.cache:
                raise ValueError("Result expired. Run these settings again.")
            return self.cache[key][int(archive)]


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, session, token, **kwargs):
        self.session, self.token = session, token
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass

    def _reply(self, content, mime="application/json", code=200):
        if not isinstance(content, bytes):
            content = encode(content)
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def _allowed(self, token=True):
        host = "127.0.0.1:" + str(self.server.server_port)
        ok = self.headers.get("Host") == host and self.headers.get("Origin") in (None, "http://" + host)
        if token:
            ok &= secrets.compare_digest(self.headers.get("X-Studio", "").encode(), self.token)
        if not ok:
            self._reply({"error": "Forbidden"}, code=403)
        return ok

    def do_GET(self):
        if not self._allowed(False):
            return
        if self.path == "/":
            page = (ASSETS / "index.html").read_bytes().replace(b"STUDIO_NONCE", self.token)
            return self._reply(page, "text/html; charset=utf-8")
        if self.path[1:] in STATIC:
            name = self.path[1:]
            return self._reply((ASSETS / name).read_bytes(), STATIC[name] + "; charset=utf-8")
        if not self._allowed():
            return
        try:
            if self.path == "/api/init":
                return self._reply(
                    {"live": self.session.binary is not None, "defaults": DEFAULTS, "sample": example()}
                )
            if self.path == "/api/state":
                return self._reply(self.session.state())
            if self.path.startswith("/api/result/"):
                return self._reply(self.session.get(self.path[12:]))
            if self.path.startswith("/api/export/"):
                return self._reply(self.session.get(self.path[12:], True), "application/zip")
            self._reply({"error": "Not found"}, code=404)
        except (ValueError, OSError) as exc:
            self._reply({"error": str(exc)}, code=400)

    def do_POST(self):
        if not self._allowed():
            return
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            return self._reply({"error": "Expected JSON"}, code=415)
        try:
            n = int(self.headers.get("Content-Length", "-1"))
            if not 0 < n <= 32768:
                raise ValueError("Expected a bounded JSON object")
            obj = read_json(self.rfile.read(n))
            if self.path == "/api/run":
                return self._reply(self.session.start(obj))
            if self.path == "/api/stop":
                return self._reply(self.session.stop())
            self._reply({"error": "Not found"}, code=404)
        except (ValueError, TypeError, OverflowError, OSError, RecursionError) as exc:
            self._reply({"error": str(exc)}, code=400)


def serve(binary, argv):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=0)
    cli.add_argument("--no-open", action="store_true")
    cli.add_argument("--preview", action="store_true", help="Explore the included real trace without Geant4")
    opts = cli.parse_args(argv)
    if not 0 <= opts.port <= 65535:
        cli.error("Port outside 0 to 65535")
    with tempfile.TemporaryDirectory(prefix="planetary-") as temp:
        state = Session(Path(temp), None if opts.preview else binary)
        handler = partial(Handler, session=state, token=secrets.token_hex(24).encode())
        with ThreadingHTTPServer(("127.0.0.1", opts.port), handler) as server:
            url = "http://127.0.0.1:" + str(server.server_port)
            print(f"Open {url}   |   Ctrl-C to stop", flush=True)
            if not opts.no_open:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                state.stop()
                if state.worker:
                    state.worker.join()
    return 0
