"""Build data/hegemony.csv (region,asn,hege) from IHR country AS Hegemony, for every
European country in leakradar.reference.EUROPE. Run it on a machine with internet access.

    python3 scripts/fetch_hegemony.py                 # newest complete day (2 days ago, UTC)
    python3 scripts/fetch_hegemony.py --date 2019-06-06   # a past date, e.g. for an incident replay

Method (also in docs/decisions.md):
- Source: Internet Health Report (IIJ), country AS hegemony, IPv4, one UTC day.
- weightscheme "eyeball": each network of the country weighted by its share of the country's
  Internet users, so H means "share of the country's users whose traffic depends on this AS".
- transitonly false: keep the country's own access networks, because leaked prefixes are
  often theirs (an origin can be the network a country depends on most).
- The time bins between 00:00 and 00:59 UTC of that day are averaged per AS. Values below --min-hege are dropped.
The API (www.ihr.live, FastAPI) rejects unknown query parameters with HTTP 400 and allows at
most 31 days per request. The raw API answers are saved under data/ihr/ so the table can be checked and reproduced.
"""
import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from leakradar.reference import EUROPE  # noqa: E402

BASES = ["https://www.ihr.live/ihr/api/hegemony/countries/",       # current address
         "https://ihr.iijlab.net/ihr/api/hegemony/countries/"]     # old address (redirects)
UA = {"User-Agent": "leakradar-cs5/0.2 (EPITA student project)", "Accept": "application/json"}


def records(payload):
    """The list of result rows, whichever envelope the API uses."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in ("results", "data", "member", "hydra:member", "items"):
            if isinstance(payload.get(k), list):
                return payload[k]
    return []


def next_url(payload):
    if not isinstance(payload, dict):
        return None
    n = payload.get("next")
    if isinstance(n, str) and n:
        return n
    view = payload.get("hydra:view") or payload.get("view") or {}
    n = view.get("hydra:next") or view.get("next") if isinstance(view, dict) else None
    return n if isinstance(n, str) and n else None


def asn_of(row):
    a = row.get("asn", row.get("asn_id"))
    if isinstance(a, dict):
        a = a.get("number", a.get("asn"))
    return int(str(a).upper().replace("AS", ""))


def aggregate(rows, min_hege=0.001):
    """Mean hegemony per AS over the day's bins -> {asn: hege}."""
    acc = {}
    for r in rows:
        if r.get("hege") is None:
            continue
        a = asn_of(r)
        if a == 0:
            continue
        acc.setdefault(a, []).append(float(r["hege"]))
    out = {a: sum(v) / len(v) for a, v in acc.items()}
    return {a: h for a, h in out.items() if h >= min_hege}


def get_json(url, tries=2, timeout=30):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404) or i == tries - 1:
                raise
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
        time.sleep(2)


