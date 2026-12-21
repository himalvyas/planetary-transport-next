"""Validation controls for the new per-event fixture and malformed event streams."""

import csv
from pathlib import Path
import tempfile
import unittest

from planetary_transport.archive import ArchiveError
from planetary_transport.probe import COLUMNS, check_probe

EXAMPLES = Path(__file__).resolve().parents[1] / "simulation" / "examples"


class ProbeTests(unittest.TestCase):
    def test_all_four_versions_of_the_diagnostic(self):
        for body in ("earth", "mars", "moon", "vacuum"):
            result = check_probe(EXAMPLES / (body + ".csv"))
            self.assertEqual(result["body"], body)
            self.assertEqual(result["events"], 48)
            for species in ("N", "G"):
                subtotal = sum(result[species + "_" + group] for group in ("primary", "secondary", "repeat"))
                self.assertEqual(result[species + "_down"], subtotal)

    def test_no_medium_recovers_projected_primary_tracks(self):
        row = check_probe(EXAMPLES / "vacuum.csv")
        self.assertEqual((row["N_projected"], row["G_projected"]), (542, 853))
        self.assertEqual((row["N_primary"], row["G_primary"]), (542, 853))
        self.assertEqual(row["ground_J"], 0)

    def test_small_mars_example_has_three_distinct_sources_of_entries(self):
        row = check_probe(EXAMPLES / "mars.csv")
        self.assertEqual((row["N_primary"], row["N_secondary"], row["N_repeat"]), (868, 55, 1281))

    @staticmethod
    def single(**changes):
        entry = dict.fromkeys(COLUMNS, 0)
        entry.update(body="vacuum", geant4=1120, seed=42, requested=1)
        entry.update(changes)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "record.csv"
            with path.open("w", encoding="ascii", newline="") as handle:
                table = csv.DictWriter(handle, fieldnames=COLUMNS)
                table.writeheader()
                table.writerow(entry)
            return check_probe(path)

    def test_repeats_need_one_preceding_track_in_this_event_and_species(self):
        with self.assertRaisesRegex(ArchiveError, "without a first"):
            self.single(G_down=8, G_repeat=8, N_down=1, N_primary=1, N_emitted=1, N_projected=1)
        legal = self.single(G_down=2, G_repeat=1, G_primary=1, G_emitted=1, G_projected=1)
        self.assertEqual(legal["G_repeat"], 1)

    def test_reject_malformed_summaries(self):
        bad = [dict(event=2), dict(requested=20), dict(G_down=-2), dict(N_up=1),
               dict(ground_J="NaN"), dict(ground_J=1), dict(G_down=4), dict(N_above=1),
               dict(N_changed_sign=1), dict(N_primary=1, N_down=1),
               dict(G_projected=1, G_emitted=1), dict(body="venus")]
        for case in bad:
            with self.subTest(case=case), self.assertRaises(ArchiveError):
                self.single(**case)
