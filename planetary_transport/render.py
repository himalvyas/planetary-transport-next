"""Deterministic CSV, SVG and standalone HTML rendering without external assets."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

from .archive import BODIES, Case
from .analysis import Results

ASSETS = Path(__file__).parent / "assets"
COLOURS = {"earth": "#00746b", "mars": "#bd4723", "moon": "#6550a4"}


def printable(value):
    # Keep output stable under small platform-dependent floating-point differences.
    if isinstance(value, float):
        return float(format(value, ".11g"))
    return value


def csv_text(rows: list[dict]) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: printable(value) for key, value in row.items()})
    return output.getvalue()


def pack(rows: list[dict]) -> dict:
    fields = list(rows[0])
    return {"fields": fields, "rows": [[printable(row[k]) for k in fields] for row in rows]}


def atlas(cases: tuple[Case, ...], results: Results) -> str:
    """Inline validated numbers and assets so a local file works offline."""
    payload = {
        "edges": cases[0].edges,
        "bins": {case.body: [r.spectra for r in case.rings] for case in cases},
        "integrated": pack(results.integrated), "radial": pack(results.radial), "ground": pack(results.ground),
    }
    encoded = json.dumps(payload, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    for marker, filename in (("/* STYLE */", "styles.css"), ("/* SCRIPT */", "atlas.js")):
        html = html.replace(marker, (ASSETS / filename).read_text(encoding="utf-8"))
    return html.replace("DATA_HERE", encoded)


def overview(results: Results) -> str:
    """Draw the observed cumulative distributions with explicit ring boundaries."""
    def selected(row):
        return row["particle"] == "neutron" and row["direction"] == "down"

    def point(radius, fraction):
        return 104 + radius / 49000 * 615, 435 - 252 * fraction

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1180" height="562" viewBox="0 0 1180 562" '
        'role="img" aria-labelledby="title desc">',
        '<title id="title">Downward neutron entries by radius and model</title>',
        '<desc id="desc">The Earth model has the most compact distribution. Mars has the widest. '
        'The lunar model lies between them. Coverage measures the share inside the energy window.</desc>',
        '<rect width="1180" height="562" rx="20" fill="#f6f6f1"/>',
        '<g fill="#162c3b" font-family="Arial, sans-serif">',
        '<text x="48" y="48" fill="#006d67" font-size="15" font-weight="bold" letter-spacing="2">'
        'GEANT4   /   MARCH 2026   /   750,000 EVENTS</text>',
        '<text x="46" y="102" font-size="42" font-family="Georgia,serif">How far do downward neutrons spread?</text>',
        '<text x="48" y="144" font-size="18">Cumulative share of entries within the 49 km disc</text>',
        '<path d="M765 138 V470" stroke="#c4cfcc"/>',
        '<text x="800" y="144" font-size="18">Ring reaching 90% of entries</text>',
    ]
    for level in (0, 25, 50, 75, 100):
        _, y = point(0, level / 100)
        svg.append(f'<path d="M104 {y:.1f} H719" stroke="#cdd7d3"/>')
        svg.append(f'<text x="88" y="{y+6:.1f}" font-size="16" text-anchor="end">{level}%</text>')
    for distance in (0, 10, 20, 30, 40, 49):
        x, _ = point(distance * 1000, 0)
        svg.append(f'<text x="{x:.1f}" y="462" font-size="16" text-anchor="middle">{distance}</text>')
    svg.append('<text x="412" y="489" font-size="16" text-anchor="middle">Radius (km)</text>')
    svg.append('<path d="M104 208.2 H719" stroke="#83948f" stroke-dasharray="4 5" />')
    svg.append('<text x="719" y="230" font-size="15" fill="#4d6575" text-anchor="end">90%</text>')
    for idx, body in enumerate(BODIES):
        rows = [r for r in results.radial if selected(r) and r["body"] == body]
        main = next(r for r in results.integrated if selected(r) and r["body"] == body)
        path = "M104 435"
        for row in rows:
            x, y = point(row["outer_m"], row["cumulative"])
            path += f" H{x:.2f} V{y:.2f}"
        colour = COLOURS[body]
        dash = ["none", "11 4", "4 3"][idx]
        svg.append(f'<path d="{path}" fill="none" stroke="{colour}" stroke-width="3.7" '
                   f'stroke-linejoin="round" stroke-dasharray="{dash}"/>')
        x, y = point(main["r90_high_m"], .9)
        svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="6" fill="{colour}" stroke="white" stroke-width="2"/>')
        height = 197 + 104 * idx
        band = f'{main["r90_low_m"]/1000:.2f}–{main["r90_high_m"]/1000:.2f} km'
        coverage = main["coverage"]
        svg.append(f'<path d="M800 {height-6} h36" stroke="{colour}" stroke-width="4" stroke-dasharray="{dash}"/>')
        svg.append(f'<text x="847" y="{height}" font-size="19" fill="{colour}" font-weight="bold">{body.title()}</text>')
        svg.append(f'<text x="1132" y="{height}" font-size="19" text-anchor="end">{band}</text>')
        svg.append(f'<rect x="800" y="{height+15}" width="332" height="7" rx="3" fill="#dae2de"/>')
        svg.append(f'<rect x="800" y="{height+15}" width="{332*coverage:.2f}" height="7" rx="3" fill="{colour}"/>')
        share = f"{coverage:.3%}" if coverage > .999 else f"{coverage:.2%}"
        svg.append(f'<text x="800" y="{height+47}" fill="#4d6575" font-size="16">{share} inside the energy window</text>')
    svg.extend([
        '<path d="M48 509 H1132" stroke="#c4cfcc"/>',
        '<text x="48" y="540" fill="#4d6575" font-size="16">Each step adds one 980 m ring. '
        'The energy window runs from 0.001 MeV to below 20 MeV. A track can enter repeatedly.</text>',
        '</g></svg>\n',
    ])
    return "\n".join(svg)


def render(cases: tuple[Case, ...], results: Results) -> dict[str, bytes]:
    files = {f"{table}.csv": csv_text(rows).encode("utf-8") for table, rows in vars(results).items()}
    files["index.html"] = atlas(cases, results).encode("utf-8")
    files["overview.svg"] = overview(results).encode("utf-8")
    digest = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    )
    return {**files, "SHA256SUMS": digest.encode("ascii")}


def publish_local(files: dict[str, bytes], folder: Path, check: bool = False) -> None:
    """Refuse output collisions. The same command may be repeated when bytes agree."""
    if folder.is_symlink():
        raise ValueError(f"Expected an ordinary directory at {folder}")
    mismatch = []
    for name, expected in files.items():
        file = folder / name
        if file.is_symlink() or (file.exists() and file.read_bytes() != expected) or (check and not file.is_file()):
            mismatch.append(name)
    if mismatch:
        raise ValueError(f"Output differs or is unavailable in {folder} ({', '.join(mismatch)})")
    if check:
        return
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        path = folder / name
        if not path.exists():
            with path.open("xb") as handle:
                handle.write(data)
