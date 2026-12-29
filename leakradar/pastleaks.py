"""Test the method on documented past leaks: would we have found them, and would the baseline filter
have hidden them?

For each incident in eval/incidents.json the RIPE RIS archive is replayed through the code of the week
analysis (week.track_changes, week.build, week.fast_scores): same four collectors, 24 hours of learning
before the period, same baseline rule. The relationship, organisation and hegemony files are those of the
time of the leak. The cut-offs are those found on our own week, so nothing is tuned on the test leaks.

Steps (scripts/past_leaks.sh runs them all):
  fetch       archive files -> data/archive/<collector>/<YYYY.MM>/ (resumable)
  run         extract, build and compare -> out/past/<id>/, out/past/report.md
  report      compare again with the incidents already built
  check-live  same five minutes from the archive and from our own live recording: same routes?
"""
import argparse
import gc
import glob
import gzip
import ipaddress
import json
import multiprocessing as mp
import os
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from . import mrt, week
from .model import canonical_prefix
from .week import COLLECTORS, hms, parse_utc, utc

BASE = "https://data.ris.ripe.net"
LEARN_S = 24 * 3600
CUTOFFS = {"mixture": 2400.0, "Otsu": 45.0}        # replaced by out/week/run/summary.json when it exists
UA = {"User-Agent": "leakradar-cs5 (EPITA student project)"}
_REFS = None


# ---- archive files -----------------------------------------------------------------------------
def slots(start, end):
    """Start times of the 5-minute files that cover [start, end)."""
    t = datetime.fromtimestamp(start - start % 300, timezone.utc)
    while t.timestamp() < end:
        yield t
        t += timedelta(minutes=5)


def local_path(root, host, t):
    return os.path.join(root, host, f"{t:%Y.%m}", f"updates.{t:%Y%m%d.%H%M}.gz")


