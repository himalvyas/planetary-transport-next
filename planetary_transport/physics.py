"""Analytic geometry and uncertainty estimators, independent of the input files."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math


def ballistic(inner: float, outer: float, height: float) -> float:
    """Solid angle of a plane annulus divided by 4π, with radii and height in the same unit."""
    if not all(math.isfinite(x) for x in (inner, outer, height)) or not (height > 0 and 0 <= inner < outer):
        raise ValueError("Require finite height > 0 and 0 <= inner < outer")
    near, far = math.hypot(inner, height), math.hypot(outer, height)
    # Rationalise the difference of cosines for narrow rings close to the axis.
    return 0.5 * (height / near) * ((outer - inner) / far) * ((outer + inner) / (near + far))


def ray_check(n: int, rings: int, width: float, height: float) -> tuple[int, ...]:
    """Independent deterministic quadrature using uniformly spaced vertical direction cosines."""
    if n <= 0 or rings <= 0 or not (0 < width < math.inf and 0 < height < math.inf):
        raise ValueError("Positive grid size, width and height required")
    counts = [0] * rings
    for k in range(n // 2):
        mu = 1 - (2 * k + 1) / n
        distance = height * math.sqrt(1 - mu * mu) / mu
        index = int(distance / width)
        if index < rings:
            counts[index] += 1
    return tuple(counts)


def divide(numerator: float, denominator: float) -> float | None:
    """An unobserved denominator has no informative ratio."""
    return numerator / denominator if denominator > 0 else None


@dataclass(frozen=True)
class Estimate:
    value: float | None
    se: float | None
    active: int
    deleted: tuple[float, ...] = ()


def ratio_jackknife(numerators: Sequence[float], denominators: Sequence[float]) -> Estimate:
    """Pooled ratio with a delete-one-batch SE for equally sized groups of events.

    An absent denominator produces a missing estimate. Report the raw ratio
    but withhold its SE if fewer than two batches contribute to either side.
    """
    size = len(numerators)
    if not size or size != len(denominators):
        raise ValueError("Need matched, non-empty series of batch totals")
    if any(x < 0 or not math.isfinite(x) for seq in (numerators, denominators) for x in seq):
        raise ValueError("Only finite non-negative tallies are valid")
    a, b = math.fsum(numerators), math.fsum(denominators)
    value = divide(a, b)
    active = sum(x > 0 for x in numerators)
    if active < 2 or sum(x > 0 for x in denominators) < 2:
        return Estimate(value, None, active)
    # Re-sum after deletion to avoid cancellation for concentrated event weights.
    deleted = tuple(
        math.fsum(x for j, x in enumerate(numerators) if j != i)
        / math.fsum(y for j, y in enumerate(denominators) if j != i)
        for i in range(size)
    )
    centre = math.fsum(deleted) / size
    variance = (size - 1) / size * math.fsum((x - centre) ** 2 for x in deleted)
    return Estimate(value, math.sqrt(variance), active, deleted)


def containment(values: Sequence[float], fraction: float, width: float) -> tuple[float, float] | None:
    """Bracket the empirical containment radius without inventing positions within rings."""
    if not 0 < fraction <= 1 or not math.isfinite(width) or width <= 0:
        raise ValueError("Invalid containment fraction or width")
    if any(x < 0 or not math.isfinite(x) for x in values):
        raise ValueError("Containment requires finite non-negative weights")
    total = math.fsum(values)
    if total == 0:
        return None
    for i in range(len(values)):
        if math.fsum(values[:i + 1]) >= fraction * total:
            return i * width, (i + 1) * width
    raise ArithmeticError("Cumulative weights failed to reach their total")


@dataclass(frozen=True)
class Spectrum:
    recorded: int
    outside: int
    coverage: float | None
    mean_low: float | None
    mean_mid: float | None
    mean_high: float | None
    band_low: float | None
    band_mid: float | None
    band_high: float | None


def spectrum(edges: Sequence[float], bins: Sequence[int], total: int, threshold: float) -> Spectrum:
    """Bound in-window statistics using the tabulated histogram edges.

    The midpoint estimates reproduce the original bin-assignment convention.
    Threshold fractions count energies strictly below the threshold.
    """
    if len(edges) != len(bins) + 1 or not bins or any(
        not (0 < a < b < math.inf) for a, b in zip(edges, edges[1:])
    ):
        raise ValueError("Invalid spectrum edges")
    if any(c < 0 for c in bins) or not math.isfinite(threshold):
        raise ValueError("Invalid spectrum count or threshold")
    recorded = sum(bins)
    if total < recorded:
        raise ValueError("Spectrum exceeds all-energy count")
    low, high = edges[:-1], edges[1:]
    mid = tuple((a + b) * 0.5 for a, b in zip(low, high))
    means = [divide(math.fsum(e * c for e, c in zip(points, bins)), recorded)
             for points in (low, mid, high)]
    fractions = [
        divide(sum(c for edge, c in zip(high, bins) if edge <= threshold), recorded),
        divide(sum(c for edge, c in zip(mid, bins) if edge < threshold), recorded),
        divide(sum(c for edge, c in zip(low, bins) if edge < threshold), recorded),
    ]
    return Spectrum(recorded, total - recorded, divide(recorded, total), *means, *fractions)
