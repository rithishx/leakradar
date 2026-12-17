"""Export AS paths per event for the globe's node-and-route layer.

Usage (real data):
    python map/export_paths.py out/events.jsonl \
        --countries "data/delegated-*-extended-latest" --out out/paths.json

Reads the example_paths saved by the event builder and the RIR delegated
files that map each ASN to its registration country. Writes paths.json:

    {"<event id>": {"leaker": 1201,
                    "paths": [[1301, 1002, 1201, 1001, 1101], ...],
                    "countries": {"1301": "FR", ...}}}

Paths are peer first, origin last, as events.jsonl stores them. The globe
places each AS at its registration country and draws the hops, with the
hops that touch the leaker in red.
"""
import argparse
import glob
import json
import sys

sys.path.insert(0, ".")
from leakradar.reference import load_asn_country  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("events", help="events.jsonl from replay/live/archive")
    ap.add_argument("--countries", nargs="+", required=True,
                    help="RIR delegated-extended file(s); shell globs allowed")
    ap.add_argument("--out", default="out/paths.json")
    a = ap.parse_args()

    files = [f for pat in a.countries for f in (glob.glob(pat) or [pat])]
    country = load_asn_country(files)
    out = {}
    with open(a.events) as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            e = json.loads(line)
            paths = [[int(x) for x in p.split()] for p in e.get("example_paths", [])]
            if not paths:
                continue
            asns = {x for p in paths for x in p}
            out[str(e["id"])] = dict(
                leaker=e["leaker"], paths=paths,
                countries={str(x): country[x] for x in asns if x in country})
    with open(a.out, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"wrote {a.out}: paths for {len(out)} events")


if __name__ == "__main__":
    main()
