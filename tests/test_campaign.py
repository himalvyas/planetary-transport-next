"""Historical regression anchors, merge checks and deliberately corrupted inputs."""

import csv
import dataclasses
import hashlib
import math
from pathlib import Path
import shutil
import tempfile
import unittest

from planetary_transport.analysis import analyse
from planetary_transport.archive import DATA, ArchiveError, load, validate_merge

# Independent reference values from the dated ballistic and baseline exports.
REFERENCE = {
    ("earth", "neutron"): (96_069, 0.0326962435861639, 0.49),
    ("earth", "gamma"): (50_431, 0.0114401063874856, 1.47),
    ("mars", "neutron"): (10_681_164, 3.63289704580860, 28.91),
    ("mars", "gamma"): (7_325_859, 1.66203296521857, 19.11),
    ("moon", "neutron"): (2_936_289, 1.00006412104506, 8.33),
    ("moon", "gamma"): (4_411_211, 0.99992243680738, 8.33),
}


class CampaignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load()
        cls.results = analyse(cls.cases)

    def test_six_historical_totals_and_containment_rings(self):
        down = [r for r in self.results.integrated if r["direction"] == "down"]
        self.assertEqual(len(down), len(REFERENCE))
        for r in down:
            total, ratio, midpoint = REFERENCE[r["body"], r["particle"]]
            self.assertEqual(r["entries"], total)
            self.assertAlmostEqual(r["vacuum_ratio"], ratio, places=11)
            self.assertAlmostEqual((r["r90_low_m"] + r["r90_high_m"]) / 2000, midpoint)
            self.assertEqual(r["r90_high_m"] - r["r90_low_m"], 980)

    def test_archived_innermost_spectra_and_ground_dose(self):
        for case, mean, dose in zip(self.cases, (0.5266929553045623, 1.70317160474599, 1.9561440983036935),
                                    (2.086218630639534e-17, 3.679670575693718e-16, 3.5161573515991696e-16)):
            spectral = next(r for r in self.results.radial if r["body"] == case.body)
            self.assertAlmostEqual(spectral["mean_mid"], mean, places=12)
            ring = case.rings[0]
            self.assertAlmostEqual(ring.joules / ring.mass / dose, 1.0, places=12)

    def test_spectral_coverage_and_zero_denominators(self):
        down, up = self.results.integrated[:2]
        self.assertEqual((down["recorded"], down["outside"]), (49_539, 46_530))
        self.assertEqual((up["recorded"], up["outside"]), (21_252, 49_604))
        self.assertIsNone(up["vacuum_ratio"])
        for r in self.results.radial:
            self.assertEqual(r["recorded"] + r["outside"], r["entries"])
            if r["entries"] == 0:
                self.assertIsNone(r["coverage"])
                self.assertIsNone(r["proxy_se"])
                self.assertIsNone(r["mean_mid"])
            if r["recorded"]:
                self.assertLessEqual(r["band_low"], r["band_mid"])
                self.assertLessEqual(r["band_mid"], r["band_high"])
        self.assertIsNone(self.results.radial[99]["up_over_down"])

    def test_all_unique_seeds_and_retry_schedule(self):
        self.assertEqual(len({b.seeds for case in self.cases for b in case.batches}), 75)
        retried = [(case.body, b.index, b.retry) for case in self.cases for b in case.batches if b.retry]
        self.assertEqual(retried, [("mars", i, 3 if i == 15 else 1)
                                   for i in (2, 3, 5, 11, 15, 17, 22, 23, 24, 25)])

    def test_sensitivity_to_aperture(self):
        rows = [r for r in self.results.aperture if r["body"] == "mars" and r["particle"] == "neutron"
                and r["direction"] == "down"]
        self.assertEqual([r["entries"] for r in rows], sorted(r["entries"] for r in rows))
        self.assertEqual(rows[2]["entries"], 9_171_626)
        self.assertEqual((rows[2]["r90_low_m"], rows[2]["r90_high_m"]), (17640, 18620))
        self.assertEqual(rows[-1]["fraction_of_recorded"], 1.0)

    def test_jackknife_from_independently_regrouped_leave_out_samples(self):
        case = self.cases[0]
        estimates = []
        for omitted in range(25):
            sample = case.batches[:omitted] + case.batches[omitted+1:]
            total = sum(ring[0] for b in sample for ring in b.counts)
            estimates.append(total / sum(b.emitted[0] for b in sample))
        expected = math.sqrt(24 / 25 * sum((x - sum(estimates) / 25)**2 for x in estimates))
        down = self.results.integrated[0]
        self.assertAlmostEqual(down["entry_se"], expected, places=14)
        self.assertAlmostEqual(down["entry_se"] / down["poisson_entry_se"], 2.09156485, places=7)

    def test_mass_weighted_dose_and_ground_error(self):
        for case in self.cases:
            overall = next(r for r in self.results.ground if r["body"] == case.body and r["ring"] == "all")
            baseline = sum(r.joules for r in case.rings) / sum(r.mass for r in case.rings)
            self.assertAlmostEqual(overall["dose_Gy"] / baseline, 1, places=12)
            self.assertGreater(overall["dose_se_Gy"], 0)
            self.assertEqual(overall["cumulative"], 1)

    def test_corrupted_ground_merge_fails(self):
        case = self.cases[0]
        changed = dataclasses.replace(case.rings[0], joules=0)
        with self.assertRaisesRegex(ArchiveError, "deposition"):
            validate_merge(dataclasses.replace(case, rings=(changed, *case.rings[1:])))


class DamagedInputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        shutil.copytree(DATA, self.data)

    def change(self, file, mutation):
        # Recompute the local manifest too, to test the scientific checks independently.
        path = self.data / file
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open(newline="", encoding="ascii") as stream:
            rows = list(csv.DictReader(stream))
        mutation(rows)
        with path.open("w", newline="", encoding="ascii") as stream:
            table = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            table.writeheader()
            table.writerows(rows)
        after = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest = self.data / "SHA256SUMS"
        manifest.write_text(manifest.read_text().replace(before, after))

    def test_tampering_is_detected_before_loading(self):
        (self.data / "batch_rings.csv").write_text("")
        with self.assertRaisesRegex(ArchiveError, "Checksum mismatch"):
            load(self.data)

    def test_reused_seed_pair(self):
        def corrupt(rows):
            rows[1].update(seed1=rows[0]["seed1"], seed2=rows[0]["seed2"])
        self.change("batches.csv", corrupt)
        with self.assertRaisesRegex(ArchiveError, "duplicate seed"):
            load(self.data)

    def test_duplicate_numeric_series(self):
        def copy_series(rows):
            for i in range(50):
                rows[i + 50] = dict(rows[i], batch="2")
        self.change("batch_rings.csv", copy_series)
        with self.assertRaisesRegex(ArchiveError, "repeated radial"):
            load(self.data)

    def test_independent_count_merge(self):
        self.change("batch_rings.csv", lambda rows: rows[2].update(airN_up="400"))
        with self.assertRaisesRegex(ArchiveError, "count mismatch"):
            load(self.data)

    def test_corrupt_energy_bin_and_unphysical_counts(self):
        self.change("spectra_air_earth_prod.csv", lambda rows: rows[100].update(E_low_MeV="NaN"))
        with self.assertRaisesRegex(ArchiveError, "energy bin"):
            load(self.data)
        self.change("spectra_air_earth_prod.csv", lambda rows: rows[1].update(specN_down="1000000"))
        with self.assertRaisesRegex(ArchiveError, "too many in-window"):
            load(self.data)

    def test_missing_row(self):
        self.change("results_air_earth_prod.csv", lambda rows: rows.pop())
        with self.assertRaisesRegex(ArchiveError, "Expected 50 rows"):
            load(self.data)

    def test_malformed_area(self):
        self.change("results_air_earth_prod.csv", lambda rows: rows[1].update(area_m2="NaN"))
        with self.assertRaisesRegex(ArchiveError, "Invalid number"):
            load(self.data)
