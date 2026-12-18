"""Command line for the Hackathon 1 prototype.

  python -m leakradar.cli replay  samples/demo_updates.jsonl --rels samples/rels_demo.txt --countries samples/delegated_demo.txt
  python -m leakradar.cli live    --rels data/as-rel2.txt.bz2 --countries data/delegated-*-extended-latest --save data/raw.jsonl
  python -m leakradar.cli archive --start "2019-06-06 08:00:00" --end "2019-06-06 14:00:00" --rels <2019 CAIDA file> --countries ...
"""
import argparse
import glob
import json
import os
import sys
import time
from datetime import datetime, timezone

from . import sources
from .events import EventBuilder
from .reference import european_asns, load_as2org, load_asn_country, load_rels

BUCKETS = [(10, "< 10 s"), (60, "10 s - 1 min"), (600, "1 - 10 min"),
           (3600, "10 min - 1 h"), (float("inf"), "> 1 h")]


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if ts else "-"


def hms(sec):
    if sec is None:
        return "-"
    sec = int(round(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def summary(builder, out=sys.stdout):
    evs = builder.events
    total_points = len(builder.all_points) or None
    print("\n=== Summary ===", file=out)
    print("messages: {obs}  kept (region): {kept}  flagged as leak: {flagged}  "
          "skipped (reserved ASN): {reserved}".format(**builder.stats), file=out)
    print(f"observation points seen: {len(builder.all_points)}   events: {len(evs)} "
          f"({len(builder.open_events())} still open)\n", file=out)
    if not evs:
        return
    print(f"{'id':>4} {'leaker':>8} {'status':>6} {'start (UTC)':>19} {'duration':>9} "
          f"{'points':>6} {'spread':>6} {'prefixes':>8} {'types':>6}", file=out)
    for e in sorted(evs, key=lambda e: -(e.duration(builder.now) or 0)):
        d = e.to_dict(builder.now, total_points)
        print(f"{e.id:>4} {e.leaker:>8} {e.status:>6} {utc(e.start):>19} "
              f"{hms(d['duration_s']):>9} {d['n_points']:>6} {d.get('spread', 0):>6.2f} "
              f"{d['n_prefixes']:>8} {','.join(map(str, d['leak_types'])) or '-':>6}", file=out)
    print("\nEvent durations (first look at the brief-vs-sustained cut-off):", file=out)
    durs = [e.duration(builder.now) or 0 for e in evs]
    lo = 0
    for hi, label in BUCKETS:
        n = sum(1 for d in durs if lo <= d < hi)
        print(f"  {label:>13}: {n:>5}  {'#' * min(n, 60)}", file=out)
        lo = hi


def write_snapshot(builder, path, window_s=1800, activity=None, activity_top=4000):
    """The builder's current state, for the live map: every open event plus the events that
    closed in the last `window_s` seconds (stream time). Written atomically (tmp + rename),
    so a reader never sees half a file."""
    now = builder.now
    total = len(builder.all_points)
    evs = [e.to_dict(now, total) for e in builder.events
           if e.end is None or (now is not None and e.end >= now - window_s)]
    doc = {"meta": {"now": now, "total_points": total, "stats": dict(builder.stats),
                    "written_utc": round(time.time(), 3), "window_s": window_s,
                    "events_total": len(builder.events), "open": len(builder.open_events())},
           "events": evs}
    if activity is not None:     # busiest links touching Europe, for the map's background layer
        doc["activity"] = activity.to_dict(activity_top, builder.region)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(tmp, path)


def run(stream, builder, out_path=None, verbose=True, snapshot=None, snapshot_every=5.0,
        snapshot_window=1800.0, activity=None, activity_top=4000):
    out = open(out_path, "w") if out_path else None
    last_path = None
    closed_seen = set()
    next_snap = time.monotonic() + snapshot_every
    try:
        for obs in stream:
            if snapshot and time.monotonic() >= next_snap:
                write_snapshot(builder, snapshot, snapshot_window, activity, activity_top)
                next_snap = time.monotonic() + snapshot_every
            # one count per announcement message: its prefixes share one as_path tuple
            if activity is not None and obs.kind == "A" and obs.as_path is not last_path:
                last_path = obs.as_path
                activity.feed(obs.as_path, obs.ts)
            ev = builder.feed(obs)
            if ev is None:
                continue
            if ev.end is not None and ev.id not in closed_seen:
                closed_seen.add(ev.id)
                rec = ev.to_dict(builder.now, len(builder.all_points))
                if verbose:
                    print(f"[closed] event {ev.id}: leaker AS{ev.leaker}, {hms(rec['duration_s'])}, "
                          f"{rec['n_points']} points, {rec['n_prefixes']} prefixes")
                if out:
                    out.write(json.dumps(rec) + "\n")
            elif verbose and ev.start == obs.ts and len(ev.active) == 1:
                print(f"[open]   event {ev.id}: leaker AS{ev.leaker} at {utc(ev.start)}")
    except KeyboardInterrupt:
        print("\nstopped.")
    if snapshot and builder.now is not None:
        write_snapshot(builder, snapshot, snapshot_window, activity, activity_top)
    if out:
        for ev in builder.open_events():
            out.write(json.dumps(ev.to_dict(builder.now, len(builder.all_points))) + "\n")
        out.close()
        with open(out_path + ".meta.json", "w") as m:   # run-level facts the scorer needs
            json.dump(dict(total_points=len(builder.all_points), now=builder.now,
                           stats=builder.stats), m)
    summary(builder)


def _paced(stream, speed, sleep=time.sleep, clock=time.monotonic):
    """Replay saved messages at `speed` times real time (1 = as they happened), so a recording
    can drive the live map like a live feed, with no network."""
    t0_ts = t0_wall = None
    for obs in stream:
        if t0_ts is None:
            t0_ts, t0_wall = obs.ts, clock()
        else:
            wait = (obs.ts - t0_ts) / speed - (clock() - t0_wall)
            while wait > 0:
                sleep(min(wait, 1.0))
                wait = (obs.ts - t0_ts) / speed - (clock() - t0_wall)
        yield obs


def _time_limited(stream, seconds):
    stop = time.time() + seconds
    for obs in stream:
        yield obs
        if time.time() >= stop:
            print(f"\ntime limit reached ({seconds / 60:.0f} min).")
            return


def _read_jsonl(path):
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip() and not l.startswith("#")]


def _total_points(events_path, events):
    try:
        with open(events_path + ".meta.json") as m:
            return json.load(m)["total_points"]
    except (OSError, KeyError, ValueError):
        return max((e.get("total_points") or e["n_points"]) for e in events)


def cmd_cutoff(a):
    from .cutoff import derive_cutoff
    evs = _read_jsonl(a.events)
    durs = [e["duration_s"] for e in evs if e.get("duration_s") is not None]
    res = derive_cutoff(durs, n_boot=a.boot)
    print(json.dumps(res, indent=2))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=2)


