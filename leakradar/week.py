"""Offline analysis of a recorded period: raw RIS messages -> incidents, with a baseline filter.

Why not use the live events_*.jsonl files? The live collector restarts every UTC midnight and
forgets which routes were leaking, so a long leak is cut into pieces. Here the raw recordings are
read once, as one continuous stream, and the same rules (detect.valley_free, events.Event) apply.

Step 1, `extract` (slow, once): every route's verdict is tracked and only its *changes* are
written ("this route is now flagged at hop X", "this route is no longer flagged").
Step 2, `build` (fast, repeatable): learn the baseline from a learning period, then group the
remaining flagged routes into incidents. Changing a baseline setting only repeats step 2.

A *suspect hop* is (previous AS, leaker, next AS, RFC 7908 type): the leaker learned the route from
`previous` and passed it to `next`. If the relationship data is wrong about one of these links,
the same hop is flagged all the time; a real leak appears as a new hop.

Baseline: a hop is left out when one of its two links (previous -> leaker, or leaker -> next) was
already being flagged before the period (listed in baseline.tsv):
  - "regular": flagged in at least 80 % of the 24 hours before the period starts;
  - "ongoing": flagged at the moment the period starts (its true start is unknown).
Links, not exact hops: one wrong relationship meets many neighbours, and each pair looks like a new
hop. Known cost: a real leak over an already flagged link, or already running at the start, is hidden.

Normally run through scripts/analyse_week.sh.
"""
import argparse
import gc
import glob
import gzip
import heapq
import json
import math
import multiprocessing as mp
import os
import pickle
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone

from .detect import valley_free
from .events import Event
from .model import canonical_prefix, compress, is_reserved

try:                                   # optional, about 3x faster parsing
    from orjson import loads
except ImportError:
    from json import loads

COLLECTORS = ("rrc00", "rrc03", "rrc12", "rrc21")
HEARTBEAT_S = 60.0


