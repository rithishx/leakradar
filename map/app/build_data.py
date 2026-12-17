"""Build the data bundle for the map app from the pipeline's real output.

Run from the repository root:

    python map/app/build_data.py \
        --events  data/live/events_20261217.jsonl \
        --scored  out/scored_real.jsonl \
        --cutoff  out/cutoff_real.json \
        --rels    data/20261201.as-rel2.txt.bz2 \
        --org     data/20261201.as-org2info.jsonl.gz \
        --countries "data/delegated-*-extended-latest" \
        --hegemony data/hegemony.csv \
        --geo     map/app/data/ne_50m_admin_0_countries.geojson \
        --places  map/app/data/ne_10m_populated_places_simple.geojson \
        --out     map/app/data

Nothing here changes the methodology. Leak detection, the leaker and the
score all come from the pipeline (events.jsonl, scored.jsonl). This script
only prepares them for display:

* Path direction. The event builder stores each example path as RIS gives
  it: observing peer first, origin last (prepends already compressed). For
  announcement replay we reverse it to origin -> peer. The raw path is kept.
* Suspect edge. We re-run the pipeline's own valley-free check
  (leakradar.detect.valley_free) on each example path. If it names the same
  leaker as the event, the suspect export is the edge leaker -> next AS
  towards the peer. If it does not, the edge stays unassigned and only the
  event is marked, as the brief requires.
* Locations. ASes are placed at their RIR country of registration (country
  level, approximate). ASes with no registration record stay unlocated: they
  remain in the path list and the segments that touch them are 'unknown'.
* Loops. A compressed path that repeats an ASN is marked ambiguous and the
  segments touching the repeated ASN are 'unknown'.
"""
import argparse
import csv
import glob
import gzip
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))

from leakradar.detect import valley_free                      # noqa: E402
from leakradar.reference import (EUROPE, load_as2org,          # noqa: E402
                                 load_asn_country, load_rels)


# ---------------------------------------------------------------- helpers ---
def read_jsonl(path):
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip() and not l.startswith("#")]


def load_org_names(path):
    """CAIDA as-org2info JSONL -> ({asn: as_name}, {asn: org_name})."""
    op = gzip.open if path.endswith(".gz") else open
    org_name, as_name, as_org = {}, {}, {}
    with op(path, "rt") as f:
        for line in f:
            if not line.startswith("{"):
                continue
            r = json.loads(line)
            t = str(r.get("type", "")).upper()
            if t == "ORGANIZATION":
                org_name[r.get("organizationId")] = r.get("name")
            elif t == "ASN":
                try:
                    a = int(r.get("asn"))
                except (TypeError, ValueError):
                    continue
                as_name[a] = r.get("name")
                as_org[a] = r.get("organizationId")
    orgs = {a: org_name.get(o) for a, o in as_org.items() if org_name.get(o)}
    return as_name, orgs


def short_org(name):
    if not name:
        return None
    n = name.strip()
    for suf in [", Inc.", " Inc.", " Inc", ", LLC", " LLC", " Ltd.", " Ltd", " Limited",
                " GmbH", " S.A.", " SA", " AG", " B.V.", " BV", " S.p.A.", " SpA",
                " Sp. z o.o.", " AB", " AS", " Oy", " plc", " PLC", " SAS", " s.r.o."]:
        if n.endswith(suf):
            n = n[: -len(suf)].rstrip(" ,")
    return n[:28] + "…" if len(n) > 29 else n


def order_path(raw):
    """raw: ASNs as stored by the event builder (peer first, origin last).

    Returns (origin_first, flags). Prepends are compressed again defensively;
    a repeated non-adjacent ASN marks the path as containing a loop.
    """
    compressed = [a for i, a in enumerate(raw) if i == 0 or a != raw[i - 1]]
    flags = {"prepend_removed": len(compressed) != len(raw)}
    seen, loops = set(), set()
    for a in compressed:
        if a in seen:
            loops.add(a)
        seen.add(a)
    flags["loop_asns"] = sorted(loops)
    return list(reversed(compressed)), flags


def segments_for(ann, leaker_found, located, loops):
    """ann: origin-first ASNs. Returns segments for announcement replay."""
    segs = []
    for i in range(len(ann) - 1):
        a, b = ann[i], ann[i + 1]
        kind, why = "announce", None
        if a in loops or b in loops:
            kind, why = "unknown", "path repeats this ASN (loop or AS-set artefact)"
        elif not (located.get(a) and located.get(b)):
            kind, why = "unknown", "hop has no registration location"
        if leaker_found is not None and a == leaker_found and kind == "announce":
            kind = "suspect"
        elif leaker_found is not None and a == leaker_found:
            why = (why or "") + "; suspect export, location unknown"
        segs.append({"from": a, "to": b, "kind": kind, "why": why})
    return segs


