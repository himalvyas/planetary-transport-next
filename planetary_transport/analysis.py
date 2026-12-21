"""Turn validated counts into transparent integrated, radial and batch-level estimates."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math

from .archive import BATCH_EVENTS, CHANNELS, HEIGHT_M, N_BINS, N_RINGS, WIDTH_M, Case
from .physics import ballistic, containment, divide, ratio_jackknife, spectrum

DISC_PROBABILITY = ballistic(0, N_RINGS * WIDTH_M, HEIGHT_M)


@dataclass
class Results:
    integrated: list[dict]
    radial: list[dict]
    ground: list[dict]
    influence: list[dict]
    aperture: list[dict]


def _description(case: Case, ch: int) -> dict:
    species, direction = CHANNELS[ch].split("_")
    return dict(body=case.body, particle="neutron" if species == "N" else "gamma", direction=direction)


def _spectral(case: Case, ch: int, bins: tuple[int, ...], total: int) -> dict:
    threshold = 1.0 if ch < 2 else 0.2
    result = spectrum(case.edges, bins, total, threshold)
    return dict(threshold_MeV=threshold, **asdict(result))


def _crossings(case: Case, ch: int, output: Results) -> None:
    key = _description(case, ch)
    down = ch % 2 == 0
    emitted = case.emitted[ch // 2]
    counts = [ring.counts[ch] for ring in case.rings]
    total = sum(counts)
    batch_totals = [sum(row[ch] for row in b.counts) for b in case.batches]
    emissions = [b.emitted[ch // 2] for b in case.batches]
    pooled = ratio_jackknife(batch_totals, emissions)
    bins = tuple(sum(r.spectra[ch][j] for r in case.rings) for j in range(N_BINS))
    low, high = containment(counts, 0.9, WIDTH_M) or (None, None)
    poisson = math.sqrt(total) / emitted if total else None
    kept = [b for b in case.batches if not b.retry]
    sensitivity = divide(sum(sum(c[ch] for c in b.counts) for b in kept),
                         sum(b.emitted[ch // 2] for b in kept))
    output.integrated.append(dict(
        **key, emitted=emitted, entries=total, entries_per_emitted=pooled.value,
        entry_se=pooled.se, poisson_entry_se=poisson,
        vacuum_probability=DISC_PROBABILITY if down else None,
        vacuum_ratio=pooled.value / DISC_PROBABILITY if down else None,
        vacuum_ratio_se=pooled.se / DISC_PROBABILITY if down and pooled.se is not None else None,
        poisson_ratio_se=poisson / DISC_PROBABILITY if down and poisson is not None else None,
        active_rings=sum(c > 0 for c in counts), r90_low_m=low, r90_high_m=high,
        initial_seed_batches=len(kept), initial_seed_entries_per_emitted=sensitivity,
        **_spectral(case, ch, bins, total)))
    for index, batch in enumerate(case.batches):
        output.influence.append(dict(
            **key, batch=batch.index, retry_index=batch.retry, entries=batch_totals[index],
            emitted=emissions[index], entries_per_emitted=batch_totals[index] / emissions[index],
            excluding_batch=pooled.deleted[index] if pooled.deleted else None))
    for stop in (5, 10, 25, 40, N_RINGS):
        band = counts[:stop]
        outer = WIDTH_M * stop
        lower, upper = containment(band, 0.9, WIDTH_M) or (None, None)
        output.aperture.append(dict(
            **key, aperture_m=outer, entries=sum(band), fraction_of_recorded=divide(sum(band), total),
            r90_low_m=lower, r90_high_m=upper,
            vacuum_ratio=sum(band) / (emitted * ballistic(0, outer, HEIGHT_M)) if down else None))

    cumulative = 0
    for index, r in enumerate(case.rings):
        count = counts[index]
        cumulative += count
        inner, outer = r.edges_m
        ring_batch = [b.counts[index][ch] for b in case.batches]
        estimate = ratio_jackknife(ring_batch, emissions)
        up_down = ratio_jackknife(ring_batch, [b.counts[index][ch - 1] for b in case.batches]) if not down else None
        output.radial.append(dict(
            **key, ring=index, inner_m=inner, outer_m=outer, entries=count,
            active_batches=estimate.active, proxy_per_m2=estimate.value / r.area,
            proxy_se=divide(estimate.se, r.area) if estimate.se is not None else None,
            cumulative=divide(cumulative, total),
            vacuum_ratio=estimate.value / ballistic(inner, outer, HEIGHT_M) if down else None,
            up_over_down=up_down.value if up_down else None, up_over_down_se=up_down.se if up_down else None,
            **_spectral(case, ch, r.spectra[ch], count)))


def _ground(case: Case, output: Results) -> None:
    total = math.fsum(r.joules for r in case.rings)
    for i in range(len(case.rings) + 1):
        whole = i == len(case.rings)
        if whole:
            target = [math.fsum(b.joules) for b in case.batches]
            mass = math.fsum(r.mass for r in case.rings)
            energy = total
        else:
            target = [b.joules[i] for b in case.batches]
            mass, energy = case.rings[i].mass, case.rings[i].joules
        estimate = ratio_jackknife(target, [BATCH_EVENTS] * len(target))
        run_se = estimate.se * case.events if estimate.se is not None else None
        output.ground.append(dict(
            body=case.body, ring="all" if whole else i,
            inner_m=0 if whole else i * WIDTH_M, outer_m=WIDTH_M * (N_RINGS if whole else i + 1),
            active_batches=estimate.active, mass_kg=mass, deposited_J=energy, deposited_se_J=run_se,
            cumulative=divide(math.fsum(r.joules for r in case.rings[:i + 1]), total),
            dose_Gy=energy / mass, dose_se_Gy=run_se / mass if run_se is not None else None))


def analyse(cases: tuple[Case, ...]) -> Results:
    output = Results([], [], [], [], [])
    for case in cases:
        for ch in range(len(CHANNELS)):
            _crossings(case, ch, output)
        _ground(case, output)
    return output