def parse_utc(s):
    return datetime.strptime(s.replace("T", " ").rstrip("Z"), "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone.utc).timestamp()


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---- step 1: raw messages -> changes of verdict ------------------------------------------------
def classify(raw_path, rel, region, org):
    """(hop, path) for a flagged AS path, else None. Same checks, in the same order, as
    EventBuilder.feed. hop = (previous, leaker, next, type or 0); path is peer first."""
    flat = tuple(int(a) for a in raw_path if isinstance(a, (int, str)) and str(a).isdigit())
    path = compress(flat)
    if any(is_reserved(a) for a in path):
        return None
    if region is not None and not any(a in region for a in path):
        return None
    p = tuple(reversed(path))
    verdict, leaker, ltype, _ = valley_free(p, rel, org)
    if verdict != "leak":
        return None
    i = _violation_index(p, rel, org, leaker)
    return (p[i - 1] if i else 0, leaker, p[i + 1], ltype or 0), path


def _violation_index(p, rel, org, leaker):
    """Position of the hop where valley_free stopped (a looped path can hold the leaker twice)."""
    for i in range(len(p) - 1):
        if p[i] == leaker and valley_free(p[:i + 2], rel, org)[0] == "leak":
            return i
    raise AssertionError("leaker not on path")


def _lines(files):
    for f in files:
        if f.endswith(".gz"):          # a separate gzip process: decompression runs in parallel, and a
            proc = subprocess.Popen(["gzip", "-dc", f], stdout=subprocess.PIPE,   # file still being
                                    stderr=subprocess.DEVNULL, bufsize=1 << 20)   # written is read to its end
            try:
                yield from proc.stdout
            finally:
                proc.stdout.close()
                proc.kill()
                proc.wait()
        else:
            with open(f, "rb") as fh:
                yield from fh


def extract_changes(lines, rel, region, org, host=None, heartbeat=HEARTBEAT_S, memory=None):
    """Yield text records (tab separated, time order as recorded):
    F ts point prefix hop path   route now flagged at this hop (new, or moved from another hop)
    C ts point prefix            route no longer flagged (clean path or withdrawal)
    H ts hop                     hop still being announced (at most one per `heartbeat` seconds)
    P ts point                   first message from an observation point
    """
    return track_changes(_decoded(lines, host), rel, region, org, heartbeat, memory)


def _decoded(lines, host=None):
    marker = f'"host": "{host}'.encode() if host else None
    marker2 = f'"host":"{host}'.encode() if host else None
    for line in lines:
        if marker and marker not in line and marker2 not in line:
            continue
        try:
            d = loads(line)
            float(d["timestamp"])
        except (ValueError, KeyError, TypeError):
            continue
        yield d


def track_changes(messages, rel, region, org, heartbeat=HEARTBEAT_S, memory=None):
    """extract_changes for messages that are already decoded (RIS Live `data` dicts); the archive
    reader (mrt.messages) gives the same dicts."""
    cache = {}
    memory = memory if memory is not None else {}      # survives from one day's file to the next
    state, beats = memory.setdefault("state", {}), memory.setdefault("beats", {})
    for d in messages:
        ts = float(d["timestamp"])
        pkey = (d["host"], d["peer_asn"], d["peer"])
        got = state.get(pkey)
        if got is None:
            point = f'{d["host"]}|{int(d["peer_asn"])}|{d["peer"]}'
            got = state[pkey] = (point, {})
            yield f"P\t{ts:.2f}\t{point}\n"
        point, active = got
        anns = d.get("announcements")
        if anns:
            raw = d.get("path") or []
            try:
                k = tuple(raw)
                v = cache.get(k, 0)
            except TypeError:                                   # trailing AS_SET (a list)
                k = tuple(map(str, raw))
                v = cache.get(k, 0)
            if v == 0:
                r = classify(raw, rel, region, org)
                v = None if r is None else (r[0] + (r[1][-1],), " ".join(map(str, r[0])),
                                            " ".join(map(str, r[1])))
                if len(cache) > 150000:
                    cache.clear()
                cache[k] = v
            for ann in anns:
                for p in ann.get("prefixes", ()):
                    if v is None:
                        if active and active.pop(p, None) is not None:
                            yield f"C\t{ts:.2f}\t{point}\t{p}\n"
                    elif active.get(p) != v[0]:                # hop or origin changed
                        active[p] = v[0]
                        beats[v[1]] = ts
                        yield f"F\t{ts:.2f}\t{point}\t{p}\t{v[1]}\t{v[2]}\n"
                    elif ts - beats.get(v[1], 0) >= heartbeat:
                        beats[v[1]] = ts
                        yield f"H\t{ts:.2f}\t{v[1]}\n"
        if active:
            for p in d.get("withdrawals") or ():
                p = canonical_prefix(p)
                if active.pop(p, None) is not None:
                    yield f"C\t{ts:.2f}\t{point}\t{p}\n"


_REFS = None                           # loaded once in the parent, shared with forked workers


def _extract_worker(host, files, out):
    rel, region, org = _REFS
    gc.disable()
    mem_path = os.path.join(out, f"{host}.memory.pkl")
    memory = {}
    if os.path.exists(mem_path):
        with open(mem_path, "rb") as f:
            memory = pickle.load(f)
    done = memory.setdefault("done", [])
    for path in files:
        name = os.path.basename(path).split(".")[0]
        if name in done:
            continue
        if done and name < done[-1]:
            raise SystemExit(f"{name} is older than {done[-1]}, already processed: delete {out} to start again")
        t0, n, buf = time.time(), 0, []
        target = os.path.join(out, f"{host}.{name}.tsv.gz")
        with gzip.open(target + ".part", "wt", compresslevel=1) as f:
            for rec in extract_changes(_lines([path]), rel, region, org, host=host, memory=memory):
                buf.append(rec)
                if len(buf) >= 20000:
                    f.write("".join(buf)); n += len(buf)
                    if n % 2000000 == 0:
                        print(f"  {host} {utc(float(buf[-1].split(chr(9))[1]))}  ({(time.time() - t0) / 60:.0f} min)", flush=True)
                    buf.clear()
            f.write("".join(buf)); n += len(buf)
        done.append(name)
        with open(mem_path + ".part", "wb") as f:
            pickle.dump(memory, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(target + ".part", target)
        os.replace(mem_path + ".part", mem_path)
        print(f"{host} {name}: done, {n / 1e6:.1f}M changes, {(time.time() - t0) / 60:.1f} min", flush=True)


def load_refs(rels, countries, org=None):
    from .reference import european_asns, load_as2org, load_asn_country, load_rels
    files = [f for pat in countries for f in (sorted(glob.glob(pat)) or [pat])]
    return load_rels(rels), european_asns(load_asn_country(files)), load_as2org(org) if org else {}


# ---- step 2: changes -> baseline and incidents -------------------------------------------------
def read_changes(folder, end=None):
    """All collectors' records merged in time order: (ts, kind, fields)."""
    def one(files):
        for path in files:
            with gzip.open(path, "rt") as f:
                for line in f:
                    x = line.rstrip("\n").split("\t")
                    yield float(x[1]), x[0], x[2:]
    by_host = defaultdict(list)
    for f in sorted(glob.glob(os.path.join(folder, "*.tsv.gz"))):
        by_host[os.path.basename(f).split(".")[0]].append(f)
    if not by_host:
        raise FileNotFoundError(f"no *.tsv.gz in {folder}; run the extract step first")
    for r in heapq.merge(*map(one, by_host.values()), key=lambda r: r[0]):
        if end is not None and r[0] >= end:
            return
        yield r


class Hops:
    """Per suspect hop: the hours (UTC) in which at least one route was flagged at it."""

    def __init__(self, start):
        self.start, self.hour = start, 0
        self.active = defaultdict(int)      # hop -> flagged routes right now
        self.touched = set()                # hops active at any moment of the current hour
        self.hours = defaultdict(list)      # hop -> hour indexes with activity
        self.routes = {}                    # (point, prefix) -> hop

    def advance(self, ts):
        h = int((ts - self.start) // 3600)
        while self.hour < h:
            for hop in self.touched:
                self.hours[hop].append(self.hour)
            self.touched = {hop for hop, n in self.active.items() if n > 0}
            self.hour += 1

    def feed(self, ts, kind, x):
        self.advance(ts)
        if kind == "F":
            key, hop = (x[0], x[1]), x[2]
            old = self.routes.get(key)
            if old == hop:
                return
            if old is not None:
                self.active[old] -= 1
            self.routes[key] = hop
            self.active[hop] += 1
            self.touched.add(hop)
        elif kind == "C":
            old = self.routes.pop((x[0], x[1]), None)
            if old is not None:
                self.active[old] -= 1


class Incidents:
    """Groups flagged routes into incidents with EventBuilder's rules, leaving out the hops in
    `baseline`. Finished incidents go to `sink(record)` at once, so memory stays small."""

    def __init__(self, sink, baseline=frozenset(), join_window=900):
        self.sink, self.baseline, self.join_window = sink, baseline, join_window
        self.owner = {}                     # (point, prefix) -> Event
        self.open_by_leaker, self.open = {}, {}
        self.points = set()
        self.n = 0
        self.now = None
        self.dropped = 0                    # flagged route changes left out by the baseline

    def feed(self, ts, kind, x):
        self.now = ts
        if kind == "P":
            self.points.add(x[0])
        elif kind == "C":
            self._end((x[0], x[1]), ts)
        elif kind == "H":
            if x[0] not in self.baseline:
                ev = self.open_by_leaker.get(int(x[0].split()[1]))
                if ev is not None and x[0] in ev.hops:
                    ev.last_activity = ts
        else:
            self._flag(ts, (x[0], x[1]), x[2], x[3])

    def _flag(self, ts, key, hop, path_s):
        if hop in self.baseline:
            self.dropped += 1
            self._end(key, ts)
            return
        point, prefix = key
        leaker, ltype = int(hop.split()[1]), int(hop.split()[3])
        path = tuple(map(int, path_s.split()))
        ev = self.owner.get(key)
        if ev is not None and ev.leaker != leaker:
            self._end(key, ts)
            ev = None
        ev = ev or self._event_for(leaker, ts)
        if key not in ev.active:
            ev.active[key] = ts
            ev.point_active[point] = ev.point_active.get(point, 0) + 1
            ev.point_spans.setdefault(point, [ts, None])[1] = None
            ev.accepting.update(path[:path.index(leaker)])
        self.owner[key] = ev
        ev.last_activity = ts
        ev.leak_types.add(ltype)
        ev.points.add(point)
        ev.prefixes.add(prefix)
        ev.origins.add(path[-1])
        ev.hops.add(hop)
        if len(ev.example_paths) < 5 and path not in ev.example_paths:
            ev.example_paths.append(path)

    def _event_for(self, leaker, ts):
        ev = self.open_by_leaker.get(leaker)
        if ev is not None and ts - ev.last_activity <= self.join_window:
            return ev
        self.n += 1
        ev = Event(id=self.n, leaker=leaker, start=ts, last_activity=ts)
        ev.hops = set()
        self.open_by_leaker[leaker] = self.open[ev.id] = ev
        return ev

    def _end(self, key, ts):
        ev = self.owner.pop(key, None)
        if ev is None:
            return
        first = ev.active.pop(key)
        ev.route_persistence.append(ts - first)
        pt = key[0]
        ev.point_active[pt] -= 1
        if ev.point_active[pt] <= 0:
            ev.point_spans[pt][1] = ts
        ev.last_activity = ts
        if not ev.active:
            ev.end = ts
            if self.open_by_leaker.get(ev.leaker) is ev:
                del self.open_by_leaker[ev.leaker]
            del self.open[ev.id]
            self.sink(self._record(ev))

    def _record(self, ev):
        spans = ev.point_spans
        ev.point_spans = {}
        d = ev.to_dict(self.now)
        ev.point_spans = spans
        d["point_spans"] = [[p, sp[0], sp[1]] for p, sp in sorted(spans.items(), key=lambda kv: kv[1][0])]
        d["hops"] = sorted(ev.hops)[:50]
        d["n_hops"] = len(ev.hops)
        d["n_prefixes_v6"] = sum(1 for p in ev.prefixes if ":" in p)
        return d

    def finish(self, now):
        """Write the incidents still open at `now` (status "open", duration so far)."""
        self.now = now
        for ev in list(self.open.values()):
            self.sink(self._record(ev))


def exact_keys(hop):
    return (hop,)


def link_keys(hop):
    """The two links of a hop, each with the leaker's role: learned over it, or passed on over it."""
    p, leaker, n, _ = hop.split()
    return (f"{p} > [{leaker}]", f"[{leaker}] > {n}")


class Baseline:
    """Left-out suspects: a hop is in the baseline when any of its keys is."""

    def __init__(self, keys=(), rule=exact_keys):
        self.keys, self.rule, self.memo = set(keys), rule, {}

    def __contains__(self, hop):
        got = self.memo.get(hop)
        if got is None:
            got = self.memo[hop] = any(k in self.keys for k in self.rule(hop))
        return got


def learn(hops, learn_hours, min_share, rule=exact_keys):
    """{key: (hours active, routes now)} for the regular and for the ongoing keys, at the moment `hops`
    has reached. Hours counted: the last `learn_hours` complete hours."""
    first, hours, now = hops.hour - learn_hours, defaultdict(set), defaultdict(int)
    for h, hs in hops.hours.items():
        recent = [x for x in hs if x >= first]
        if recent:
            for k in rule(h):
                hours[k].update(recent)
    for h, n in hops.active.items():
        if n > 0:
            for k in rule(h):
                now[k] += n
    regular = {k: (len(x), now.get(k, 0)) for k, x in hours.items() if len(x) >= min_share * learn_hours}
    ongoing = {k: (len(hours.get(k, ())), n) for k, n in now.items() if k not in regular}
    return regular, ongoing


VARIANTS = {   # name: (learning hours, minimum share of hours, rule)
    "main": (24, 0.8, link_keys), "share50": (24, 0.5, link_keys), "share95": (24, 0.95, link_keys),
    "learn12h": (12, 0.8, link_keys), "exact_hop": (24, 0.8, exact_keys),
}


def build(changes, start, end, out, variants=("main",), join_window=900):
    """One pass over the changes: learn until `start`, then build incidents until `end`."""
    os.makedirs(out, exist_ok=True)
    gc.disable()          # millions of small live objects and no reference cycles: collecting only costs time
    hops, files, builders = None, [], {}
    points, feeds, t0, next_note = set(), [], time.time(), 0
    counts = defaultdict(int)

    def sink_to(name):
        f = open(os.path.join(out, f"incidents_{name}.jsonl"), "w")
        files.append(f)

        def sink(rec):
            if name == "unfiltered" and rec["end"] is not None and rec["end"] < start:
                return                                         # over before the period started
            counts[name] += 1
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        return sink

    builders["unfiltered"] = Incidents(sink_to("unfiltered"), join_window=join_window)
    feeds.append(builders["unfiltered"].feed)
    info = {}
    data_start = None
    for ts, kind, x in read_changes(changes, end):
        if hops is None:
            data_start = ts
            hops = Hops(start - math.ceil((start - ts) / 3600) * 3600 if ts < start else ts)   # aligned to `start`
        if ts >= start and "main" not in builders:
            hops.advance(start)
            for name in variants:
                lh, share, rule = VARIANTS[name]
                regular, ongoing = learn(hops, lh, share, rule)
                builders[name] = Incidents(sink_to(name), Baseline({**regular, **ongoing}, rule), join_window)
                feeds.append(builders[name].feed)
                info[name] = dict(learn_hours=lh, min_share=share, rule=rule.__name__, regular=len(regular),
                                  ongoing_only=len(ongoing), baseline_keys=len(regular) + len(ongoing))
                if name == "main":
                    write_baseline(os.path.join(out, "baseline.tsv"), regular, ongoing, lh)
        if kind == "P":
            points.add(x[0])
        hops.feed(ts, kind, x)
        for feed in feeds:
            feed(ts, kind, x)
        if ts >= next_note:
            next_note = ts + 6 * 3600
            print(f"  {utc(ts)}  ({(time.time() - t0) / 60:.0f} min)", flush=True)
    if "main" not in builders:
        raise SystemExit(f"the recordings stop before the period starts ({utc(start)})")
    last = ts
    hops.advance(end if last >= end - 60 else last)
    for b in builders.values():
        b.finish(last)
    for f in files:
        f.close()
    write_hops(os.path.join(out, "hops.tsv"), hops)
    meta = dict(data_start=data_start, start=start, end=end, last_message=last, now=last,
                total_points=len(points), incidents=dict(counts), baselines=info,
                dropped_changes={n: b.dropped for n, b in builders.items()})
    with open(os.path.join(out, "build.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return meta


def write_baseline(path, regular, ongoing, learn_hours):
    """`[AS]` is the suspected leaker: `1 > [2]` = 2 learned it from 1, `[2] > 3` = 2 passed it to 3."""
    with open(path, "w") as f:
        f.write("link\thours_active\tof_hours\troutes_at_start\treason\n")
        for why, d in (("regular", regular), ("ongoing", ongoing)):
            for k, (h, n) in sorted(d.items(), key=lambda kv: -kv[1][1]):
                f.write(f"{k}\t{h}\t{learn_hours}\t{n}\t{why}\n")


def write_hops(path, hops):
    """Every suspect hop ever seen, with the hours (since `Hops.start`) it was active."""
    with gzip.open(path + ".gz", "wt") as f:
        f.write(f"# hour 0 starts {utc(hops.start)} UTC\nhop\tn_hours\tfirst_hour\tlast_hour\thours\n")
        for h, hs in sorted(hops.hours.items(), key=lambda kv: -len(kv[1])):
            runs, a = [], hs[0]
            for x, y in zip(hs, hs[1:] + [None]):
                if y != x + 1:
                    runs.append(f"{a}-{x}" if a != x else str(a)); a = y
            f.write(f"{h}\t{len(hs)}\t{hs[0]}\t{hs[-1]}\t{','.join(runs)}\n")


# ---- step 3: cut-off, scores, ASPA, report -----------------------------------------------------
def read_incidents(path):
    with open(path) as f:
        return [json.loads(l) for l in f]


def week_cutoff(incidents, n_boot=100):
    """cutoff.derive_cutoff on the incidents longer than 1 s that also ended in the period.

    Over half of all incidents last under a second. They sit on the 1-second floor of the log scale,
    and the mixture then spends one component on that spike (cut-off = 1.0 s, meaningless). They
    are brief by any definition, so they are left out of the fit, not out of the results.
    Incidents still open at the end are left out of the fit because their duration is unknown."""
    from .cutoff import derive_cutoff
    d = [e["duration_s"] for e in incidents]
    fit = [e["duration_s"] for e in incidents if e["end"] is not None and e["duration_s"] > 1.0]
    res = derive_cutoff(fit, n_boot=n_boot)
    res.update(n_incidents=len(d), n_up_to_1s=sum(1 for x in d if x <= 1.0),
               n_open=sum(1 for e in incidents if e["end"] is None))
    g, o = res["gmm_cutoff_s"], res["otsu_cutoff_s"]
    res["methods_agree"] = bool(g and o and max(g, o) / min(g, o) <= 3)
    return json.loads(json.dumps(res, default=float))


def fast_scores(incidents, table, cutoff, total_points, max_duration=24 * 3600):
    """The point score of severity.score_event for every incident and country (no interval), using
    only origins that appear in the hegemony table. Returns [{country: score}] in input order."""
    from .severity import duration_component
    by_asn = defaultdict(list)
    for cc, row in table.items():
        for asn, h in row.items():
            by_asn[asn].append((cc, 1.0 - min(max(h, 0.0), 1.0)))
    out = []
    for e in incidents:
        u = duration_component(e["duration_s"], cutoff, max_duration)
        spread = e["n_points"] / total_points
        keep = {}
        if u > 0:
            for o in e["origins"]:
                for cc, q in by_asn.get(o, ()):
                    keep[cc] = keep.get(cc, 1.0) * q
        out.append({cc: 100 * (spread * u * (1 - q)) ** (1 / 3) for cc, q in keep.items() if q < 1})
    return out


def best_of(scores):
    return max(scores.items(), key=lambda kv: kv[1]) if scores else (None, 0.0)


def org_names(path):
    names, asn_org, asn_name = {}, {}, {}
    with (gzip.open if path.endswith(".gz") else open)(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            if r.get("type") == "Organization":
                names[r["organizationId"]] = r.get("name")
            elif r.get("type") == "ASN":
                asn_org[int(r["asn"])] = r.get("organizationId")
                asn_name[int(r["asn"])] = r.get("name")
    return lambda a: (names.get(asn_org.get(a)) or asn_name.get(a) or "")


def analyse(run, rels, hegemony, org=None, aspa=None, top=20, n_boot=200):
    from .hegemony import load_hegemony
    from .severity import score_event
    with open(os.path.join(run, "build.json")) as f:
        meta = json.load(f)
    table, total, now = load_hegemony(hegemony), meta["total_points"], meta["now"]
    inc = read_incidents(os.path.join(run, "incidents_main.jsonl"))
    if not inc:
        raise SystemExit("no incidents left after the baseline filter")
    cut = week_cutoff(inc)
    cutoff = cut["cutoff_s"]
    scores = fast_scores(inc, table, cutoff, total)
    order = sorted(range(len(inc)), key=lambda i: -best_of(scores[i])[1])
    names = org_names(org) if org else (lambda a: "")
    aspa_table = rel = None
    if aspa:
        from .aspa import check_event, load_aspa
        from .reference import load_rels
        aspa_table, rel = load_aspa(aspa), load_rels(rels)

    ranked, detail = [], max(top, 100)
    with open(os.path.join(run, "scored.jsonl"), "w") as f:
        for rank, i in enumerate(order, 1):
            e, (cc, best) = inc[i], best_of(scores[i])
            if best <= 0:
                break
            row = dict(rank=rank, id=e["id"], leaker=e["leaker"], name=names(e["leaker"]), start=e["start"],
                       end=e["end"], duration_s=e["duration_s"], n_points=e["n_points"],
                       n_prefixes=e["n_prefixes"], n_prefixes_v6=e["n_prefixes_v6"], leak_types=e["leak_types"],
                       n_origins=e["n_origins"], best_country=cc, best_score=round(best, 2),
                       regions={c: round(v, 2) for c, v in sorted(scores[i].items(), key=lambda kv: -kv[1])})
            if aspa_table is not None:
                row["aspa"] = check_event(aspa_table, rel, e)["aspa"]
            if rank <= detail:                                  # full method with its 95% interval
                r = score_event(e, total, table, cutoff, now=now, n_boot=n_boot, regions={cc})["regions"][cc]
                assert abs(r["score"] - best) < 0.02, "fast score and severity.score_event disagree"
                row.update(ci95=r["ci95"], spread=r["spread"], duration_component=r["duration_component"],
                           dependency=r["dependency"], hops=e["hops"][:5], example_paths=e["example_paths"])
                ranked.append(row)
            f.write(json.dumps(row) + "\n")

    def aspa_counts(events):
        """Verdicts for the scored incidents. ASPA records come from the networks themselves, so this is
        a check that does not depend on CAIDA being right about the leaker's links."""
        if aspa_table is None:
            return None
        c = defaultdict(int)
        for e in events:
            c[check_event(aspa_table, rel, e)["aspa"]] += 1
        return dict(c)

    other_cut = cut["otsu_cutoff_s"]
    alt = [best_of(x)[1] for x in fast_scores(inc, table, other_cut, total)]
    alt_top = set(sorted(range(len(inc)), key=lambda i: -alt[i])[:top])
    otsu_overlap = len(alt_top & set(order[:top]))

    stability = {}
    for name in meta["incidents"]:
        if name in ("main", "unfiltered"):
            continue
        other = read_incidents(os.path.join(run, f"incidents_{name}.jsonl"))
        sc = [best_of(x)[1] for x in fast_scores(other, table, cutoff, total)]
        ranks = sorted(range(len(other)), key=lambda i: -sc[i])
        best = ranks[:top]
        hit = sum(1 for r in ranked[:top] if any(
            other[i]["leaker"] == r["leaker"] and other[i]["start"] <= (r["end"] or now)
            and (other[i]["end"] or now) >= r["start"] for i in best))
        stability[name] = dict(incidents=len(other), top_overlap=hit, of=min(top, len(ranked)),
                               aspa=aspa_counts([other[i] for i in ranks if sc[i] > 0]))
    res = dict(meta=meta, cutoff=cut, sustained=sum(1 for e in inc if e["duration_s"] > cutoff),
               scored=sum(1 for x in scores if best_of(x)[1] > 0), stability=stability,
               otsu_top_overlap=otsu_overlap, aspa_main=aspa_counts([inc[i] for i in order if best_of(scores[i])[1] > 0]))
    with open(os.path.join(run, "summary.json"), "w") as f:
        json.dump(res, f, indent=2)
    with open(os.path.join(run, "report.md"), "w") as f:
        f.write(report(res, ranked, inc, top))
    return res


def hms(sec):
    sec = int(round(sec))
    return f"{sec // 3600}h{sec % 3600 // 60:02d}" if sec >= 3600 else f"{sec // 60}m{sec % 60:02d}s"


def report(res, ranked, inc, top):
    m, c = res["meta"], res["cutoff"]
    base, n = m["baselines"]["main"], m["incidents"]
    ci = lambda v: f"{v[0]:.0f}-{v[1]:.0f} s" if v else "-"
    days = (m["last_message"] - m["start"]) / 86400
    out = [f"# LeakRadar analysis: {utc(m['start'])} to {utc(m['last_message'])} UTC ({days:.1f} days)", "",
           "All incidents are *suspected* leaks: routes that break the valley-free rule given CAIDA's "
           "inferred relationships.", "", "## From suspects to results", "",
           "| Step | Count |", "|---|---|",
           f"| Observation points | {m['total_points']} |",
           f"| Incidents without the baseline filter | {n['unfiltered']:,} |",
           f"| Links left out by the baseline (regular / only ongoing at the start) | {base['baseline_keys']:,} "
           f"({base['regular']:,} / {base['ongoing_only']:,}) |",
           f"| Incidents after the filter | {n['main']:,} |",
           f"| - lasting 1 second or less | {c['n_up_to_1s']:,} |",
           f"| - longer than the cut-off (sustained) | {res['sustained']:,} |",
           f"| - still open at the end (duration is a minimum) | {c['n_open']:,} |",
           f"| Sustained incidents that touch a network a European country depends on (score > 0) | {res['scored']:,} |",
           "", "## Cut-off between brief and sustained", "",
           f"- Gaussian mixture: **{c['gmm_cutoff_s'] or 0:.0f} s** (95% interval {ci(c['gmm_ci_s'])}); used for the scores",
           f"- Otsu: {c['otsu_cutoff_s'] or 0:.0f} s (95% interval {ci(c['otsu_ci_s'])})",
           f"- Fitted on {c['n_events']:,} finished incidents longer than 1 s."]
    out.append(f"- With the Otsu value instead, {res['otsu_top_overlap']} of the top {min(top, len(ranked))} stay in the top.")
    if not c["methods_agree"]:
        out.append("- **Warning: the two methods differ by more than a factor of 3.** The durations do not fall "
                   "into two clear groups; report both values and check the ranking with each.")
    out += ["", "| Duration | Incidents after the filter |", "|---|---|"]
    lo = -1.0
    for hi, lab in ((1, "1 s or less"), (10, "1-10 s"), (60, "10 s - 1 min"), (600, "1-10 min"), (3600, "10 min - 1 h"),
                    (21600, "1-6 h"), (86400, "6-24 h"), (float("inf"), "over 24 h")):
        out.append(f"| {lab} | {sum(1 for e in inc if lo < e['duration_s'] <= hi):,} |")
        lo = hi
    out += ["", f"## Top {min(top, len(ranked))} by severity", "",
            "Score of the most affected country, with its 95% interval.", "",
            "| # | Leaker | Start (UTC) | Lasted | Points | Prefixes (v6) | Type | Country | Score | 95% | ASPA |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in ranked[:top]:
        out.append(f"| {r['rank']} | AS{r['leaker']} {r['name'][:32]} | {utc(r['start'])[5:16]} | {hms(r['duration_s'])}"
                   f"{'+' if r['end'] is None else ''} | {r['n_points']} | {r['n_prefixes']} ({r['n_prefixes_v6']}) | "
                   f"{','.join(map(str, r['leak_types'])) or '-'} | {r['best_country']} | {r['best_score']:.1f} | "
                   f"{r['ci95'][0]:.0f}-{r['ci95'][1]:.0f} | {r.get('aspa', '-').replace('_', ' ')} |")
    if res["stability"]:
        def verdicts(a):
            return "-" if not a else f"{a.get('confirmed', 0)} / {a.get('contradicted', 0)} / {a.get('cannot_tell', 0)}"
        out += ["", "## Does the result depend on our baseline settings?", "",
                "ASPA columns: scored incidents that ASPA confirms / contradicts / cannot judge.", "",
                "| Setting | Incidents | Of our top incidents, also in its top | ASPA |", "|---|---|---|---|",
                f"| **ours**: a link flagged in 80% of 24 hours | {n['main']:,} | - | {verdicts(res['aspa_main'])} |"]
        what = {"share50": "50% of hours instead of 80%", "share95": "95% instead of 80%",
                "learn12h": "learn from 12 h instead of 24 h", "exact_hop": "exact hops instead of links (narrower)"}
        for k, v in res["stability"].items():
            out.append(f"| {what.get(k, k)} | {v['incidents']:,} | {v['top_overlap']} of {v['of']} | {verdicts(v['aspa'])} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    global _REFS
    ap = argparse.ArgumentParser(prog="leakradar.week", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract", help="step 1: raw recordings -> verdict changes (slow, once)")
    p.add_argument("--raw", nargs="+", required=True)
    p.add_argument("--rels", required=True); p.add_argument("--org")
    p.add_argument("--countries", nargs="+", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--workers", type=int, default=4, help="collectors processed at the same time")
    p = sub.add_parser("build", help="step 2: baseline + incidents (repeatable)")
    p.add_argument("--changes", required=True); p.add_argument("--out", required=True)
    p.add_argument("--start", required=True, help="period to analyse, UTC"); p.add_argument("--end", required=True)
    p.add_argument("--variants", default="main", help="main, all, or names: " + ", ".join(VARIANTS))
    p = sub.add_parser("analyse", help="step 3: cut-off, scores, ASPA, report.md")
    p.add_argument("--run", required=True, help="the build step's --out")
    p.add_argument("--rels", required=True); p.add_argument("--hegemony", required=True)
    p.add_argument("--org"); p.add_argument("--aspa"); p.add_argument("--top", type=int, default=20)
    a = ap.parse_args(argv)
    if a.cmd == "analyse":
        analyse(a.run, a.rels, a.hegemony, a.org, a.aspa, a.top)
        print("written:", os.path.join(a.run, "report.md"))
    elif a.cmd == "extract":
        files = sorted({f for pat in a.raw for f in glob.glob(pat)})      # days not recorded yet are skipped
        if not files:
            raise SystemExit("no recordings found")
        writing = [f for f in files if time.time() - os.path.getmtime(f) < 300]
        if writing:
            print("skipped for now (still being recorded):", ", ".join(map(os.path.basename, writing)))
            files = [f for f in files if f not in writing]
        os.makedirs(a.out, exist_ok=True)
        _REFS = load_refs(a.rels, a.countries, a.org)
        jobs = [(h, files, a.out) for h in COLLECTORS]
        print(f"reading {len(files)} raw files, {a.workers} collectors at a time", flush=True)
        with mp.get_context("fork").Pool(a.workers) as pool:
            pool.starmap(_extract_worker, jobs, chunksize=1)
    elif a.cmd == "build":
        names = list(VARIANTS) if a.variants == "all" else ["main"] + [v for v in a.variants.split(",") if v != "main"]
        m = build(a.changes, parse_utc(a.start), parse_utc(a.end), a.out, names)
        print(json.dumps(dict(incidents=m["incidents"], baselines=m["baselines"], points=m["total_points"]), indent=2))


if __name__ == "__main__":
    main()
