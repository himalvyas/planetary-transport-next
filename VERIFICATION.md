# Verification record

The [continuous integration workflow](.github/workflows/validation.yml) covers the Python campaign checks, regression tests, installed command and standalone C++ classifier. It deliberately keeps the Geant4 transport runs separate so the main checks require no physics data download.

## Reproduce the checks

From the repository root, use Python 3.10+ for the campaign and CMake with a C++17 compiler for the classifier.

```sh
python3 -m planetary_transport verify
python3 -m unittest discover -s tests -v
python3 -m planetary_transport report --out docs --check
cmake -S simulation -B build/accounting -DCMAKE_BUILD_TYPE=Release
cmake --build build/accounting --parallel 1
ctest --test-dir build/accounting --output-on-failure
```

The Python tests include independent analytic limits, direct projection of rays, known jackknife examples, six historical reference ratios, energy-window coverage and damaged inputs. They also check the four new event fixtures, the generated CSVs, the embedded atlas data and the refusal to overwrite modified files.

For the optional browser test, use Node.js and Playwright with Chromium. A local Playwright installation can be confined to an ignored build directory.

```sh
npm install --prefix build/browser playwright@1.62.1
build/browser/node_modules/.bin/playwright install chromium
NODE_PATH="$PWD/build/browser/node_modules" node tests/browser.cjs
```

Alternatively, set `BROWSER_EXECUTABLE` to an existing compatible Chrome or Chromium executable and skip the browser download. [Browser tests](tests/browser.cjs) check that the atlas loads without network requests, responds to chart selection and keyboard input, switches views, exports the expected rows and fits five viewport widths.

## Local evidence

| Check | Observed outcome |
| --- | --- |
| Data integrity and reconciliation | 14 packaged inputs verified. All 75 seed pairs distinct. All 600 air tallies reconciled exactly and all 150 ground energies within tolerance |
| Analytic control | Largest discrepancy below 0.801 rays per annulus for 200,000 projected directions |
| Regression suite | 39 Python tests passed locally |
| Regeneration | All eight report files, including the manifest, matched on Python 3.12 and 3.14 |
| Packaging | A wheel installed into a clean virtual environment. The installed command verified the inputs and reproduced the report outside the source tree |
| Browser | Local Chrome and Playwright passed at 320, 390, 768, 960 and 1,440 pixels. Desktop and phone layouts were inspected visually |
| C++ event accounting | The isolated classifier passed CTest, including valid repeated entries and invalid repeats without a preceding track |
| Full probe | Geant4 11.2.0 built and ran all four 48-event cases. Two repeat runs, vacuum and Mars, matched the saved bytes |

The [simulation notes](simulation/README.md) document the Geant4 commands and local non-critical shutdown warnings. These checks concern data consistency, estimator behaviour and a small new simulation. They do not establish that the assumed planetary models reproduce observations, or that a full historical production run can be replayed bit for bit.
