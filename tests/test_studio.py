"""Offline API, limits, packaged data, replay and export tests."""

import io
import json
import tempfile
import threading
import unittest
from contextlib import contextmanager
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from planetary_transport.experiment_results import digest
from planetary_transport.native import run_once, validate_existing
from planetary_transport.replay import freeze
from planetary_transport.studio_server import (
    PRESET,
    Handler,
    Session,
    bounded,
    example,
    zip_bytes,
)


@contextmanager
def local_session():
    with tempfile.TemporaryDirectory() as name:
        model = Session(Path(name), None)
        handler = partial(Handler, session=model, token=b"test-key")
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            worker = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            worker.start()
            try:
                yield server.server_port
            finally:
                server.shutdown()
                worker.join()


class StudioTests(unittest.TestCase):
    def test_example_is_complete(self):
        scene = example()
        run = scene["run"]
        self.assertEqual(run["trace"]["segments"], len(scene["tracks"]))
        self.assertEqual(run["events_completed"], run["config"]["events"])
        self.assertGreater(len(scene["tracks"]), 50)
        self.assertEqual({t["particle"] for t in scene["tracks"]}, {"neutron", "gamma"})
        for key, value in bounded(PRESET).items():
            self.assertEqual(value, run["config"][key.replace("-", "_")], key)
        for kind in ["gamma", "neutron"]:
            for direction in ["down", "up"]:
                ch = f"{kind}_{direction}"
                selected = [
                    r for r in scene["radial"] if r["particle"] == kind and r["direction"] == direction
                ]
                count = sum(r["entries"] for r in selected)
                self.assertEqual(count, scene["totals"][ch])
                self.assertEqual(
                    count, sum(scene["energy"][ch]) + sum(r["below"] + r["above"] for r in selected)
                )
                self.assertEqual(count, sum(scene["time"][ch]) + sum(r["late"] for r in selected))

    def test_export_has_no_remote_dependency(self):
        scene = example()
        scene["tracks"][0]["process"] = "</script><script>unexpected()</script>"
        page = freeze(scene)
        self.assertIn(b'id="embedded-run"', page)
        self.assertIn(b"connect-src 'none'", page)
        self.assertNotIn(b"<script src=", page)
        self.assertNotIn(b"NONCE", page)
        self.assertNotIn(b"<script>unexpected()", page)
        self.assertEqual(page, freeze(scene))

    def test_interactive_bounds(self):
        self.assertEqual(bounded({})["events"], 48)
        for override in [
            {"out": "/tmp"},
            {"events": 4097},
            {"rings": 101},
            {"seed": False},
            {"source": "mixed", "events": 2000},
            {"trace-events": 201},
            {"trace-limit": 12001},
            {"ground": "none", "upper-depth-m": 0.2},
        ]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                bounded(override)

    def test_studio_http_boundary(self):
        with local_session() as port:

            def request(method, path, **extra):
                conn = HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    headers = {"Content-Type": "application/json", "X-Studio": "test-key"} | extra
                    conn.request(method, path, b"{}" if method == "POST" else None, headers)
                    response = conn.getresponse()
                    return response.status, response.read()
                finally:
                    conn.close()

            self.assertEqual(request("GET", "/api/state")[0], 200)
            self.assertEqual(request("GET", "/", Host="other.invalid")[0], 403)
            self.assertEqual(request("GET", "/api/state", **{"X-Studio": "invalid"})[0], 403)
            self.assertEqual(request("GET", "/../../README.md")[0], 404)
            self.assertEqual(request("POST", "/api/run", Origin="https://other.invalid")[0], 403)
            self.assertEqual(request("POST", "/api/run", **{"Content-Type": "text/plain"})[0], 415)
            code, data = request("POST", "/api/run")
            self.assertEqual(code, 400)
            self.assertIn("Preview mode", json.loads(data)["error"])

    def test_no_clobber_or_oversize_record(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            with self.assertRaises(FileExistsError):
                run_once(directory / "missing", ["--out", name])
            (directory / "run.json").write_bytes(b" " * 1_048_577)
            with self.assertRaises(ValueError):
                validate_existing(directory)

    def test_zip_rechecks_integrity(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            f = directory / "measurements.csv"
            f.write_text("x,y\n1,2")
            entries = {f.name: digest(f)}
            with ZipFile(io.BytesIO(zip_bytes(directory, entries))) as z:
                self.assertEqual(z.read(f.name), f.read_bytes())
                self.assertIn(entries[f.name].encode(), z.read("SHA256SUMS"))
            f.write_text("changed")
            with self.assertRaises(ValueError):
                zip_bytes(directory, entries)

    def test_cancellation_and_session_cache(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            binary = directory / "fake"
            binary.write_bytes(b"candidate")
            state = Session(directory, binary)
            with patch(
                "planetary_transport.studio_server._launch",
                side_effect=lambda args, root, cancel, timeout: cancel.wait(3),
            ):
                state.start({})
                self.assertEqual(state.state()["state"], "running")
                with self.assertRaises(ValueError):
                    state.start({})
                state.stop()
                state.worker.join(5)
                self.assertEqual(state.state()["state"], "cancelled")
                self.assertFalse(state.cache)
            binary.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "executable changed"):
                state.start({})


if __name__ == "__main__":
    unittest.main()
