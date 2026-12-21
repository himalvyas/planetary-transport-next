# Planetary Transport

Run a Geant4 particle simulation, rotate the recorded tracks in 3D and compare two environments while holding the beam and detector fixed. The engine records when each neutron or gamma ray enters the detector, which particles return and where energy is deposited in the ground.

## Run from a checkout

Use Python 3.10+ with no third-party Python packages. The recorded example works immediately.

```sh
python3 simulate.py studio --preview
```

For live runs, use a C++17 compiler, CMake 3.16+ and Geant4 11 with its physics datasets. The tested version is 11.2.0. Put `geant4-config` on your path or set `Geant4_DIR` and the matching data paths. Run `python3 simulate.py studio` or open **Open Studio.command** on macOS. The first launch builds the engine.

- Drag to rotate, Shift-drag to pan and scroll to zoom. Select a particle or event, or press **[** and **]** to inspect steps. The local view clips distant segments. Zoom out to see more. A dashed arc marks a clipped view.
- **Pin baseline** keeps the current per-event values for comparison. Change one parameter and run again. The four most recent completed runs stay in memory until you close the local server. Export a ZIP to keep the data.
- Studio listens on the loopback interface. Press Ctrl-C in the terminal to stop it. The bundled Mars example contains measured steps from eight of its 24 simulated events. Its histograms use all 24 events.

## Command line

```sh
python3 simulate.py run --body mars --events 48 --seed 317 --source gamma \
  --lines 0.511:2,1.275:1 --direction cone --cone-deg 25 --height-m 120 \
  --disc-radius-m 3 --ground sand --upper-depth-m 0.08 --lower-ground basalt \
  --depth-m 0.3 --depth-bins 12 --trace-events 8 --out runs/example
python3 simulate.py validate runs/example
python3 simulate.py replay runs/example --out example.html
```

Use a new output directory. The replay is a portable viewer for the recorded data and works offline. Run `python3 simulate.py run --help` for every parameter. With a prebuilt executable, place `--binary PATH` before the command.

| Control | Implementation |
| --- | --- |
| Pressure, temperature, composition and column density | [Integrated air profiles and depth-dependent material mixtures](simulation/Environment.cc) |
| Offset discs, tilted beams, cones and weighted lines | [Beam geometry](simulation/Beam.hh), [line spectrum](simulation/LineSpectrum.hh), [adaptive sampler](simulation/SourceEnergy.hh) |
| Three physics lists, real track steps and secondary particles | [Geant4 transport](simulation/Transport.cc) |
| Virtual rings, timing, spectral tails and mass-weighted depth bins | [Detector scoring](simulation/Tallies.cc) |
| Output integrity and interrupted runs | [Validation](planetary_transport/experiment_results.py) and [experiment runner](planetary_transport/experiments.py) |

## Repeat an experiment

```sh
python3 simulate.py sweep examples/plan.json --dry-run
python3 simulate.py sweep examples/plan.json --out runs/first
```

Reissue the same command to verify and reuse completed cases. A changed plan, executable or checked output requires a different directory. The default is one process. Up to four independent jobs can run with `--workers`. Matched seed labels do not imply identical particle histories. Standard errors use replicate-level variation.

[Four-run starter](examples/plan.json) · [Mars trace](examples/mars.json) · [Change the atmosphere over basalt](examples/atmospheres.json) · [Vary one soil property at a time](examples/layers.json)

## Tests and limits

```sh
python3 -m unittest discover -s tests -v
python3 simulate.py check
```

The first command runs offline. The second runs native controls for solid angle, a tilted beam, time of flight, energy tails, pressure, layered mass and repeatability. To test the numerical C++ code without Geant4, use `cmake -S simulation -B build/model`, `cmake --build build/model` and `ctest --test-dir build/model`. Run `build/model/source-test --benchmark` to compare energy samplers.

The models use flat local surfaces, dry atmospheric profiles and material proxies. Counts are detector entries. Repeated entries and secondary particles can raise them above the number of primaries. The model has no external observational calibration. The original segmented probe and the new continuous detector count different boundaries.

The archived simulations come from Himal Vyas’s [physics dissertation and original Geant4 model](https://github.com/himalvyas/planetary-transport-original) at Queen Mary University of London. Explore the [atlas](docs/index.html), [batch analysis](METHODS.md), [input record](DATA.md) and [event probe](simulation/README.md). Run `python3 -m planetary_transport verify` to audit those inputs.

This project uses the [Geant4 toolkit](https://geant4.web.cern.ch/download/license), developed by the Geant4 Collaboration. The toolkit and its physics data are installed separately.
