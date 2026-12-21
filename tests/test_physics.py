"""Independent numerical and closed-form checks for the scientific estimators."""

import math
import statistics
import unittest

from planetary_transport.physics import ballistic, containment, ratio_jackknife, ray_check, spectrum


class GeometryTests(unittest.TestCase):
    def test_known_cone(self):
        self.assertAlmostEqual(ballistic(0, math.sqrt(3), 1), 0.25, places=14)

    def test_narrow_annulus_and_scale_invariance(self):
        self.assertAlmostEqual(ballistic(0, 1e-9, 1) / 2.5e-19, 1, places=14)
        self.assertAlmostEqual(ballistic(0, 49, 1), ballistic(0, 49000, 1000), places=14)

    def test_partition_and_hemisphere_limit(self):
        total = math.fsum(ballistic(i * 980, (i + 1) * 980, 1000) for i in range(50))
        self.assertAlmostEqual(total, 0.5 * (1 - 1 / math.sqrt(1 + 49**2)), places=14)
        self.assertAlmostEqual(ballistic(0, 1e14, 1), 0.5, places=13)

    def test_closed_form_matches_projected_rays_even_and_odd(self):
        for n in (19_999, 20_000):
            observed = ray_check(n, 50, 980, 1000)
            for i, count in enumerate(observed):
                predicted = n * ballistic(i * 980, (i + 1) * 980, 1000)
                self.assertLessEqual(abs(count - predicted), 1)

    def test_reject_invalid_geometry(self):
        for args in [(4, 3, 1), (0, 0, 1), (0, 5, 0), (0, math.inf, 2), (-1, 3, 4)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                ballistic(*args)
        for args in [(0, 5, 2, 1), (50, 0, 1, 1), (10, 2, 1, math.inf)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                ray_check(*args)


class EstimatorTests(unittest.TestCase):
    def test_equal_exposures_reproduce_independent_standard_error(self):
        counts = (4, 10, 14, 5, 7)
        estimate = ratio_jackknife(counts, [20] * len(counts))
        self.assertAlmostEqual(estimate.value, statistics.mean(counts) / 20)
        self.assertAlmostEqual(estimate.se, statistics.stdev(counts) / math.sqrt(len(counts)) / 20)

    def test_unequal_emission_pooled_estimate_and_exact_deletions(self):
        result = ratio_jackknife([2, 4, 8], [1, 2, 10])
        self.assertAlmostEqual(result.value, 14 / 13)
        self.assertEqual(result.deleted, (12 / 12, 10 / 11, 6 / 3))
        self.assertNotAlmostEqual(result.value, (2 + 2 + 0.8) / 3)

    def test_covariance_is_preserved(self):
        result = ratio_jackknife([3, 6, 9], [1, 2, 3])
        self.assertEqual((result.value, result.se), (3, 0))

    def test_sparse_and_missing_are_distinct(self):
        self.assertIsNone(ratio_jackknife([2, 1], [0, 0]).value)
        empty = ratio_jackknife([0, 0], [1, 2])
        self.assertEqual(empty.value, 0)
        self.assertIsNone(empty.se)
        self.assertIsNone(ratio_jackknife([3, 0], [1, 2]).se)
        self.assertIsNone(ratio_jackknife([2, 3], [1, 0]).se)

    def test_reject_incoherent_tallies(self):
        for args in [([], []), ([1], [1, 2]), ([-1, 1], [1, 2]), ([4], [math.nan])]:
            with self.assertRaises(ValueError):
                ratio_jackknife(*args)

    def test_containment_brackets_with_empty_tail_and_tie(self):
        self.assertEqual(containment([9, 1, 0], .9, 980), (0, 980))
        self.assertEqual(containment([9, 1, 0], 1, 980), (980, 1960))
        self.assertIsNone(containment([0, 0], .5, 1))
        with self.assertRaises(ValueError):
            containment([1, -1], .5, 1)

    def test_energy_coverage_bounds_are_conditional_on_the_window(self):
        result = spectrum([1, 2, 4], [3, 1], 8, 2.25)
        self.assertEqual((result.recorded, result.outside, result.coverage), (4, 4, .5))
        self.assertEqual((result.mean_low, result.mean_mid, result.mean_high), (1.25, 1.875, 2.5))
        self.assertEqual((result.band_low, result.band_mid, result.band_high), (.75, .75, 1.0))

    def test_band_edge_and_empty_spectrum(self):
        exact = spectrum([1, 2, 3], [1, 2], 3, 2)
        self.assertEqual((exact.band_low, exact.band_high), (1 / 3, 1 / 3))
        unseen = spectrum([1, 2], [0], 5, 1.5)
        self.assertEqual(unseen.coverage, 0)
        self.assertIsNone(unseen.mean_mid)
        self.assertIsNone(spectrum([1, 2], [0], 0, 1).coverage)
        with self.assertRaises(ValueError):
            spectrum([1, 2], [6], 5, 1)
        with self.assertRaises(ValueError):
            spectrum([1, 1], [1], 1, 1)
