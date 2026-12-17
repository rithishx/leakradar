"""Objective 4, third measure: how much a region depended on the addresses a leak hit.

Input: a CSV of AS Hegemony values per region, with a header row:

    region,asn,hege
    FR,3215,0.41
    FR,5410,0.22
    DE,3320,0.37

`hege` (0..1) is how much the networks of `region` depend on AS `asn`, taken from the
Internet Health Report (IIJ) country/AS dependency data for the analysis date. How the
CSV is produced (website export, API, or computed from IHR's AS Hegemony dumps) is
documented in docs/decisions.md by whoever owns this measure; the scoring code only
needs this file.

Dependency of region r on an event, from the origins o of its leaked prefixes:

    D_r = 1 - prod_o (1 - H_r(o))

This reads as "the chance that region r depends on at least one affected origin". It is
0 when no affected origin matters to r, near 1 when any of them is central to r, and it
cannot exceed 1 however many origins leak.
"""
import csv
from collections import defaultdict


def load_hegemony(path):
    """Return {region: {asn: hege}}."""
    table = defaultdict(dict)
    with open(path, newline="") as f:
        for row in csv.DictReader(r for r in f if not r.startswith("#")):
            table[row["region"].strip().upper()][int(row["asn"])] = float(row["hege"])
    return dict(table)


def region_dependency(origins, hege_for_region, include=None):
    """D_r for one region. `include` optionally adds more ASes (e.g. the leaker)."""
    ases = set(origins) | set(include or ())
    prod = 1.0
    for a in ases:
        h = min(max(hege_for_region.get(a, 0.0), 0.0), 1.0)
        prod *= (1.0 - h)
    return 1.0 - prod


def all_regions(origins, table, include=None):
    return {r: region_dependency(origins, h, include) for r, h in table.items()}