def fetch_country(cc, day, args):
    params = {"country": cc, "weightscheme": args.weightscheme, "transitonly": str(args.transitonly).lower(),
              "af": args.af, "timebin__gte": f"{day}T00:00", "timebin__lte": f"{day}T00:59"}
    errors = []
    for base in BASES:
        url, rows, pages, t0 = base + "?" + urllib.parse.urlencode(params), [], [], time.time()
        try:
            while url and len(pages) < 50:
                print(f"\r  {cc} {day}: page {len(pages) + 1}, {len(rows)} rows, {time.time() - t0:.0f} s   ",
                      end="", flush=True)
                payload = get_json(url)
                pages.append(payload)
                rows += records(payload)
                url = next_url(payload)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{base}: {e}")
            print(f"\r  {cc} {day}: {base.split('/')[2]} failed: {e}                ", flush=True)
            continue
        print("\r" + " " * 70 + "\r", end="", flush=True)
        if rows:
            return rows, pages, base
        errors.append(f"{base}: no rows")
    return [], [], "; ".join(errors)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="UTC day YYYY-MM-DD (default: 2 days ago)")
    ap.add_argument("--weightscheme", default="eyeball", choices=["eyeball", "as"])
    ap.add_argument("--transitonly", action="store_true", help="only transit networks (default: all)")
    ap.add_argument("--af", type=int, default=4)
    ap.add_argument("--min-hege", type=float, default=0.001)
    ap.add_argument("--countries", help="comma list, default: all of reference.EUROPE")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "hegemony.csv"))
    ap.add_argument("--probe", action="store_true", help="one test request for FR, print what comes back")
    args = ap.parse_args(argv)
    if args.probe:
        day = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=2)).isoformat()
        q = urllib.parse.urlencode({"country": "FR", "weightscheme": "eyeball", "transitonly": "false", "af": 4,
                                    "timebin__gte": f"{day}T00:00", "timebin__lte": f"{day}T00:59"})
        for base in BASES:
            t0 = time.time()
            try:
                req = urllib.request.Request(base + "?" + q, headers=UA)
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read(1500).decode("utf-8", "replace")
                    print(f"{base}\n  HTTP {r.status} in {time.time() - t0:.1f} s, final URL {r.geturl()}\n  {body[:700]}\n")
            except urllib.error.HTTPError as e:
                print(f"{base}\n  FAILED after {time.time() - t0:.1f} s: {e}\n  {e.read(700).decode('utf-8', 'replace')}\n")
            except Exception as e:  # noqa: BLE001
                print(f"{base}\n  FAILED after {time.time() - t0:.1f} s: {e}\n")
        return 0

    day0 = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=2)
    ccs = sorted(args.countries.upper().split(",")) if args.countries else sorted(EUROPE)
    raw_dir = os.path.join(ROOT, "data", "ihr", day0.isoformat())
    os.makedirs(raw_dir, exist_ok=True)

    table, missing, used = {}, [], set()
    for cc in ccs:
        rows, pages, src = [], [], ""
        for back in range(0 if args.date else 2):
            day = (day0 - dt.timedelta(days=back)).isoformat()
            rows, pages, src = fetch_country(cc, day, args)
            if rows:
                break
        if args.date:
            rows, pages, src = fetch_country(cc, day0.isoformat(), args)
        if not rows:
            missing.append(cc)
            print(f"{cc}: no data ({src})")
            if len(missing) >= 3 and not table:
                print("The first 3 countries all failed: stopping. Run with --probe and send the output.")
                return 1
            continue
        if not any("hege" in r for r in rows):
            print(f"{cc}: rows have no 'hege' field. First row keys: {sorted(rows[0])}")
            print("The IHR API format changed: send this line to the team.")
            return 2
        json.dump(pages, open(os.path.join(raw_dir, f"{cc}.json"), "w"))
        used.add(src)
        table[cc] = aggregate(rows, args.min_hege)
        top = max(table[cc].items(), key=lambda kv: kv[1]) if table[cc] else ("-", 0)
        print(f"{cc}: {len(table[cc]):4d} ASes   top AS{top[0]} = {top[1]:.2f}")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", newline="") as f:
        f.write(f"# IHR country AS hegemony, {day0} (UTC), af={args.af}, weightscheme={args.weightscheme}, "
                f"transitonly={str(args.transitonly).lower()}, mean over the 00:00-00:59 UTC bins, min_hege={args.min_hege}\n")
        f.write(f"# source: {', '.join(sorted(used)) or 'none'}; raw answers in data/ihr/{day0}/\n")
        w = csv.writer(f)
        w.writerow(["region", "asn", "hege"])
        for cc in sorted(table):
            for a, h in sorted(table[cc].items(), key=lambda kv: -kv[1]):
                w.writerow([cc, a, f"{h:.6f}"])
    print(f"\nWrote {args.out}: {sum(len(v) for v in table.values())} rows for {len(table)} countries.")
    if missing:
        print(f"No IHR data for: {', '.join(missing)} (IHR does not monitor every small country).")
    return 0 if table else 1


if __name__ == "__main__":
    sys.exit(main())