def cmd_score(a):
    from .hegemony import load_hegemony
    from .severity import ablation, score_event
    evs = _read_jsonl(a.events)
    total = _total_points(a.events, evs)
    if a.cutoff.replace(".", "", 1).isdigit():
        cutoff = float(a.cutoff)
    else:
        with open(a.cutoff) as f:
            cutoff = json.load(f)["cutoff_s"]
    table = load_hegemony(a.hegemony)
    regions = set(a.regions.split(",")) if a.regions else None
    scored = [score_event(e, total, table, cutoff, n_boot=a.boot, regions=regions) for e in evs]
    if a.out:
        with open(a.out, "w") as f:
            for r in scored:
                f.write(json.dumps(r) + "\n")
    print(f"scored {len(scored)} events; cut-off {cutoff:.1f} s; {total} observation points\n")
    for region in sorted({r for e in scored for r in e["regions"]}):
        top = sorted(scored, key=lambda e: -e["regions"][region]["score"])[:a.top]
        print(f"--- {region}: top {len(top)} ---")
        print(f"{'id':>4} {'leaker':>8} {'score':>6} {'95% CI':>15} {'spread':>7} {'dur':>6} {'dep':>6} brief")
        for e in top:
            r = e["regions"][region]
            ci = f"[{r['ci95'][0]:.1f}, {r['ci95'][1]:.1f}]" if r["ci95"] else "-"
            print(f"{e['id']:>4} {e['leaker']:>8} {r['score']:>6.1f} {ci:>15} {r['spread']:>7.3f} "
                  f"{r['duration_component']:>6.2f} {r['dependency']:>6.2f} {'yes' if r['brief'] else ''}")
        print()
    if len(scored) > 2:
        try:
            print("rank correlation with one component removed (lower = that component matters more):")
            print(json.dumps(ablation(scored), indent=2))
        except ImportError:
            print("(install scipy for the component analysis)")


