"""Freeze an inspected run as a self-contained offline viewer."""

from __future__ import annotations

import argparse
from pathlib import Path

from .experiment_plan import DEFAULTS
from .experiment_results import CHANNELS, FILES, HEADERS, METRICS
from .native import validate_existing
from .studio_server import ASSETS, encode, example, payload, public_run


def _shareable(data: dict) -> dict:
    """Keep local notes out of the portable HTML by selecting only viewer fields."""

    def select(record, keys):
        if record.keys() <= keys:
            return record
        return {key: value for key, value in record.items() if key in keys}

    channels = {"_".join(pair) for pair in CHANNELS}
    result = {
        "run": public_run(data["run"]),
        "totals": select(data["totals"], set(METRICS)),
        "files": select(data["files"], {*FILES, "tracks.csv"}),
        "energy": select(data["energy"], channels),
        "time": select(data["time"], channels),
    }
    for group in ("radial", "layers", "tracks", "ground"):
        keys = {"top", "bottom", "kg", "joules"} if group == "ground" else set(HEADERS[group].split(","))
        result[group] = [select(row, keys) for row in data[group]]
    return result


def freeze(data: dict) -> bytes:
    """Inline the same controller used in the live workbench, with no engine access."""
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    css = (ASSETS / "style.css").read_text(encoding="utf-8")
    scripts = [(ASSETS / item).read_text(encoding="utf-8") for item in ("tracks.js", "app.js")]
    html = html.replace('<link rel="stylesheet" href="/style.css">', f"<style>{css}</style>")
    html = html.replace('<meta name="studio" content="STUDIO_NONCE">', '<meta name="studio" content="">')
    html = html.replace('<script src="/tracks.js" defer></script>', "")
    html = html.replace('<script src="/app.js" defer></script>', "")
    policy = (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    html = html.replace(
        '<meta charset="utf-8">',
        f'<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{policy}">',
    )
    obj = encode({"live": False, "defaults": DEFAULTS, "sample": _shareable(data)}).decode()
    safe = obj.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    inline = f'<script id="embedded-run" type="application/json">{safe}</script>\n'
    for code in scripts:
        if "</script" in code.lower():
            raise ValueError("Unexpected closing tag in studio asset")
        inline += "<script>" + code + "</script>\n"
    return html.replace("</body>", inline + "</body>").encode("utf-8")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", nargs="?", type=Path, help="Results folder. Omit for the bundled Mars run.")
    cli.add_argument("--out", required=True, type=Path, help="New .html file")
    options = cli.parse_args(argv)
    if options.out.suffix.lower() != ".html":
        cli.error("Use .html as the file extension")
    if options.run:
        validated = validate_existing(options.run)
        data = payload(options.run, validated)
        data["run"]["config"].setdefault("trace_events", 0)
        data["run"]["config"].setdefault("trace_limit", 20000)
        data["run"].setdefault("trace", {"segments": 0, "truncated": False})
    else:
        data = example()
    content = freeze(data)
    with options.out.open("xb") as file:
        file.write(content)
    print(f"Wrote {options.out} with {len(data['tracks']):,} recorded steps.")
    return 0
