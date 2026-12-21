"""Independent geometric controls for a horizontal detector in empty space.

These calculations use neither Geant4's projected counts nor Monte Carlo samples.
Radii and heights share one unit. All angles supplied by the user are in degrees.
"""

from __future__ import annotations

import math
from itertools import pairwise
from collections.abc import Sequence


def _positive(value: float) -> bool:
    return math.isfinite(value) and value > 0


def _segment(theta: float) -> float:
    """Area of a unit circular segment with half-angle theta."""
    if theta < 0.005:
        # theta - sin(2 theta) / 2 loses its leading digits near a tangent.
        return theta**3 * (2 / 3 + theta**2 * (-2 / 15 + theta**2 * 4 / 315))
    return theta - 0.5 * math.sin(2 * theta)


def overlap_fraction(source_radius: float, aperture: float, separation: float) -> float:
    """Fraction of a uniform, parallel circular beam inside a circular aperture."""
    if not all(math.isfinite(v) and v >= 0 for v in (source_radius, aperture, separation)):
        raise ValueError("Expected nonnegative finite lengths")
    if source_radius == 0:
        return float(separation < aperture)
    if aperture == 0 or separation >= source_radius + aperture:
        return 0.0
    if separation + source_radius <= aperture:
        return 1.0
    if separation + aperture <= source_radius:
        return (aperture / source_radius) ** 2

    # At partial overlap, split the lens along the common chord. Both angular
    # quadrants matter when one centre falls inside the other disc.
    scale = max(source_radius, aperture, separation)
    a, b, d = (x / scale for x in (source_radius, aperture, separation))
    radicand = (a + b + d) * (a + b - d) * (d + a - b) * (d - a + b)
    cross = math.sqrt(max(0.0, radicand))
    alpha = math.atan2(cross, d * d + (a - b) * (a + b))
    beta = math.atan2(cross, d * d + (b - a) * (a + b))
    area = a * a * _segment(alpha) + b * b * _segment(beta)
    return min(1.0, max(0.0, area / (math.pi * a * a)))


def direct_cdf(config: dict, radius_m: float) -> float:
    """Unconditional fraction of emissions crossing within radius_m.

    The supported cases are a centred point with an axially symmetric angular
    distribution, or any disc with a fixed direction. A missing part of the
    distribution represents particles that never reach this aperture.
    """
    if not math.isfinite(radius_m) or radius_m < 0:
        raise ValueError("Radius must be finite and nonnegative")
    distance = config["height_m"] - (0.001 + 0.001 * config["detector_mm"])
    if not _positive(distance):
        raise ValueError("Source must be above the detector")
    mode = config["direction"]
    x, y = config["offset_x_m"], config["offset_y_m"]
    tilt = config["tilt_deg"]
    disc = config["disc_radius_m"]
    if mode == "vertical":
        if not 0 <= tilt < 90:
            raise ValueError("Pencil tilt must be in [0, 90) degrees")
        shift = distance * math.tan(math.radians(tilt))
        phi = math.radians(config["azimuth_deg"])
        offset = math.hypot(x + shift * math.cos(phi), y + shift * math.sin(phi))
        return overlap_fraction(disc, radius_m, offset)

    if disc or x or y or tilt:
        raise ValueError("This angular control requires an on-axis point source")
    height = math.hypot(distance, radius_m)
    one_minus_cos = radius_m / height * (radius_m / (height + distance))
    if mode == "isotropic":
        return 0.5 * one_minus_cos
    if mode == "downward":
        return one_minus_cos
    if mode == "cone" and 0 < config["cone_deg"] <= 90:
        half = math.radians(config["cone_deg"]) / 2
        normalisation = 2 * math.sin(half) ** 2
        if normalisation == 0:
            return float(radius_m > 0)
        return min(1.0, one_minus_cos / normalisation)
    raise ValueError("Unsupported direction or cone angle")


def ring_probabilities(config: dict, edges_m: Sequence[float]) -> list[float]:
    """Per-emission probabilities for each consecutive [inner, outer) ring."""
    if len(edges_m) < 2 or any(a >= b for a, b in pairwise(edges_m)):
        raise ValueError("Provide increasing ring boundaries")
    cdf = [direct_cdf(config, e) for e in edges_m]
    return [max(0.0, b - a) for a, b in pairwise(cdf)]


def flight_time_ns(config: dict) -> float:
    """Time for a parallel photon beam to reach the top of the detector."""
    if config["direction"] != "vertical" or config["source"] != "gamma":
        raise ValueError("A single time applies here only to a parallel photon beam")
    dz = config["height_m"] - (0.001 + config["detector_mm"] / 1000.0)
    if not _positive(dz) or not 0 <= config["tilt_deg"] < 90:
        raise ValueError("Expected a downward beam above the detector")
    return dz / (0.299792458 * math.cos(math.radians(config["tilt_deg"])))