def spread_positions(asns_by_cc, anchors):
    """Country-level placement with a deterministic phyllotaxis spread so ASes
    of one country do not stack. Positions are approximate by construction."""
    pos = {}
    golden = math.radians(137.50776)
    for cc, asns in asns_by_cc.items():
        if cc not in anchors:
            continue
        lat0, lon0 = anchors[cc]
        n = len(asns)
        rmax = min(1.6, 0.25 + 0.12 * math.sqrt(n))          # degrees
        coslat = max(0.3, math.cos(math.radians(lat0)))
        for i, a in enumerate(sorted(asns)):
            if n == 1:
                pos[a] = (round(lat0, 4), round(lon0, 4))
                continue
            r = rmax * math.sqrt((i + 0.5) / n)
            th = i * golden
            pos[a] = (round(lat0 + r * math.sin(th), 4),
                      round(lon0 + r * math.cos(th) / coslat, 4))
    return pos


# ------------------------------------------------------------------ main ---
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True)
    ap.add_argument("--scored", required=True)
    ap.add_argument("--cutoff")
    ap.add_argument("--rels", required=True)
    ap.add_argument("--org")
    ap.add_argument("--countries", nargs="+", required=True)
    ap.add_argument("--hegemony")
    ap.add_argument("--geo", required=True, help="Natural Earth admin-0 countries GeoJSON")
    ap.add_argument("--places", required=True, help="Natural Earth populated places GeoJSON")
    ap.add_argument("--out", default="map/app/data")
    ap.add_argument("--source-label", default="RIPE RIS Live")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)

    events = read_jsonl(a.events)
    meta_path = a.events + ".meta.json"
    run_meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    scored = {e["id"]: e for e in read_jsonl(a.scored)}
    cutoff = json.load(open(a.cutoff)) if a.cutoff else None

    rel = load_rels(a.rels)
    files = [f for pat in a.countries for f in (glob.glob(pat) or [pat])]
    country = load_asn_country(files)
    org_sib = load_as2org(a.org) if a.org else {}
    as_name, org_name = load_org_names(a.org) if a.org else ({}, {})

    # ---- geography -------------------------------------------------------
    gj = json.load(open(a.geo))
    feats, anchors, names = [], {}, {}
    fix = {"FRA": "FR", "NOR": "NO", "KOS": "XK"}
    for f in gj["features"]:
        p = f["properties"]
        cc = p.get("ISO_A2_EH") or p.get("ISO_A2")
        if not cc or cc == "-99":
            cc = fix.get(p.get("ADM0_A3"), p.get("ADM0_A3"))
        name = p.get("NAME_EN") or p.get("NAME")
        names[cc] = name
        if p.get("LABEL_Y") is not None:
            anchors[cc] = (float(p["LABEL_Y"]), float(p["LABEL_X"]))

        def rnd(c):
            return [rnd(x) for x in c] if isinstance(c[0], list) else [round(c[0], 3), round(c[1], 3)]
        feats.append({"type": "Feature", "id": len(feats),
                      "properties": {"cc": cc, "name": name, "eu": cc in EUROPE},
                      "geometry": {"type": f["geometry"]["type"], "coordinates": rnd(f["geometry"]["coordinates"])}})
    with open(os.path.join(a.out, "countries.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f, separators=(",", ":"))

    pl = json.load(open(a.places))
    places = []
    for f in pl["features"]:
        p = f["properties"]
        places.append([p.get("nameascii") or p.get("name"), p.get("iso_a2"),
                       round(p["latitude"], 3), round(p["longitude"], 3),
                       int(p.get("pop_max") or 0), int(p.get("scalerank") or 10)])
    places.sort(key=lambda r: -r[4])
    with open(os.path.join(a.out, "places.json"), "w") as f:
        json.dump(places, f, separators=(",", ":"))

    # ---- paths, suspect edges, locations --------------------------------
    all_asns = set()
    for e in events:
        for p in e.get("example_paths", []):
            all_asns.update(int(x) for x in p.split())
    asns_by_cc = {}
    for asn in all_asns:
        cc = country.get(asn)
        if cc:
            asns_by_cc.setdefault(cc, []).append(asn)
    pos = spread_positions(asns_by_cc, anchors)
    located = {asn: asn in pos for asn in all_asns}

    stats = dict(paths=0, suspect_edge_assigned=0, suspect_edge_unassigned=0,
                 unlocated_hops=0, loop_paths=0)
    out_events, edges = [], {}
    for e in events:
        paths = []
        for p in e.get("example_paths", []):
            raw = [int(x) for x in p.split()]
            ann, flags = order_path(raw)
            loops = set(flags["loop_asns"])
            verdict, leaker, ltype, unknown = valley_free(tuple(ann), rel, org_sib)
            if verdict != "leak" or leaker != e["leaker"]:
                v2, l2, t2, u2 = valley_free(tuple(ann), rel, {})
                if v2 == "leak" and l2 == e["leaker"]:
                    verdict, leaker, ltype, unknown = v2, l2, t2, u2
            found = leaker if (verdict == "leak" and leaker == e["leaker"]) else None
            segs = segments_for(ann, found, located, loops)
            suspect = next(([s["from"], s["to"]] for s in segs if s["kind"] == "suspect"), None)
            if found is not None and suspect is None and found in ann and ann.index(found) < len(ann) - 1:
                suspect = None   # leaker known but its edge touches an unlocated or looped hop
            stats["paths"] += 1
            stats["suspect_edge_assigned" if suspect else "suspect_edge_unassigned"] += 1
            stats["unlocated_hops"] += sum(1 for x in ann if not located.get(x))
            stats["loop_paths"] += 1 if loops else 0
            for s in segs:
                if s["kind"] != "unknown":
                    k = (min(s["from"], s["to"]), max(s["from"], s["to"]))
                    edges[k] = edges.get(k, 0) + 1
            paths.append({"raw": raw, "ann": ann, "segments": segs,
                          "suspect_edge": suspect,
                          "suspect_status": "edge" if suspect else ("event" if found is None else "edge-unlocated"),
                          "leak_type": ltype, "unknown_links": unknown,
                          "loop_asns": flags["loop_asns"],
                          "prepend_removed": flags["prepend_removed"],
                          "unlocated": [x for x in ann if not located.get(x)]})
        spans = e.get("point_spans", [])
        collectors = sorted({s[0].split("|")[0] for s in spans})
        sc = scored.get(e["id"], {})
        regions = {}
        for cc, r in (sc.get("regions") or {}).items():
            ci = r.get("ci95") or [None, None]
            regions[cc] = [r["score"], ci[0], ci[1], r["spread"], r["duration_component"], r["dependency"]]
        best = max((v[0] for v in regions.values()), default=None)
        out_events.append({
            "id": e["id"], "leaker": e["leaker"], "status": e.get("status"),
            "start": e.get("start"), "end": e.get("end"), "duration_s": e.get("duration_s"),
            "n_points": e.get("n_points"), "n_prefixes": e.get("n_prefixes"),
            "n_origins": e.get("n_origins"), "origins": e.get("origins", []),
            "leak_types": e.get("leak_types", []), "spread": e.get("spread"),
            "collectors": collectors, "n_collectors": len(collectors),
            "point_spans": [[s[0], s[1], s[2]] for s in spans[:400]],
            "brief": sc.get("brief"), "best": best, "regions": regions, "paths": paths,
        })
    out_events.sort(key=lambda x: -(x["best"] or 0))

    # ---- per-AS info -----------------------------------------------------
    ases = {}
    for asn in all_asns:
        cc = country.get(asn)
        ases[str(asn)] = {
            "cc": cc, "country": names.get(cc) if cc else None,
            "as_name": as_name.get(asn), "org": short_org(org_name.get(asn)),
            "pos": list(pos[asn]) if asn in pos else None,
            "loc": "country" if asn in pos else ("unregistered" if not cc else "no-anchor"),
        }

    hege = {}
    if a.hegemony:
        origins = {o for e in out_events for o in e["origins"]}
        with open(a.hegemony, newline="") as f:
            for row in csv.DictReader(r for r in f if not r.startswith("#")):
                asn = int(row["asn"])
                if asn in origins:
                    hege.setdefault(str(asn), {})[row["region"].strip().upper()] = float(row["hege"])

    starts = [e["start"] for e in out_events if e["start"]]
    ends = [e["end"] or e["start"] for e in out_events if e["start"]]
    bundle = {
        "meta": {
            "source": a.source_label, "events_file": os.path.basename(a.events),
            "session_start": min(starts) if starts else None,
            "session_end": max(ends) if ends else None,
            "total_points": run_meta.get("total_points"),
            "run_stats": run_meta.get("stats"),
            "cutoff_s": (cutoff or {}).get("cutoff_s"), "cutoff_method": (cutoff or {}).get("method"),
            "cutoff_detail": cutoff,
            "build_stats": stats,
            "europe": sorted(EUROPE),
            "notes": {
                "locations": "ASes are placed at their RIR country of registration, spread around the "
                             "country label point. Positions are approximate and country-level.",
                "arcs": "Arcs are schematic BGP control-plane adjacencies, not packet paths, fibre routes or latency.",
                "timing": "Replay timing is illustrative. Hop order comes from AS_PATH; hops have no measured timestamps.",
                "suspect": "Suspect export edge from the pipeline's valley-free check (leaker -> next AS towards the peer).",
                "aspa": "No ASPA records were loaded for this run.",
                "rpki": "RPKI origin validation is not computed by the pipeline.",
                "prefixes": "The event builder stores the number of prefixes, not the prefix list.",
                "severity": "The pipeline defines no severity bands; scores are shown as numbers.",
            },
        },
        "events": out_events,
        "ases": ases,
        "edges": [[k[0], k[1], w] for k, w in edges.items()],
        "hegemony": hege,
    }
    with open(os.path.join(a.out, "bundle.json"), "w") as f:
        json.dump(bundle, f, separators=(",", ":"))
    print(f"events {len(out_events)}, ASes {len(ases)}, edges {len(edges)}, stats {stats}")


if __name__ == "__main__":
    main()
