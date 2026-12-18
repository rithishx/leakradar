"""Serve the map app (map/app) with live data.

The live collection (or a paced replay) writes a snapshot of its current events every few
seconds (`leakradar.cli live|replay --snapshot FILE`). This server turns that snapshot into
the same bundle format as map/app/build_data.py, scored, and serves it at
/data/bundle.json, so the existing app shows live data with no change. Reload the page to
see the newest state; /data/live.json is the same bundle for a page that polls.

    python map/live_server.py --snapshot data/live/snapshot.json \
        --rels data/20261201.as-rel2.txt.bz2 --org data/20261201.as-org2info.jsonl.gz \
        --countries data/delegated-*-extended-latest --hegemony data/hegemony.csv \
        --aspa data/rpki/json --cutoff 120
    open http://localhost:8765

How a live bundle differs from an archive one (build_data.py):
* Scores have no 95% interval: the bootstrap is too slow to rerun every few seconds.
  Open events are scored on their duration so far, so a sustained leak's score rises.
* AS positions are computed once for every registered AS, so nodes do not move between
  refreshes (build_data.py spreads only the ASes present in its events). With --peeringdb,
  ASes listed in PeeringDB sit at their home city (map/place.py) instead of their country.
* At most --max-events events are sent: the newest (started in the last 2 minutes) first,
  then the highest scores.
* Each event carries an ASPA verdict when --aspa is given (confirmed / cannot_tell /
  contradicted, from leakradar.aspa.check_event).
Everything else (path order, suspect edge, segments, notes) reuses build_data.py's own
helpers, so the two stay in step.
"""
import argparse
import glob
import importlib.util
import json
import os
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from leakradar.detect import valley_free                                  # noqa: E402
from leakradar.hegemony import load_hegemony                              # noqa: E402
from leakradar.reference import (EUROPE, load_as2org, load_asn_country,   # noqa: E402
                                 load_rels)
from leakradar.severity import score_event                                # noqa: E402

_spec = importlib.util.spec_from_file_location("build_data", os.path.join(HERE, "app", "build_data.py"))
bd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bd)

NOTES = {
    "locations": "ASes are placed at their RIR country of registration, spread around the country label "
                 "point. Positions are approximate and country-level.",
    "arcs": "Arcs are schematic BGP control-plane adjacencies, not packet paths, fibre routes or latency.",
    "timing": "Replay timing is illustrative. Hop order comes from AS_PATH; hops have no measured timestamps.",
    "suspect": "Suspect export edge from the pipeline's valley-free check (leaker -> next AS towards the peer).",
    "rpki": "RPKI origin validation is not computed by the pipeline.",
    "prefixes": "The event builder stores the number of prefixes, not the prefix list.",
    "severity": "Live scores: no 95% interval (bootstrap skipped for speed); open events are scored on "
                "their duration so far. The cut-off is provisional until fitted on days of data.",
}


class Context:
    """Reference data, loaded once."""

    def __init__(self, a):
        t0 = time.time()
        self.rel = load_rels(a.rels)
        files = [f for pat in a.countries for f in (glob.glob(pat) or [pat])]
        self.country = load_asn_country(files)
        self.org_sib = load_as2org(a.org) if a.org else {}
        self.as_name, self.org_name = bd.load_org_names(a.org) if a.org else ({}, {})
        self.hege = load_hegemony(a.hegemony)
        self.hege_by_asn = {}
        for cc, tab in self.hege.items():
            for asn, h in tab.items():
                self.hege_by_asn.setdefault(asn, {})[cc] = h
        self.cutoff, self.cutoff_method = parse_cutoff(a.cutoff)
        self.aspa, self.aspa_src = None, None
        if a.aspa:
            from leakradar.aspa import check_event, load_aspa
            self.aspa, self.check_event = load_aspa(a.aspa), check_event
            self.aspa_src = os.path.basename(a.aspa)
        self.anchors, self.names = geography(a.geo)
        by_cc = {}
        for asn, cc in self.country.items():
            by_cc.setdefault(cc, []).append(asn)
        self.pos = bd.spread_positions(by_cc, self.anchors)          # every registered AS, stable
        self.city, self.places_src = {}, None                         # asn -> (city, cc) from PeeringDB
        if getattr(a, "peeringdb", None):
            sys.path.insert(0, HERE)
            from place import Places
            places = Places(a.peeringdb)
            city_pos, self.city = places.place(self.country)
            self.pos.update(city_pos)                                  # home city wins over country
            self.places_src = places.source
        self.max_events = a.max_events
        self.max_links = getattr(a, "max_links", 1500)
        print(f"reference data loaded in {time.time() - t0:.1f}s: {len(self.rel) // 2} relationships, "
              f"{len(self.country)} ASN countries, {len(self.hege)} hegemony regions, "
              f"ASPA records: {len(self.aspa) if self.aspa is not None else 'none'}, cut-off {self.cutoff:.0f}s, "
              f"{f'{len(self.city)} ASes at a PeeringDB home city' if self.city else 'ASes at their registration country'}")


