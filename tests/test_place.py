"""AS home cities from PeeringDB (map/place.py), display only."""
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "map"))
from place import Places, load_tables  # noqa: E402

FAC = [  # id, city, country, lat, lon
    (1, "Paris", "FR", 48.86, 2.35), (2, "Paris", "FR", 48.90, 2.30), (3, "Aubervilliers", "FR", 48.91, 2.38),
    (4, "London", "GB", 51.51, -0.09), (5, "London", "GB", 51.50, -0.02),
    (6, "Frankfurt", "DE", 50.11, 8.68), (7, "Frankfurt am Main", "DE", 50.10, 8.66),
    (8, "Nowhere", "XX", 0, 0),                                       # no coordinates: ignored
]


def _write(tmp, netfac, netixlan=(), ixfac=(), dump=False):
    t = {"fac": [{"id": i, "city": c, "country": cc, "latitude": la, "longitude": lo, "status": "ok"}
                 for i, c, cc, la, lo in FAC],
         "netfac": [{"local_asn": a, "fac_id": f, "status": "ok"} for a, f in netfac],
         "ix": [{"id": 1, "city": "London", "country": "GB"}],
         "ixfac": [{"ix_id": i, "fac_id": f} for i, f in ixfac],
         "netixlan": [{"asn": a, "ix_id": i, "status": "ok"} for a, i in netixlan]}
    if dump:
        p = tmp / "peeringdb_2_dump_2026_12_16.json"
        p.write_text(json.dumps({k: {"data": v} for k, v in t.items()}))
        return str(p)
    for k, v in t.items():
        (tmp / f"{k}.json").write_text(json.dumps({"meta": {}, "data": v}))
    return str(tmp)


def test_cities_merge_nearby_names_and_skip_missing_coordinates(tmp_path):
    p = Places(_write(tmp_path, []))
    names = sorted((c["cc"], c["facilities"]) for c in p.cities)
    assert names == [("DE", 2), ("FR", 3), ("GB", 2)]              # Aubervilliers joins Paris; FFM merged
    assert 8 not in p.fac_city


def test_home_city_is_in_the_registration_country_or_none(tmp_path):
    p = Places(_write(tmp_path, [(100, 1), (100, 4), (100, 5),        # FR network, more presence in London
                                 (200, 6), (200, 4)]))
    pos, info = p.place({100: "FR", 200: "NL", 300: "FR"})
    assert info[100] == ("Paris", "FR")                              # has presence at home: stays home
    assert 200 not in pos                                            # none in NL: keeps its country spot
    assert 300 not in pos                                            # not in PeeringDB: keeps country spot
    assert abs(pos[100][0] - 48.9) < 0.2 and abs(pos[100][1] - 2.35) < 0.2


def test_exchange_presence_counts_through_its_facilities(tmp_path):
    p = Places(_write(tmp_path, [(400, 6)], netixlan=[(400, 1), (400, 1)], ixfac=[(1, 4), (1, 5)]))
    assert p.presence[400] == {p.fac_city[6]: 1.0, p.fac_city[4]: 1.0}   # one IX presence, not two
    assert p.place({400: None})[1][400] in (("Frankfurt", "DE"), ("London", "GB"))   # no registration: anywhere
    assert p.place({400: "DE"})[1][400] == ("Frankfurt", "DE")
    p2 = Places(_write(tmp_path, [], netixlan=[(500, 1)], ixfac=[(1, 4)]))
    assert p2.place({500: "GB"})[1][500] == ("London", "GB")


def test_networks_in_one_city_do_not_overlap_and_stay_close(tmp_path):
    p = Places(_write(tmp_path, [(a, 1) for a in range(1000, 1100)]))
    pos, _ = p.place({a: "FR" for a in range(1000, 1100)})
    pts = list(pos.values())
    assert len(set(pts)) == 100
    c = p.cities[p.fac_city[1]]
    assert max(math.hypot(la - c["lat"], (lo - c["lon"]) * math.cos(math.radians(c["lat"]))) for la, lo in pts) < 0.4
    again, _ = Places(_write(tmp_path, [(a, 1) for a in range(1000, 1100)])).place({a: "FR" for a in range(1000, 1100)})
    assert again == pos                                              # stable between runs


def test_caida_dump_format_loads_the_same(tmp_path):
    d = tmp_path / "d"; d.mkdir()
    a = load_tables(_write(tmp_path, [(100, 1)]))
    b = load_tables(_write(d, [(100, 1)], dump=True))
    assert {k: len(v) for k, v in a.items()} == {k: len(v) for k, v in b.items()}
    assert Places(str(d)).place({100: "FR"})[1][100] == ("Paris", "FR")   # directory holding a dump