def fetch_one(host, t, root, tries=4):
    """'have', 'ok' or 'missing' (not in the archive), and the file's size."""
    path = local_path(root, host, t)
    if os.path.exists(path):
        return "have", os.path.getsize(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    url = f"{BASE}/{host}/{t:%Y.%m}/{os.path.basename(path)}"
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                want, data = r.headers.get("Content-Length"), r.read()
            if want and len(data) != int(want):
                raise OSError("download cut short")
            with open(path + ".part", "wb") as f:
                f.write(data)
            os.replace(path + ".part", path)
            return "ok", len(data)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "missing", 0
            err = e
        except OSError as e:                         # includes URLError and time-outs
            err = e
        time.sleep(3 * (i + 1))
    raise SystemExit(f"could not download {url}: {err}\nRun the same command again: it continues where it stopped.")


def fetch(jobs, root, workers=6):
    """jobs: [(host, datetime)]. Prints progress and the expected total size."""
    t0, size, got, missing = time.time(), 0, Counter(), []
    pool = ThreadPoolExecutor(workers)
    try:
        for n, (job, (what, b)) in enumerate(zip(jobs, pool.map(lambda j: fetch_one(*j, root), jobs)), 1):
            got[what] += 1
            size += b
            if what == "missing":
                missing.append(job)
            if n % 20 == 0 or n == len(jobs):
                print(f"\r  {n}/{len(jobs)} files, {size / 1e9:.2f} of about {size / n * len(jobs) / 1e9:.1f} GB, "
                      f"{(time.time() - t0) / 60:.0f} min   ", end="", flush=True)
    finally:
        pool.shutdown(cancel_futures=True)           # after an error or Ctrl-C, do not start the rest
    print()
    if missing:
        print(f"  not in the archive: {len(missing)} files, first: {missing[0][0]} {missing[0][1]:%Y-%m-%d %H:%M}")
    return missing


def period(inc):
    a, b = map(parse_utc, inc["window"])
    return a, b


def jobs_for(inc):
    a, b = period(inc)
    return [(h, t) for t in slots(a - LEARN_S, b) for h in COLLECTORS]


# ---- replay ------------------------------------------------------------------------------------
def _extract_worker(host, files, target):
    rel, region, org = _REFS
    gc.disable()
    t0, stats = time.time(), {}

    def stream():
        for i, path in enumerate(files, 1):
            yield from mrt.messages(path, f"{host}.ripe.net", stats)
            if i % 72 == 0:
                print(f"  {host}: {i}/{len(files)} files, {(time.time() - t0) / 60:.0f} min", flush=True)
    with gzip.open(target + ".part", "wt", compresslevel=1) as f:
        for rec in week.track_changes(stream(), rel, region, org):
            f.write(rec)
    os.replace(target + ".part", target)
    print(f"  {host}: done, {stats.get('updates', 0) / 1e6:.1f}M updates, {stats.get('broken', 0)} broken, "
          f"{(time.time() - t0) / 60:.1f} min", flush=True)
    return host, stats


def replay(inc, refs, names, archive, out, workers=2):
    """Archive files -> verdict changes -> incidents, for one documented leak."""
    global _REFS
    folder = os.path.join(out, inc["id"])
    changes = os.path.join(folder, "changes")
    os.makedirs(changes, exist_ok=True)
    a, b = period(inc)
    want = defaultdict(list)
    absent = Counter()
    for h, t in jobs_for(inc):
        p = local_path(archive, h, t)
        if os.path.exists(p):
            want[h].append(p)
        else:
            absent[h] += 1
    if not want:
        raise SystemExit(f"{inc['id']}: no archive files in {archive}; run the fetch step first")
    made_from = dict(refs=names, files={h: len(fs) for h, fs in want.items()})     # other inputs: extract again
    note = os.path.join(changes, "made_from.json")
    same = os.path.exists(note) and json.load(open(note)) == made_from
    todo = [(h, fs, os.path.join(changes, f"{h}.past.tsv.gz")) for h, fs in want.items()
            if not (same and os.path.exists(os.path.join(changes, f"{h}.past.tsv.gz")))]
    if todo:
        _REFS = refs()
        with mp.get_context("fork").Pool(workers) as pool:
            pool.starmap(_extract_worker, todo, chunksize=1)
        with open(note, "w") as f:
            json.dump(made_from, f)
    return week.build(changes, a, b, os.path.join(folder, "run"), list(week.VARIANTS)), dict(absent)


# ---- comparison with the report ----------------------------------------------------------------
def overlaps(e, a, b):
    return e["start"] < b and (e["end"] is None or e["end"] > a)


def evaluate(inc, run, table, cutoffs):
    """What the method says about one documented leak, with each baseline setting."""
    with open(os.path.join(run, "build.json")) as f:
        meta = json.load(f)
    leaker = inc["expected_leaker"]
    a, b = map(parse_utc, inc["leak"])
    res = dict(id=inc["id"], leaker=leaker, documented=[a, b], total_points=meta["total_points"], variants={})
    for name in ["unfiltered"] + list(meta["baselines"]):
        every = week.read_incidents(os.path.join(run, f"incidents_{name}.jsonl"))
        near = [e for e in every if overlaps(e, a - 300, b)]
        mine = sorted((e for e in near if e["leaker"] == leaker), key=lambda e: -e["n_points"] * e["n_prefixes"])
        blamed_next = not mine
        if blamed_next:         # "previous leaker next": the leaker stands just before the blamed network
            mine = sorted((e for e in near if any(h.split()[0] == str(leaker) for h in e["hops"])),
                          key=lambda e: -sum(h.split()[0] == str(leaker) for h in e["hops"]) * e["n_points"] * e["n_prefixes"])
        v = dict(incidents=len(every), found=bool(mine))
        if mine and blamed_next:
            v["blamed_on"] = mine[0]["leaker"]
        if mine:
            e = mine[0]
            v.update(start=e["start"], end=e["end"], duration_s=e["duration_s"], n_points=e["n_points"],
                     n_prefixes=e["n_prefixes"], leak_types=e["leak_types"], hops=e["hops"][:5], parts=len(mine),
                     example_paths=e["example_paths"][:2])
            for label, cut in cutoffs.items() if table else ():
                best = [week.best_of(s) for s in week.fast_scores(every, table, cut, meta["total_points"])]
                cc, score = best[every.index(e)]
                v[label] = dict(cutoff_s=cut, country=cc, score=round(score, 1),
                                rank=1 + sum(s > score for _, s in best) if score > 0 else None,
                                scored=sum(s > 0 for _, s in best))
        res["variants"][name] = v
    with open(os.path.join(run, "baseline.tsv")) as f:
        res["baseline_links"] = [x[0] for x in (l.split("\t") for l in f) if f"[{leaker}]" in x[0]]
    return res


def verdict(r):
    v = r["variants"]
    if not v["unfiltered"]["found"]:
        return "NOT DETECTED, even without the filter"
    if not v["main"]["found"]:
        return "HIDDEN by the baseline filter"
    share = v["main"]["n_prefixes"] / v["unfiltered"]["n_prefixes"]
    extra = [f"blamed on the next network, AS{v['main']['blamed_on']}"] if "blamed_on" in v["main"] else []
    extra += [f"the filter removed {1 - share:.0%} of its prefixes"] if share < 0.9 else []
    return "FOUND" + (", but " + "; ".join(extra) if extra else "")


def report(results, incidents, notes):
    ok = sum(verdict(r).startswith("FOUND") for r in results)
    wrong = sum("blamed_on" in r["variants"]["main"] for r in results)
    out = ["# Test on documented past leaks", "",
           f"**{ok} of {len(results)} found with our baseline filter"
           + (f", {wrong} of them blamed on the wrong network" if wrong else "") + ".** Same code and settings as the week analysis; "
           "reference data from the time of each leak; cut-offs taken from our own week.", ""]
    names = {"unfiltered": "no filter", "main": "**ours** (links, 80% of 24 h)", "share50": "links, 50%",
             "share95": "links, 95%", "learn12h": "links, learn 12 h", "exact_hop": "exact hops"}
    for r in results:
        inc = incidents[r["id"]]
        out += [f"## {r['id']}: AS{r['leaker']}", "", inc["note"], "",
                f"- Documented: {utc(r['documented'][0])[:16]} to {utc(r['documented'][1])[11:16]} UTC. Source: {inc['source']}",
                f"- **Verdict: {verdict(r)}**"]
        m = r["variants"]["main"]
        if m["found"]:
            late = m["start"] - r["documented"][0]
            out.append(f"- We see it start at {utc(m['start'])[11:19]} UTC ({abs(late) / 60:.0f} min "
                       f"{'after' if late >= 0 else 'before'} the documented time), from {m['n_points']} of "
                       f"{r['total_points']} observation points. Example path: `{m['example_paths'][0]}`")
        if "blamed_on" in m:
            out.append(f"- Why another network is blamed: CAIDA lists no relationship between AS{r['leaker']} and "
                       f"AS{m['blamed_on']}, so the check cannot judge that link and stops at the next one.")
        if r["baseline_links"]:
            out.append(f"- Links of this network in the baseline: {len(r['baseline_links'])}, e.g. "
                       + ", ".join(f"`{x}`" for x in r["baseline_links"][:5]))
        out += [f"- {n}" for n in notes.get(r["id"], [])]
        cuts = [k for k in CUTOFFS if k in m] or [k for k in CUTOFFS if k in r["variants"]["unfiltered"]]
        out += ["", "| Baseline | Incidents in the period | Leak found | Lasted | Points | Prefixes |"
                + "".join(f" Score, rank ({k}) |" for k in cuts), "|---|---|---|---|---|---|" + "---|" * len(cuts)]
        for name, v in r["variants"].items():
            row = f"| {names.get(name, name)} | {v['incidents']:,} | {'yes' if v['found'] else 'no'} | "
            if v["found"]:
                row += f"{hms(v['duration_s'])}{'+' if v['end'] is None else ''} | {v['n_points']} | {v['n_prefixes']:,} |"
                for k in cuts:
                    c = v[k]
                    row += (f" {c['country']} {c['score']}, #{c['rank']} of {c['scored']} |" if c["score"] > 0
                            else f" 0 ({'brief' if v['duration_s'] <= c['cutoff_s'] else 'no country affected'}) |")
            else:
                row += "- | - | - |" + " - |" * len(cuts)
            out.append(row)
        out.append("")
    out.append("The rank compares the leak with everything else flagged in the same few hours.")
    return "\n".join(out) + "\n"


def week_cutoffs(path="out/week/run/summary.json"):
    try:
        with open(path) as f:
            c = json.load(f)["cutoff"]
        return {"mixture": c["gmm_cutoff_s"], "Otsu": c["otsu_cutoff_s"]}
    except (OSError, KeyError):
        return dict(CUTOFFS)


def one(pattern, what):
    files = sorted(glob.glob(pattern))
    if not files:
        raise SystemExit(f"{what} missing ({pattern}); run scripts/past_leaks.sh")
    return files[-1]


def as2org_for(folder, day):
    """Newest organisation file not younger than the leak."""
    files = [f for f in sorted(glob.glob(os.path.join(folder, "*.as-org2info.*")))
             if os.path.basename(f)[:8] <= day.replace("-", "")]
    return files[-1] if files else None


# ---- archive against our own recording -----------------------------------------------------------
def _routes(messages, lo, hi):
    norm = lambda ip: str(ipaddress.ip_address(ip))
    c = Counter()
    for d in messages:
        ts = float(d["timestamp"])
        if ts >= hi + 60:
            break
        if lo <= ts < hi:
            who, path = (d["host"].split(".")[0], norm(d["peer"])), " ".join(map(str, d.get("path") or []))
            for ann in d.get("announcements") or ():
                for p in ann["prefixes"]:
                    c[who, "A", p, path] += 1
            for p in d.get("withdrawals") or ():
                c[who, "W", canonical_prefix(p), ""] += 1
    return c


def check_live(day, hhmm, raw, archive):
    t = datetime.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    lo, hi = t.timestamp() + 10, t.timestamp() + 290          # 10 s margin: files are cut at slightly other moments
    old = Counter()
    for h in COLLECTORS:
        old += _routes(mrt.messages(local_path(archive, h, t), f"{h}.ripe.net"), lo, hi)
    live = _routes(week._decoded(week._lines([raw])), lo, hi)
    same = sum((old & live).values())
    n_old, n_live = sum(old.values()), sum(live.values())
    print(f"{day} {hhmm} UTC, 280 s: archive {n_old:,} route changes, our recording {n_live:,}, identical {same:,} "
          f"({same / max(n_old, n_live, 1):.2%})")
    for title, d in (("only in the archive", old - live), ("only in our recording", live - old)):
        if d:
            print(f"  {title}: {sum(d.values()):,}; by collector {dict(Counter(k[0][0] for k in d.elements()))}; "
                  f"e.g. {next(iter(d))}")
    return same, n_old, n_live


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leakradar.pastleaks", description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["list", "fetch", "run", "report", "check-live"])
    ap.add_argument("--only", help="comma-separated incident ids (default: all but the optional ones)")
    ap.add_argument("--incidents", default="eval/incidents.json")
    ap.add_argument("--archive", default="data/archive")
    ap.add_argument("--refs", default="data/past", help="folder with the reference data of the time")
    ap.add_argument("--countries", nargs="+", default=["data/delegated-*-extended-latest"])
    ap.add_argument("--out", default="out/past")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--day", default="2026-12-26"); ap.add_argument("--time", default="00:05")
    a = ap.parse_args(argv)
    with open(a.incidents) as f:
        incs = json.load(f)
    unknown = set(a.only.split(",")) - {i["id"] for i in incs} if a.only else ()
    if unknown:
        raise SystemExit(f"unknown incident: {', '.join(unknown)}")
    incs = [i for i in incs if (i["id"] in a.only.split(",") if a.only else not i.get("optional"))]

    if a.cmd == "list":                                     # for the shell script: id, month, day of the leak, day before
        for i in incs:
            d = datetime.strptime(i["leak"][0][:10], "%Y-%m-%d")
            print(i["id"], f"{d:%Y%m}", f"{d:%Y-%m-%d}", f"{d - timedelta(days=1):%Y-%m-%d}")
    elif a.cmd == "fetch":
        for i in incs:
            print(i["id"])
            fetch(jobs_for(i), a.archive)
        t = datetime.strptime(f"{a.day} {a.time}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        print("five minutes of our own week, to compare archive and live")
        fetch([(h, t) for h in COLLECTORS], a.archive)
    elif a.cmd == "check-live":
        check_live(a.day, a.time, f"data/live/raw_{a.day.replace('-', '')}.jsonl.gz", a.archive)
    else:
        from .hegemony import load_hegemony
        results, notes, cutoffs = [], {}, week_cutoffs()
        for i in incs:
            print(i["id"], flush=True)
            day = i["leak"][0][:10]
            before = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
            rels = one(os.path.join(a.refs, f"{day[:4]}{day[5:7]}01.as-rel2.txt.bz2"), "CAIDA relationships")
            org, heg = as2org_for(a.refs, day), os.path.join(a.refs, f"hegemony_{before}.csv")
            absent = {} if a.cmd == "report" else replay(i, lambda: week.load_refs(rels, a.countries, org), [rels, org], a.archive, a.out, a.workers)[1]
            notes[i["id"]] = [f"Reference data: {os.path.basename(rels)}, {os.path.basename(org) if org else 'no organisation file'}"
                              f"; network countries are today's"]
            if absent:
                notes[i["id"]].append("Archive files missing: " + ", ".join(f"{h} {n}" for h, n in absent.items()))
            table = load_hegemony(heg) if os.path.exists(heg) else None
            if not table:
                notes[i["id"]].append(f"No hegemony data for {before}: not scored")
            results.append(evaluate(i, os.path.join(a.out, i["id"], "run"), table, cutoffs))
        with open(os.path.join(a.out, "results.json"), "w") as f:
            json.dump(results, f, indent=2)
        with open(os.path.join(a.out, "report.md"), "w") as f:
            f.write(report(results, {i["id"]: i for i in incs}, notes))
        for r in results:
            print(f"{r['id']}: {verdict(r)}")
        print("written:", os.path.join(a.out, "report.md"))


if __name__ == "__main__":
    main()