def parse_cutoff(v):
    try:
        return float(v), "provisional (set with --cutoff)"
    except ValueError:
        with open(v) as f:
            c = json.load(f)
        return float(c["cutoff_s"]), c.get("method") or "from " + os.path.basename(v)


def geography(path):
    """Country label points and names, as build_data.py reads them."""
    gj = json.load(open(path))
    anchors, names = {}, {}
    fix = {"FRA": "FR", "NOR": "NO", "KOS": "XK"}
    for f in gj["features"]:
        p = f["properties"]
        cc = p.get("ISO_A2_EH") or p.get("ISO_A2")
        if not cc or cc == "-99":
            cc = fix.get(p.get("ADM0_A3"), p.get("ADM0_A3"))
        names[cc] = p.get("NAME_EN") or p.get("NAME")
        if p.get("LABEL_Y") is not None:
            anchors[cc] = (float(p["LABEL_Y"]), float(p["LABEL_X"]))
    return anchors, names


def display_event(ctx, e, sc, located, stats, edges):
    """One event in the bundle format of build_data.py (same steps, same fields)."""
    paths = []
    for p in e.get("example_paths", []):
        raw = [int(x) for x in p.split()]
        ann, flags = bd.order_path(raw)
        loops = set(flags["loop_asns"])
        verdict, leaker, ltype, unknown = valley_free(tuple(ann), ctx.rel, ctx.org_sib)
        if verdict != "leak" or leaker != e["leaker"]:
            v2, l2, t2, u2 = valley_free(tuple(ann), ctx.rel, {})
            if v2 == "leak" and l2 == e["leaker"]:
                verdict, leaker, ltype, unknown = v2, l2, t2, u2
        found = leaker if (verdict == "leak" and leaker == e["leaker"]) else None
        segs = bd.segments_for(ann, found, located, loops)
        suspect = next(([s["from"], s["to"]] for s in segs if s["kind"] == "suspect"), None)
        stats["paths"] += 1
        stats["suspect_edge_assigned" if suspect else "suspect_edge_unassigned"] += 1
        stats["unlocated_hops"] += sum(1 for x in ann if not located.get(x))
        stats["loop_paths"] += 1 if loops else 0
        for s in segs:
            if s["kind"] != "unknown":
                k = (min(s["from"], s["to"]), max(s["from"], s["to"]))
                edges[k] = edges.get(k, 0) + 1
        paths.append({"raw": raw, "ann": ann, "segments": segs, "suspect_edge": suspect,
                      "suspect_status": "edge" if suspect else ("event" if found is None else "edge-unlocated"),
                      "leak_type": ltype, "unknown_links": unknown, "loop_asns": flags["loop_asns"],
                      "prepend_removed": flags["prepend_removed"],
                      "unlocated": [x for x in ann if not located.get(x)]})
    spans = e.get("point_spans", [])
    collectors = sorted({s[0].split("|")[0] for s in spans})
    regions = {}
    for cc, r in (sc.get("regions") or {}).items():
        ci = r.get("ci95") or [None, None]
        regions[cc] = [r["score"], ci[0], ci[1], r["spread"], r["duration_component"], r["dependency"]]
    best = max((v[0] for v in regions.values()), default=None)
    out = {"id": e["id"], "leaker": e["leaker"], "status": e.get("status"),
           "start": e.get("start"), "end": e.get("end"), "duration_s": e.get("duration_s"),
           "n_points": e.get("n_points"), "n_prefixes": e.get("n_prefixes"),
           "n_origins": e.get("n_origins"), "origins": e.get("origins", []),
           "leak_types": e.get("leak_types", []), "spread": e.get("spread"),
           "collectors": collectors, "n_collectors": len(collectors),
           "point_spans": [[s[0], s[1], s[2]] for s in spans[:400]],
           "brief": sc.get("brief"), "best": best, "regions": regions, "paths": paths}
    if ctx.aspa is not None:
        out["aspa"] = ctx.check_event(ctx.aspa, ctx.rel, e)["aspa"]
    return out