def cmd_aspa(a):
    from .aspa import check_event, load_aspa
    evs = _read_jsonl(a.events)
    rel = load_rels(a.rels)
    table = load_aspa(a.aspa)
    scored = {e["id"]: e for e in _read_jsonl(a.scored)} if a.scored else {}
    rows = []
    for e in evs:
        res = check_event(table, rel, e)
        best = max((r["score"] for r in scored.get(e["id"], {}).get("regions", {}).values()), default=None)
        rows.append(dict(id=e["id"], leaker=e["leaker"], best_score=best, **res))
    if a.out:
        with open(a.out, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    ranked = sorted(rows, key=lambda r: -(r["best_score"] or 0))[:a.top]
    n_conf = sum(1 for r in ranked if r["aspa"] == "confirmed")
    print(f"ASPA records loaded: {len(table)}")
    print(f"of the {len(ranked)} most severe events, ASPA confirms {n_conf} "
          f"({sum(1 for r in ranked if r['aspa'] == 'cannot_tell')} cannot tell, "
          f"{sum(1 for r in ranked if r['aspa'] == 'contradicted')} contradicted)")


def cmd_validate(a):
    from .validate import check, load_incidents, suppressed_matches
    scored = _read_jsonl(a.scored)
    incs = load_incidents(a.incidents)
    if a.only:
        incs = [i for i in incs if i["id"] in a.only.split(",")]
    for row in check(scored, incs, top_k=a.top):
        print(row)
    sup = suppressed_matches(scored, incs)
    print(f"brief (suppressed) events whose leaker appears in an incident report: {len(sup)}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leakradar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("replay", "live", "archive"):
        p = sub.add_parser(name, help="build events from BGP messages")
        p.add_argument("--rels", required=True, help="CAIDA as-rel2 file (.txt or .bz2)")
        p.add_argument("--countries", nargs="+", required=True,
                       help="RIR delegated-extended file(s); shell globs allowed")
        p.add_argument("--org", help="CAIDA AS-to-organisation file (siblings)")
        p.add_argument("--all-regions", action="store_true", help="disable the Europe filter")
        p.add_argument("--join-window", type=int, default=900, help="seconds (default 900)")
        p.add_argument("--out", help="write events as JSON lines (+ .meta.json)")
        p.add_argument("--quiet", action="store_true")
        p.add_argument("--snapshot", help="write the current events to this JSON file every few seconds "
                                          "(read by map/live_server.py)")
        p.add_argument("--snapshot-every", type=float, default=5.0, help="seconds between snapshots (default 5)")
        p.add_argument("--snapshot-window", type=float, default=1800.0,
                       help="closed events stay in the snapshot this many seconds (default 1800)")
        p.add_argument("--activity-top", type=int, default=4000,
                       help="busiest announcement links put in the snapshot for the map (0 = off)")
        p.add_argument("--activity-half-life", type=float, default=300.0,
                       help="seconds for a link's announcement count to fade by half (default 300)")
        if name == "replay":
            p.add_argument("file", help="JSON lines of RIS Live `data` objects (.jsonl or .jsonl.gz)")
            p.add_argument("--speed", type=float,
                           help="replay at this multiple of real time (1 = as recorded); default: as fast as possible")
        if name in ("live", "archive"):
            p.add_argument("--collectors", default="rrc00,rrc03,rrc12,rrc21")
        if name == "live":
            p.add_argument("--save", help="also save raw messages here, for replay later")
            p.add_argument("--minutes", type=float, help="stop after this many minutes")
        if name == "archive":
            p.add_argument("--start", required=True)
            p.add_argument("--end", required=True)

    p = sub.add_parser("cutoff", help="derive the brief/sustained cut-off from event durations")
    p.add_argument("events"); p.add_argument("--out"); p.add_argument("--boot", type=int, default=500)

    p = sub.add_parser("score", help="severity score per event and region, with 95%% CI")
    p.add_argument("events"); p.add_argument("--hegemony", required=True)
    p.add_argument("--cutoff", required=True, help="cutoff.json from `cutoff`, or seconds")
    p.add_argument("--regions", help="e.g. FR,DE (default: all in the hegemony file)")
    p.add_argument("--boot", type=int, default=200); p.add_argument("--top", type=int, default=10)
    p.add_argument("--out")

    p = sub.add_parser("aspa", help="check events against ASPA records")
    p.add_argument("events"); p.add_argument("--aspa", required=True, help="rpki-client JSON")
    p.add_argument("--rels", required=True); p.add_argument("--scored")
    p.add_argument("--top", type=int, default=20); p.add_argument("--out")

    p = sub.add_parser("validate", help="where do documented incidents rank?")
    p.add_argument("scored"); p.add_argument("--incidents", default="eval/incidents.json")
    p.add_argument("--only", help="comma-separated incident ids")
    p.add_argument("--top", type=int, default=10)
    a = ap.parse_args(argv)

    if a.cmd == "cutoff":
        return cmd_cutoff(a)
    if a.cmd == "score":
        return cmd_score(a)
    if a.cmd == "aspa":
        return cmd_aspa(a)
    if a.cmd == "validate":
        return cmd_validate(a)

    t0 = time.time()
    rel = load_rels(a.rels)
    files = [f for pat in a.countries for f in (glob.glob(pat) or [pat])]
    country = load_asn_country(files)
    region = None if a.all_regions else european_asns(country)
    org = load_as2org(a.org) if a.org else {}
    print(f"loaded {len(rel) // 2} relationships, {len(country)} ASN countries, "
          f"{len(org)} AS-to-org entries, "
          f"{'no region filter' if region is None else f'{len(region)} European ASNs'} "
          f"in {time.time() - t0:.1f}s")
    builder = EventBuilder(rel, region_asns=region, org=org, join_window=a.join_window)

    if a.cmd == "replay":
        stream = sources.jsonl_file(a.file)
        if a.speed:
            stream = _paced(stream, a.speed)
    elif a.cmd == "live":
        stream = sources.ris_live(a.collectors.split(","), save_to=a.save)
        if a.minutes:
            stream = _time_limited(stream, a.minutes * 60)
    else:
        stream = sources.archive(a.start, a.end, a.collectors.split(","))
    activity = None
    if a.snapshot and a.activity_top:
        from .activity import LinkActivity
        activity = LinkActivity(a.activity_half_life)
    run(stream, builder, a.out, verbose=not a.quiet, snapshot=a.snapshot,
        snapshot_every=a.snapshot_every, snapshot_window=a.snapshot_window,
        activity=activity, activity_top=a.activity_top)


if __name__ == "__main__":
    main()
