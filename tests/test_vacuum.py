import math
import unittest

from planetary_transport.vacuum import (
    direct_cdf,
    flight_time_ns,
    overlap_fraction,
    ring_probabilities,
)


def example(**overrides):
    config = dict(
        offset_x_m=0,
        offset_y_m=0,
        tilt_deg=0,
        azimuth_deg=0,
        disc_radius_m=0,
        source="gamma",
        direction="vertical",
        height_m=4.011,
        detector_mm=10,
        cone_deg=60,
    )
    return {**config, **overrides}


class GeometryTests(unittest.TestCase):
    def test_known_lens(self):
        self.assertAlmostEqual(overlap_fraction(1, 1, 1), 2 / 3 - math.sqrt(3) / (2 * math.pi))
        self.assertEqual(overlap_fraction(1, 1, 2), 0)
        self.assertEqual(overlap_fraction(2, 1, 1), 0.25)
        self.assertEqual(overlap_fraction(1, 2, 1), 1)
        self.assertEqual(overlap_fraction(0, 2, 2), 0)

    def test_complement_and_scale(self):
        for unit in (0.001, 1, 1000):
            a = overlap_fraction(3 * unit, 2 * unit, 2 * unit)
            b = overlap_fraction(2 * unit, 3 * unit, 2 * unit)
            self.assertAlmostEqual(9 * a, 4 * b)
        self.assertGreater(overlap_fraction(1, 1, 2 - 1e-8), 0)

    def test_vertical_footprint(self):
        self.assertEqual(ring_probabilities(example(disc_radius_m=2), [0, 1, 2, 3]), [0.25, 0.75, 0.0])
        self.assertEqual(ring_probabilities(example(offset_x_m=-4, tilt_deg=45), [0, 1, 2]), [1, 0])
        self.assertEqual(
            ring_probabilities(example(offset_x_m=-4, tilt_deg=45, azimuth_deg=180), [0, 1, 2]), [0, 0]
        )

    def test_solid_angle(self):
        # At a 3:4 radius:height ratio, cos(half angle) = 4/5.
        for mode, expected in [("isotropic", 0.1), ("downward", 0.2), ("cone", 0.4)]:
            cfg = example(direction=mode)
            p = ring_probabilities(cfg, [0, 1, 2, 3])
            self.assertAlmostEqual(math.fsum(p), expected)
        self.assertEqual(direct_cdf(example(direction="cone"), 100), 1)

    def test_time(self):
        self.assertAlmostEqual(flight_time_ns(example(tilt_deg=60)), 8 / 0.299792458)
        with self.assertRaises(ValueError):
            flight_time_ns(example(source="neutron"))

    def test_inapplicable_cases(self):
        with self.assertRaises(ValueError):
            direct_cdf(example(direction="cone", tilt_deg=25), 2)
        with self.assertRaises(ValueError):
            ring_probabilities(example(), [0, 2, 2])
        with self.assertRaises(ValueError):
            overlap_fraction(1, 1, float("nan"))


if __name__ == "__main__":
    unittest.main()