def choose(events, now, limit):
    """Newest events (started in the last 2 minutes) first, then the highest scores."""
    recent = sorted((e for e in events if e.get("start") and now is not None and e["start"] >= now - 120),
                    key=lambda e: -e["start"])[: max(1, limit // 4)]
    keep = {e["id"]: e for e in recent}
    for e in sorted(events, key=lambda e: -(e["best"] or 0)):
        if len(keep) >= limit:
            break
        keep.setdefault(e["id"], e)
    return sorted(keep.values(), key=lambda e: -(e["best"] or 0))


def build_bundle(ctx, snap, source_label="RIPE RIS Live (live)", snapshot_name="snapshot.json"):
    meta_in, events = snap.get("meta", {}), snap.get("events", [])
    now, total = meta_in.get("now"), meta_in.get("total_points") or 0
    all_asns = {int(x) for e in events for p in e.get("example_paths", []) for x in p.split()}
    located = {asn: asn in ctx.pos for asn in all_asns}
    stats = dict(paths=0, suspect_edge_assigned=0, suspect_edge_unassigned=0, unlocated_hops=0, loop_paths=0)
    # score everything, display only the events that will be sent
    scored = {e["id"]: score_event(e, total, ctx.hege, ctx.cutoff, now=now, n_boot=0) for e in events}
    light = []
    for e in events:
        regs = scored[e["id"]]["regions"]
        light.append({"id": e["id"], "start": e.get("start"),
                      "best": max((r["score"] for r in regs.values()), default=None)})
    chosen = {x["id"] for x in choose(light, now, ctx.max_events)}
    edges, out = {}, []
    for e in events:
        if e["id"] in chosen:
            out.append(display_event(ctx, e, scored[e["id"]], located, stats, edges))
    out.sort(key=lambda x: -(x["best"] or 0))
    shown = {int(x) for e in out for p in e["paths"] for x in p["ann"]}
    activity = live_activity(ctx, snap.get("activity"))
    if activity:
        shown.update(a for l in activity["links"] for a in l[:2])
    ases = {}
    for asn in shown:
        cc = ctx.country.get(asn)
        ases[str(asn)] = {"cc": cc, "country": ctx.names.get(cc) if cc else None,
                          "as_name": ctx.as_name.get(asn), "org": bd.short_org(ctx.org_name.get(asn)),
                          "pos": list(ctx.pos[asn]) if asn in ctx.pos else None,
                          "loc": "city" if asn in ctx.city else
                                 "country" if asn in ctx.pos else ("unregistered" if not cc else "no-anchor")}
        if asn in ctx.city:
            ases[str(asn)]["city"] = ctx.city[asn][0]
    origins = {o for e in out for o in e["origins"]}
    hege = {str(a): ctx.hege_by_asn[a] for a in origins if a in ctx.hege_by_asn}
    starts = [e["start"] for e in out if e["start"]]
    ends = [e["end"] or e["start"] for e in out if e["start"]]
    notes = dict(NOTES)
    if ctx.city:
        notes["locations"] = (f"ASes with a PeeringDB entry ({len(ctx.city)}, from {ctx.places_src}) are placed at "
                              "their home city: where PeeringDB lists most of their facilities and exchange points, "
                              "preferring their registration country, spread on a small spiral. Others are placed "
                              "at their RIR country of registration. Positions are approximate and for display only.")
    notes["aspa"] = (f"ASPA verdict per event from {ctx.aspa_src} ({len(ctx.aspa)} records)."
                     if ctx.aspa is not None else "No ASPA records were loaded for this run.")
    written = meta_in.get("written_utc")
    return {
        "meta": {
            "source": source_label, "events_file": snapshot_name,
            "session_start": min(starts) if starts else None, "session_end": max(ends) if ends else None,
            "total_points": total, "run_stats": meta_in.get("stats"),
            "cutoff_s": ctx.cutoff, "cutoff_method": ctx.cutoff_method, "cutoff_detail": None,
            "build_stats": stats, "europe": sorted(EUROPE), "notes": notes,
            "live": {"stream_now": now, "snapshot_written_utc": written,
                     "snapshot_age_s": round(time.time() - written, 1) if written else None,
                     "events_in_snapshot": len(events), "events_shown": len(out),
                     "events_open": meta_in.get("open"), "events_total": meta_in.get("events_total"),
                     "window_s": meta_in.get("window_s")},
        },
        "events": out, "ases": ases,
        "edges": [[k[0], k[1], w] for k, w in edges.items()], "hegemony": hege,
        "activity": activity,
    }


def live_activity(ctx, act):
    """The collector's busiest announcement links, cut to those the map can draw (both ends
    placed) and to `ctx.max_links`. Each link: [a, b, value, per_min, first_seen]."""
    if not act or not act.get("links"):
        return None
    links = [l for l in act["links"] if l[0] in ctx.pos and l[1] in ctx.pos][:ctx.max_links]
    return {"half_life_s": act.get("half_life_s"), "messages": act.get("messages"),
            "links_tracked": act.get("links_tracked"), "links_in_snapshot": len(act["links"]),
            "max": links[0][2] if links else 0, "links": links}


class LiveData:
    """Rebuilds the bundle when the snapshot file changes; serves the cached bytes otherwise."""

    def __init__(self, ctx, snapshot):
        self.ctx, self.snapshot = ctx, snapshot
        self.lock = threading.Lock()
        self.mtime, self.body, self.status = None, None, {}

    def current(self):
        """The snapshot file to show: the path given, or the newest file matching a glob
        (live collection and a replay can both write; the fresher one wins)."""
        if any(c in self.snapshot for c in "*?["):
            files = glob.glob(self.snapshot)
            return max(files, key=os.path.getmtime) if files else None
        return self.snapshot

    def bundle_bytes(self):
        with self.lock:
            path = self.current()
            try:
                m = (path, os.stat(path).st_mtime) if path else None
            except OSError:
                m = None
            if m is None:
                snap = {"meta": {}, "events": []}
            elif m != self.mtime:
                with open(path) as f:
                    snap = json.load(f)
            else:
                return self.body
            t0 = time.time()
            b = build_bundle(self.ctx, snap, snapshot_name=os.path.basename(path or self.snapshot))
            if m is None:
                b["meta"]["live"]["waiting"] = "No snapshot yet: start collect_live.sh or a replay with --snapshot."
            self.body = json.dumps(b, separators=(",", ":")).encode()
            self.mtime = m
            self.status = {"snapshot": path, "built_in_s": round(time.time() - t0, 2),
                           **b["meta"]["live"]}
            return self.body


def make_handler(app_dir, live):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kw):
            super().__init__(*args, directory=app_dir, **kw)

        def _json(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/data/bundle.json", "/data/live.json"):
                return self._json(live.bundle_bytes())
            if path == "/data/status.json":
                live.bundle_bytes()
                return self._json(json.dumps(live.status).encode())
            return super().do_GET()

        def log_message(self, fmt, *args):     # quiet: the browser polls
            pass
    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description="Serve map/app with live LeakRadar data")
    ap.add_argument("--snapshot", default=os.path.join(ROOT, "data", "live", "snapshot*.json"),
                    help="snapshot file, or a glob: the newest match is shown (default data/live/snapshot*.json)")
    ap.add_argument("--rels", required=True)
    ap.add_argument("--org")
    ap.add_argument("--countries", nargs="+", required=True)
    ap.add_argument("--hegemony", required=True)
    ap.add_argument("--aspa", help="rpki-client JSON (data/rpki/json)")
    ap.add_argument("--cutoff", default="120", help="seconds, or a cutoff.json from `leakradar.cli cutoff`")
    ap.add_argument("--geo", default=os.path.join(HERE, "app", "data", "ne", "ne_50m_admin_0_countries.geojson"))
    ap.add_argument("--app", default=os.path.join(HERE, "app"))
    ap.add_argument("--max-events", type=int, default=300)
    ap.add_argument("--max-links", type=int, default=1500, help="announcement links sent to the map")
    ap.add_argument("--peeringdb", help="PeeringDB data (data/peeringdb) to place ASes at their home city")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)
    live = LiveData(Context(a), a.snapshot)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(a.app, live))
    print(f"live map: http://localhost:{a.port}   (snapshot: {a.snapshot}; reload the page for the newest state)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")


if __name__ == "__main__":
    main()
