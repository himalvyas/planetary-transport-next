"""Extract a portable, path-free bundle from the dated merged and batch records.

This is needed only by a custodian of the source campaign. Analysis and all
tests use the packaged copy. Never copy raw runinfo from a batch, as it can
contain an absolute path to the macro.
"""

import argparse
import csv
import hashlib
import math
from pathlib import Path

BODIES = ("earth", "mars", "moon")
TALLIES = ("airN_down", "airN_up", "airG_down", "airG_up")
COLUMNS = ("events", "emitted_neutrons", "emitted_gammas")
METADATA = ("body", "batch", *COLUMNS, "seed1", "seed2", "air_sha256", "ground_sha256")
RINGS = ("body", "batch", "ring", *TALLIES, "ground_edep_J")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, strict=True))


def extract(source, destination):
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Choose a new or empty output directory")
    destination.mkdir(parents=True, exist_ok=True)
    with (destination / "batches.csv").open("w", newline="", encoding="utf-8") as meta_file, (
        destination / "batch_rings.csv"
    ).open("w", newline="", encoding="utf-8") as ring_file:
        meta = csv.writer(meta_file, lineterminator="\n")
        rings = csv.writer(ring_file, lineterminator="\n")
        meta.writerow(METADATA)
        rings.writerow(RINGS)
        for body in BODIES:
            run = f"{body}_prod"
            merged = source / body / run
            for filename in (f"results_air_{run}.csv", f"results_ground_{run}.csv",
                             f"spectra_air_{run}.csv", f"runinfo{run}.txt"):
                data = (merged / filename).read_bytes()
                if filename.endswith(".txt"):
                    expected = (
                        f"tag = {run}\nplanet = {body}\nphysics = FTFP_BERT_HP\n"
                        "macro = (merged chunked run)\nevent = 250000\nchunks = 25\nthreads = 10\n"
                    )
                    require(data == expected.encode(), f"Unexpected merged metadata for {body}")
                (destination / filename).write_bytes(data)
            reference = rows(merged / f"results_ground_{run}.csv")
            for batch in range(1, 26):
                tag = f"{run}_chunk{batch:03d}"
                folder = source / body / tag
                metadata = dict(line.split(" = ", 1) for line in
                                (folder / f"runinfo{tag}.txt").read_text().splitlines())
                expected = dict(tag=tag, planet=body, physics="FTFP_BERT_HP", event="10000",
                                threads="10", chunk_index=str(batch), chunk_count="25")
                require(all(metadata.get(k) == v for k, v in expected.items()), tag)
                air_path = folder / f"results_air_{tag}.csv"
                ground_path = folder / f"results_ground_{tag}.csv"
                air, ground = rows(air_path), rows(ground_path)
                require(len(air) == len(ground) == len(reference) == 50, tag)
                totals = [int(air[0][column]) for column in COLUMNS]
                require(totals[0] == 10000 and min(totals) > 0, tag)
                meta.writerow([body, batch, *totals, int(metadata["seed1"]), int(metadata["seed2"]),
                               digest(air_path), digest(ground_path)])
                for index, (a, g, ref) in enumerate(zip(air, ground, reference)):
                    require([int(a[c]) for c in COLUMNS] == totals, tag)
                    for col in ("ring", "rmid_m", "area_m2"):
                        require(float(a[col]) == float(g[col]) == float(ref[col]), tag)
                    require(int(a["ring"]) == index and
                            float(g["ground_mass_kg"]) == float(ref["ground_mass_kg"]), tag)
                    require(math.isclose(float(g["dose_Gy"]), float(g["ground_edep_J"]) /
                                         float(g["ground_mass_kg"]), rel_tol=2e-9), tag)
                    for key in TALLIES:
                        species, direction = key[3:].split("_")
                        observed = float(a[f"fluence{species}{direction}_per_m2_per_emitted{species}"])
                        norm = totals[1 if species == "N" else 2] * float(a["area_m2"])
                        require(math.isclose(observed, int(a[key]) / norm, rel_tol=2e-9), tag)
                    rings.writerow([body, batch, index, *(int(a[k]) for k in TALLIES), g["ground_edep_J"]])
    files = sorted(destination.iterdir())
    (destination / "SHA256SUMS").write_text(
        "".join(f"{digest(file)}  {file.name}\n" for file in files), encoding="ascii"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="Dated campaign containing all 75 batch directories")
    parser.add_argument("output", type=Path, help="New or empty folder")
    args = parser.parse_args()
    extract(args.campaign, args.output)
