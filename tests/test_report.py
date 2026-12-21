"""Delivery tests for the generated files, CLI and offline data payload."""

import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from xml.etree import ElementTree

from planetary_transport.analysis import analyse
from planetary_transport.archive import load
from planetary_transport.cli import main
from planetary_transport.render import render, publish_local


class DeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load()
        cls.results = analyse(cls.cases)
        cls.files = render(cls.cases, cls.results)

    def test_table_sizes_and_missing_values(self):
        expected = {"radial": 600, "ground": 153, "integrated": 12, "influence": 300, "aperture": 60}
        for key, count in expected.items():
            rows = list(csv.DictReader(io.StringIO(self.files[key + ".csv"].decode())))
            self.assertEqual(len(rows), count)
            if key == "radial":
                self.assertEqual(rows[49]["coverage"], "")
                self.assertEqual(rows[49]["entries"], "0")
                self.assertEqual(rows[49]["proxy_per_m2"], "0.0")

    def test_no_hidden_runtime_dependency_in_report(self):
        html = self.files["index.html"].decode()
        self.assertNotRegex(html, r'<(?:script|img|iframe)\b[^>]*\bsrc=')
        self.assertNotIn("fetch(", html)
        payload = json.loads(re.search(r'id="archive">(.*?)</script>', html).group(1))
        self.assertEqual(len(payload["radial"]["rows"]), 600)
        self.assertEqual(len(payload["edges"]), 81)
        self.assertEqual(sum(payload["bins"]["earth"][0][0]), 44_968)
        self.assertEqual(sum(payload["bins"]["moon"][0][2]), 1_285_659)
        self.assertNotRegex(html, r"\b(?:NaN|Infinity)\b")

    def test_accessible_chart_well_formed(self):
        svg = ElementTree.fromstring(self.files["overview.svg"])
        self.assertEqual(svg.attrib["role"], "img")
        self.assertIn("51.57%", "".join(svg.itertext()))
        self.assertEqual(len(svg.findall(".//{*}circle")), 3)

    def test_determinism_and_output_hashes(self):
        self.assertEqual(self.files, render(self.cases, self.results))
        hashes = self.files["SHA256SUMS"].decode().splitlines()
        self.assertEqual(len(hashes), len(self.files)-1)
        for line in hashes:
            digest, name = line.split("  ")
            self.assertEqual(hashlib.sha256(self.files[name]).hexdigest(), digest)

    def test_output_ownership_and_idempotence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "report"
            with self.assertRaises(ValueError):
                publish_local(self.files, root, check=True)
            self.assertFalse(root.exists())
            publish_local(self.files, root)
            publish_local(self.files, root)
            publish_local(self.files, root, check=True)
            (root / "index.html").write_text("user file")
            with self.assertRaises(ValueError):
                publish_local(self.files, root)
            self.assertEqual((root / "index.html").read_text(), "user file")

    def test_cli_json_and_exit_codes(self):
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(main(["ring", "earth", "49", "--direction", "up"]), 0)
        row = json.loads(stream.getvalue())
        self.assertIsNone(row["up_over_down"])
        self.assertEqual(row["entries"], 0)
        with contextlib.redirect_stderr(io.StringIO()) as stream:
            self.assertEqual(main(["ring", "earth", "50"]), 1)
        self.assertIn("between 0 and 49", stream.getvalue())
