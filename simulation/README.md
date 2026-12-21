# Event-level transport probe

The archived campaign counts entries in annular detector volumes. It cannot distinguish two tracks entering once from one track entering twice. This new C++17 diagnostic records those cases separately. Each event becomes one CSV row, keeping the output small enough to inspect by hand.

## Reproduce a small example

Use CMake 3.16+ and Geant4 11 with the standard physics data, including neutron HP data. Source the supplied Geant4 environment script and work from the repository root. The probe runs serially and has no interactive viewer.

```sh
cmake -S simulation -B build/probe -DWITH_GEANT4=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$(geant4-config --prefix)"
cmake --build build/probe --parallel 1
ctest --test-dir build/probe --output-on-failure
build/probe/planetary-probe vacuum 48 23013 build/control.csv
build/probe/planetary-probe mars 48 23013 build/mars.csv
python3 -m planetary_transport check-probe build/control.csv
python3 -m planetary_transport check-probe build/mars.csv
```

The four arguments are environment (`earth`, `mars`, `moon` or `vacuum`), event count, positive random seed and a new output filename. The parent directory must already exist. Check the output after each run. An incomplete file fails the verifier, and the executable refuses to replace existing output.

## What changed

[Geometry.cc](Geometry.cc) rebuilds the model geometries and air and ground scoring layers with the nominal dimensions in [Methods](../METHODS.md). [main.cc](main.cc) uses the same source distributions and reference physics list as the historical study. This implementation runs on one thread and uses a fresh seed. It is a separate experiment.

For each species, [Scoring.hh](Scoring.hh) maintains a set of track identifiers already seen travelling downwards in that event, across the whole detector. The set is cleared between events. Each downward entry belongs to exactly one of three categories.

1. **Primary** means a first downward entry from an emitted track, even if the track has scattered.
2. **Secondary** means a first downward entry from a track with a parent.
3. **Repeat** means a subsequent downward entry from a track already recorded in either category.

Upward entries are counted separately. They do not consume the first downward entry. A repeat can include transitions between adjacent ring volumes. The category alone cannot identify the physical process that caused it.

## Read a row

The first five fields give the model, numeric Geant4 version, seed, requested event count and zero-based event number. Columns with `N_` and `G_` prefixes refer to neutrons and gamma rays.

| Field | Definition |
| --- | --- |
| `emitted` | Source particles generated in this event |
| `projected` | Initial straight rays intersecting the disc at the top of the air layer |
| `down`, `up` | Boundary entries, using the pre-step vertical momentum sign. Zero is grouped with upward travel |
| `primary`, `secondary`, `repeat` | Disjoint terms that sum to the downward count |
| `below`, `above` | All-direction entries below 0.001 MeV or at least 20 MeV |
| `changed_sign` | Entries whose pre-step and track direction signs disagree |
| `ground_J` | Energy deposited in the scoring layer by all species, in joules |

The vacuum control removes the atmosphere and ground. The program compares the number of first downward primary entries with independent projections from the sampled emission directions, event by event. The projection targets the upper detector face at 11 mm above the surface and ignores internal micrometre clearances. A grazing path near a gap could warrant inspection if a future, much larger run fails this strict check. Repeated entries into adjacent volumes are allowed.

## Recorded examples

Four separate runs used Geant4 11.2.0, 48 events and seed 23013. The shared seed is a reproducibility aid. The simulations consume different random sequences during transport, so individual events are not paired comparisons.

| Model | Projected neutrons | First primary ↓ | First secondary ↓ | Repeat ↓ | Total neutron ↓ |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Vacuum](examples/vacuum.csv) | 542 | 542 | 0 | 0 | 542 |
| [Earth](examples/earth.csv) | 555 | 16 | 2 | 6 | 24 |
| [Mars](examples/mars.csv) | 596 | 868 | 55 | 1,281 | 2,204 |
| [Moon](examples/moon.csv) | 551 | 551 | 0 | 0 | 551 |

The Mars example demonstrates that repeat entries can be resolved directly. It gives no retrospective partition of the 10,681,164 archived downward neutron entries. The small samples are for testing the instrument. Their role is separate from the [historical analysis](../README.md).

The local Geant4 installation emitted repeated non-critical `G4Cache` mutex warnings during shutdown. All four outputs passed the event checks. Repeat runs for vacuum and Mars reproduced the example bytes on that installation. A different Geant4 release, physics data, compiler or random engine may change the draws and outcomes.
