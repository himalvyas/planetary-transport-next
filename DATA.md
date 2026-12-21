# Data record

## One campaign

The [original physics project](https://github.com/himalvyas/planetary-transport-original) includes the historical source, run matrix, three reference tables and twelve merged data and metadata files. This simulator uses the same [dated campaign](https://github.com/himalvyas/planetary-transport-original/tree/main/analysis/runs_submission_20260312_142524) as the tables and figures in the public edition. A separate undated series had different counts and is excluded here.

[The input bundle](planetary_transport/data) contains fourteen files plus a [SHA-256 manifest](planetary_transport/data/SHA256SUMS). For each of Earth, Mars and Moon, four merged files were copied byte for byte and placed in one flat directory. Their names retain the original model tags.

| File pattern | Rows per environment | Meaning |
| --- | ---: | --- |
| `results_air_*_prod.csv` | 50 | Raw directional totals, repeated event and emission counts, radii, areas and historical normalisations |
| `results_ground_*_prod.csv` | 50 | Scored layer mass, deposited energy and material dose |
| `spectra_air_*_prod.csv` | 4,000 | 50 rings × 80 energy bins with counts in four channels |
| `runinfo*_prod.txt` | 7 lines | Physics list, model, event count and merge metadata |

The two extra CSVs come from 75 named batch directories within that same dated campaign. One metadata file, one air CSV and one ground CSV were examined for each batch. The portable tables capture the fields needed to reconstruct the air and energy sums. They omit machine-specific macro paths and redundant normalised columns.

| Extract | Rows | Meaning |
| --- | ---: | --- |
| [batches.csv](planetary_transport/data/batches.csv) | 75 | Model, batch index, event and emission counts, random seeds and hashes of the individual air and ground source CSVs |
| [batch_rings.csv](planetary_transport/data/batch_rings.csv) | 3,750 | One row per batch and ring, four integer counts and deposited energy in joules |

[The extraction script](tools/prepare_archive.py) checks each original file against its geometry, expected metadata and derived normalisations before extracting a compact table. A custodian with the original split campaign can rerun `python3 tools/prepare_archive.py CAMPAIGN NEW_DIRECTORY` and compare the resulting manifest. The public-facing editions include the compact records and merged outputs. The complete raw split directories and logs remain outside these repositories. Consequently a reader can independently re-merge counts and energies, but cannot recompute the original split-file hashes from the compact records alone.

## Audit trail

`python3 -m planetary_transport verify` checks the manifest, required column names, row counts, ordering, non-negative finite measurements, ring areas, actual scored masses, dose conversion, spectral edges and directional normalisations. Zero and near-zero values are compared without a blanket absolute tolerance.

The [loader](planetary_transport/archive.py) also checks exactly 25 accepted batches per environment, each containing 10,000 events. It rejects repeated seed pairs, repeated raw-file fingerprints and identical directional count series. It reproduces the archived seed schedule from the model, run tag, batch index, physics list, seed base and retry index. Mars batches 2, 3, 5, 11, 17 and 22–25 match retry index 1. Batch 15 matches index 3. The index describes the final seed derivation. It gives no evidence about why a run was retried.

Every emitted count and all 600 directional ring totals must reconcile exactly. Each of the 150 deposited energies must agree within a relative tolerance of $10^{-12}$, allowing for floating-point summation. The spectra are checked as merged inputs. Their in-window counts cannot exceed the corresponding all-energy totals.

SHA-256 values allow readers to detect byte changes relative to the distributed manifest. There is no signed attestation of the historical build. Reproducing the analysis is separate from reconstructing the original random streams.

## Derived tables

Machine-readable outputs are written to 11 significant figures for floating-point quantities. Blank CSV cells and JSON `null` denote unavailable, undefined or inapplicable estimates. No value is imputed to an empty bin. Rings are zero-based and batches are one-based.

| Output | Rows | Contents |
| --- | ---: | --- |
| [integrated.csv](docs/integrated.csv) | 12 | One row per model, particle and direction over all 50 rings |
| [radial.csv](docs/radial.csv) | 600 | The same channels resolved by annulus |
| [ground.csv](docs/ground.csv) | 153 | Ring totals plus one mass-weighted whole-disc estimate per environment |
| [aperture.csv](docs/aperture.csv) | 60 | Five cut radii for each of the twelve channels |
| [influence.csv](docs/influence.csv) | 300 | Individual batch rates and rates with that batch deleted |

- `entries` counts detector entries. `emitted` counts source particles of the corresponding species. `entries_per_emitted` is their ratio. `entry_se` and `poisson_entry_se` use the two uncertainty conventions in [Methods](METHODS.md).
- `proxy_per_m2` and `proxy_se` are normalised per emitted particle and per square metre. `up_over_down` appears on upward rows only. The vacuum ratio appears on downward rows only.
- `r90_low_m` and `r90_high_m` give the edges of the first ring reaching 90% of the observed count. `cumulative` includes the selected ring. In the ground table it is a fraction of deposited energy.
- `recorded` counts entries inside the energy window. `outside` counts all other entries. `coverage` is the ratio of recorded to all entries.
- `mean_low`, `mean_mid` and `mean_high` are lower, midpoint and upper estimates of the **in-window** mean in MeV. The corresponding `band_*` fields are dimensionless in-window fractions strictly below `threshold_MeV`.
- `initial_seed_batches` and `initial_seed_entries_per_emitted` describe the subset whose seeds match the original first attempt. All headline results use every accepted batch.
- `deposited_J` and `dose_Gy` are totals for the simulated 250,000 events. Their standard errors carry the same units. `active_batches` counts batches with a positive numerator.

## Separate event fixtures

[simulation/examples](simulation/examples) contains four newly simulated, 48-event diagnostic examples. They are self-contained and separate from the historical study. Only `check-probe` and the event regression tests read them. They never enter the atlas or the campaign estimates.
