"""Home city per AS from PeeringDB, for the live map. Display only: nothing here feeds detection,
scoring or the country impact (which uses the RIR registration country and IHR hegemony).

A network's *home city* is the city of its RIR registration country where PeeringDB lists most of
its presence (facilities, plus exchange points located through their facilities). A network with
no PeeringDB presence in its registration country keeps its country position: presence listed only
abroad is often partial (AS3356 lists three exchange ports, in ZA and AE, and no facility), and the
map's country shading is by registration country too. Networks with no registration country use
their biggest presence anywhere. Facilities are grouped into cities by country and city
name, and same-country groups closer than MERGE_KM are merged ("Frankfurt" / "Frankfurt am Main").
ASes that share a home city are laid out on a small spiral around it so they do not overlap.
ASes not in PeeringDB keep their country position.

Input: a directory with PeeringDB API answers (fac.json, netfac.json, ix.json, ixfac.json,
netixlan.json, as written by scripts/fetch_peeringdb.sh) or a CAIDA PeeringDB dump
(peeringdb_2_dump_YYYY_MM_DD.json), or a directory holding one.
"""
import glob
import json
import math
import os
import unicodedata
from collections import Counter, defaultdict

OBJS = ("fac", "netfac", "ix", "ixfac", "netixlan")
MERGE_KM = 30.0
SPIRAL_STEP_DEG = 0.035          # radius grows with sqrt(rank): ~0.35 deg for 100 networks
GOLDEN = math.pi * (3 - math.sqrt(5))


def _data(x):
    if isinstance(x, dict):
        x = x.get("data", [])
    return [r for r in (x or []) if isinstance(r, dict) and r.get("status", "ok") != "deleted"]


def load_tables(src):
    """{obj: [records]} from a directory of API answers or a CAIDA dump file."""
    if os.path.isdir(src):
        out = {}
        for obj in OBJS:
            p = os.path.join(src, obj + ".json")
            if os.path.exists(p):
                with open(p) as f:
                    out[obj] = _data(json.load(f))
        if "fac" in out and "netfac" in out:
            return out
        dumps = sorted(glob.glob(os.path.join(src, "peeringdb_2_dump_*.json")))
        if dumps:
            return load_tables(dumps[-1])
        raise FileNotFoundError(f"no PeeringDB data in {src} (run scripts/fetch_peeringdb.sh)")
    with open(src) as f:
        d = json.load(f)
    return {obj: _data(d.get(obj)) for obj in OBJS}


def _norm(city):
    s = unicodedata.normalize("NFKD", city or "").encode("ascii", "ignore").decode().lower()
    return " ".join(s.replace("-", " ").replace(",", " ").split())


def _km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


class Places:
    def __init__(self, src):
        t = load_tables(src)
        self.source = os.path.basename(os.path.normpath(src))
        self._build_cities(t.get("fac", []))
        self._build_presence(t)

    # ---- facilities -> cities --------------------------------------------------------
    def _build_cities(self, facs):
        groups = defaultdict(list)                      # (cc, city) -> [(lat, lon, name, fac_id)]
        for f in facs:
            try:
                lat, lon = float(f.get("latitude")), float(f.get("longitude"))
            except (TypeError, ValueError):
                continue
            if (lat == 0 and lon == 0) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            cc = (f.get("country") or "").upper()
            key = (cc, _norm(f.get("city")) or f"{lat:.1f},{lon:.1f}")
            groups[key].append((lat, lon, (f.get("city") or "").strip(), f["id"]))
        # biggest groups first; a smaller same-country group within MERGE_KM joins the bigger one
        order = sorted(groups.items(), key=lambda kv: -len(kv[1]))
        cities, by_cc = [], defaultdict(list)           # [cc, lat, lon, members]
        for (cc, _), members in order:
            c = (_median([m[0] for m in members]), _median([m[1] for m in members]))
            for city in by_cc[cc]:
                if _km(c, (city[1], city[2])) < MERGE_KM:
                    city[3].extend(members)
                    break
            else:
                city = [cc, c[0], c[1], list(members)]
                cities.append(city)
                by_cc[cc].append(city)
        self.cities, self.fac_city = [], {}
        for cid, (cc, lat, lon, members) in enumerate(cities):
            name = Counter(m[2] for m in members if m[2]).most_common(1)
            self.cities.append({"cc": cc, "lat": lat, "lon": lon, "name": name[0][0] if name else "",
                                "facilities": len(members)})
            for m in members:
                self.fac_city[m[3]] = cid

    # ---- networks -> presence per city -----------------------------------------------
    def _build_presence(self, t):
        self.presence = defaultdict(Counter)            # asn -> Counter(city_id -> weight)
        for r in t.get("netfac", []):
            asn, cid = r.get("local_asn"), self.fac_city.get(r.get("fac_id"))
            if asn and cid is not None:
                self.presence[int(asn)][cid] += 1.0
        ix_cities = defaultdict(set)
        for r in t.get("ixfac", []):
            cid = self.fac_city.get(r.get("fac_id"))
            if cid is not None:
                ix_cities[r.get("ix_id")].add(cid)
        seen = set()
        for r in t.get("netixlan", []):
            asn, ix = r.get("asn"), r.get("ix_id")
            if not asn or (asn, ix) in seen or not ix_cities.get(ix):
                continue
            seen.add((asn, ix))                         # one presence per exchange, however many ports
            cs = ix_cities[ix]
            for cid in cs:
                self.presence[int(asn)][cid] += 1.0 / len(cs)

    def home(self, asn, reg_cc=None):
        """City id of the AS's home city, or None if PeeringDB has no presence for it."""
        counts = self.presence.get(asn)
        if not counts:
            return None
        cand = [c for c in counts if self.cities[c]["cc"] == reg_cc] if reg_cc else list(counts)
        if not cand:
            return None
        return max(cand, key=lambda c: (counts[c], self.cities[c]["facilities"], -c))

    def place(self, asn_country, extra_asns=()):
        """Positions for every AS with PeeringDB presence: {asn: (lat, lon)} and
        {asn: (city name, city country)}. `asn_country` gives each AS's registration country."""
        by_city = defaultdict(list)
        for asn in set(asn_country) | set(extra_asns) | set(self.presence):
            cid = self.home(asn, asn_country.get(asn))
            if cid is not None:
                by_city[cid].append(asn)
        pos, info = {}, {}
        for cid, asns in by_city.items():
            c = self.cities[cid]
            k = 1.0 / max(0.2, math.cos(math.radians(c["lat"])))
            for i, asn in enumerate(sorted(asns)):
                r = SPIRAL_STEP_DEG * math.sqrt(i)
                th = i * GOLDEN
                pos[asn] = (round(c["lat"] + r * math.cos(th), 4), round(c["lon"] + r * math.sin(th) * k, 4))
                info[asn] = (c["name"], c["cc"])
        return pos, info
