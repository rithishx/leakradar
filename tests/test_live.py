"""Live map pipeline: snapshots from the event builder, paced replay, and the live server's
bundle, which must match map/app/build_data.py on the same input."""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from leakradar import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "samples")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ls = _load("live_server", "map/live_server.py")
bd = _load("build_data_t", "map/app/build_data.py")


def setup_module():
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_demo_data.py")], check=True,
                   stdout=subprocess.DEVNULL)


def _geo(tmp):
    """A tiny Natural Earth-like countries file covering the demo's countries."""
    pts = {"US": (39, -98), "GB": (53, -1.5), "FR": (46.5, 2.5), "DE": (51, 10), "CH": (46.8, 8.2),
           "NL": (52.2, 5.5), "IT": (42.8, 12.5)}
    feats = []
    for cc, (lat, lon) in pts.items():
        sq = [[lon - 1, lat - 1], [lon + 1, lat - 1], [lon + 1, lat + 1], [lon - 1, lat + 1], [lon - 1, lat - 1]]
        feats.append({"type": "Feature", "properties": {"ISO_A2_EH": cc, "ISO_A2": cc, "ADM0_A3": cc + "X",
                                                        "NAME": cc, "LABEL_Y": lat, "LABEL_X": lon},
                      "geometry": {"type": "Polygon", "coordinates": [sq]}})
    g = tmp / "geo.geojson"
    g.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    pl = tmp / "places.geojson"
    pl.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"nameascii": "Paris", "iso_a2": "FR", "latitude": 48.86,
                                           "longitude": 2.35, "pop_max": 1, "scalerank": 0}, "geometry": None}]}))
    return str(g), str(pl)


def _ns(geo, aspa=None, cutoff="60"):
    return argparse.Namespace(rels=os.path.join(S, "rels_demo.txt"), org=None,
                              countries=[os.path.join(S, "delegated_demo.txt")],
                              hegemony=os.path.join(S, "hegemony_demo.csv"), aspa=aspa, cutoff=cutoff,
                              geo=geo, max_events=300)


def _ctx(geo, aspa=None, cutoff="60"):
    return ls.Context(_ns(geo, aspa, cutoff))


def _replay(tmp, *extra):
    ev = str(tmp / "events.jsonl")
    cli.main(["replay", os.path.join(S, "demo_updates.jsonl"), "--rels", os.path.join(S, "rels_demo.txt"),
              "--countries", os.path.join(S, "delegated_demo.txt"), "--out", ev, "--quiet", *extra])
    return ev


# --- snapshots and pacing ----------------------------------------------------------
def test_snapshot_keeps_open_and_recent_events(tmp_path):
    snap = str(tmp_path / "snap.json")
    _replay(tmp_path, "--snapshot", snap, "--snapshot-window", "100000")
    d = json.load(open(snap))
    assert d["meta"]["total_points"] == 3 and d["meta"]["events_total"] == 2
    assert len(d["events"]) == 2                       # both within the (long) window
    _replay(tmp_path, "--snapshot", snap, "--snapshot-window", "60")
    kept = json.load(open(snap))["events"]             # 60 s window: only the leak that closed at the end
    assert [e["leaker"] for e in kept] == [1201]
    assert not os.path.exists(snap + ".tmp")


def test_paced_replay_follows_timestamps():
    class O:
        def __init__(self, ts):
            self.ts = ts
    t = [0.0]
    slept = []

    def sleep(x):
        slept.append(x)
        t[0] += x
    out = [o.ts for o in cli._paced(iter([O(100), O(101), O(105)]), speed=2, sleep=sleep, clock=lambda: t[0])]
    assert out == [100, 101, 105]
    assert abs(sum(slept) - 2.5) < 1e-9                 # (105 - 100) / 2


# --- the live bundle matches build_data.py ---------------------------------------
def test_live_bundle_matches_build_data(tmp_path):
    geo, places = _geo(tmp_path)
    ev = _replay(tmp_path)
    scored = str(tmp_path / "scored.jsonl")
    cli.main(["score", ev, "--hegemony", os.path.join(S, "hegemony_demo.csv"), "--cutoff", "60",
              "--boot", "20", "--out", scored])
    out_dir = tmp_path / "bundle"
    bd.main(["--events", ev, "--scored", scored, "--rels", os.path.join(S, "rels_demo.txt"),
             "--countries", os.path.join(S, "delegated_demo.txt"), "--hegemony", os.path.join(S, "hegemony_demo.csv"),
             "--geo", geo, "--places", places, "--out", str(out_dir)])
    ref = json.load(open(out_dir / "bundle.json"))

    events = [json.loads(l) for l in open(ev)]
    meta = json.load(open(ev + ".meta.json"))
    live = ls.build_bundle(_ctx(geo), {"meta": {"now": meta["now"], "total_points": meta["total_points"]},
                                       "events": events})
    assert [e["id"] for e in live["events"]] == [e["id"] for e in ref["events"]]
    for a, b in zip(live["events"], ref["events"]):
        assert a["best"] == b["best"] and a["brief"] == b["brief"]
        for cc in b["regions"]:
            ra, rb = a["regions"][cc], b["regions"][cc]
            assert ra[0] == rb[0] and ra[3:] == rb[3:]      # score and parts equal; live has no CI
            assert ra[1] is None and ra[2] is None
        for k in ("paths", "collectors", "point_spans", "status", "duration_s", "origins", "leak_types"):
            assert a[k] == b[k], k
    assert set(live["ases"]) == set(ref["ases"])
    for asn, x in live["ases"].items():
        y = ref["ases"][asn]
        assert {k: v for k, v in x.items() if k != "pos"} == {k: v for k, v in y.items() if k != "pos"}
        assert (x["pos"] is None) == (y["pos"] is None)
    assert sorted(map(tuple, live["edges"])) == sorted(map(tuple, ref["edges"]))
    assert live["hegemony"] == ref["hegemony"]


def test_positions_are_stable_as_events_change(tmp_path):
    geo, _ = _geo(tmp_path)
    ctx = _ctx(geo)
    events = [json.loads(l) for l in open(_replay(tmp_path))]
    full = ls.build_bundle(ctx, {"meta": {"total_points": 3}, "events": events})
    one = ls.build_bundle(ctx, {"meta": {"total_points": 3}, "events": events[:1]})
    for asn, x in one["ases"].items():
        assert x["pos"] == full["ases"][asn]["pos"]


def test_aspa_verdict_and_open_event_scored_so_far(tmp_path):
    geo, _ = _geo(tmp_path)
    ctx = _ctx(geo, aspa=os.path.join(S, "aspa_demo.json"))
    e = [json.loads(l) for l in open(_replay(tmp_path))]
    long_ev = max(e, key=lambda x: x["duration_s"])
    b = ls.build_bundle(ctx, {"meta": {"total_points": 3}, "events": [long_ev]})
    assert b["events"][0]["aspa"] in {"confirmed", "cannot_tell", "contradicted"}
    assert "records" in b["meta"]["notes"]["aspa"]


def test_choose_puts_new_events_first_then_scores():
    evs = [{"id": i, "start": 1000 + i, "best": float(i)} for i in range(10)]
    got = [e["id"] for e in ls.choose(evs, now=1009, limit=4)]
    assert set(got) >= {9} and len(got) == 4


# --- the server --------------------------------------------------------------------
def test_server_serves_app_and_live_bundle(tmp_path):
    geo, _ = _geo(tmp_path)
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "index.html").write_text("<!doctype html><title>map</title>")
    snap = str(tmp_path / "snap.json")
    live = ls.LiveData(_ctx(geo), snap)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ls.make_handler(str(app), live))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        get = lambda p: urllib.request.urlopen(base + p, timeout=10)
        b = json.load(get("/data/bundle.json"))
        assert b["events"] == [] and "waiting" in b["meta"]["live"]      # no snapshot yet: empty, not an error
        _replay(tmp_path, "--snapshot", snap, "--snapshot-window", "100000")
        b = json.load(get("/data/bundle.json?t=1"))
        assert len(b["events"]) == 2 and b["meta"]["live"]["events_in_snapshot"] == 2
        assert json.load(get("/data/status.json"))["events_shown"] == 2
        assert get("/index.html").status == 200
        assert get("/data/bundle.json").headers["Cache-Control"] == "no-store"
    finally:
        srv.shutdown()


def test_glob_snapshot_shows_the_newest(tmp_path):
    geo, _ = _geo(tmp_path)
    a, b = tmp_path / "snapshot.json", tmp_path / "snapshot_replay.json"
    a.write_text(json.dumps({"meta": {"total_points": 1}, "events": []}))
    os.utime(a, (1, 1))
    b.write_text(json.dumps({"meta": {"total_points": 7}, "events": []}))
    os.utime(b, (100, 100))
    live = ls.LiveData(_ctx(geo), str(tmp_path / "snapshot*.json"))
    assert json.loads(live.bundle_bytes())["meta"]["total_points"] == 7
    os.utime(a, (200, 200))                             # the live collection writes again
    assert json.loads(live.bundle_bytes())["meta"]["total_points"] == 1


# --- live announcements ------------------------------------------------------------
def test_replay_snapshot_has_activity_and_bundle_keeps_placed_links(tmp_path):
    snap = str(tmp_path / "snap.json")
    _replay(tmp_path, "--snapshot", snap, "--snapshot-window", "100000")
    d = json.load(open(snap))
    act = d["activity"]
    assert act["messages"] > 0 and act["links"]
    assert all(l[2] > 0 and l[0] < l[1] and 0 <= l[5] <= 1 for l in act["links"])
    geo, _ = _geo(tmp_path)
    ctx = _ctx(geo)
    d["activity"]["links"].append([4200000001, 4200000002, 99.0, 1.0, 0.0, 1.0])   # private ASNs: never placed
    b = ls.build_bundle(ctx, d)
    links = b["activity"]["links"]
    assert links and all(l[0] in ctx.pos and l[1] in ctx.pos for l in links)
    assert all(str(a) in b["ases"] for l in links for a in l[:2])            # endpoints have positions
    ctx.max_links = 1
    assert len(ls.build_bundle(ctx, d)["activity"]["links"]) == 1


def test_activity_off_leaves_no_layer(tmp_path):
    snap = str(tmp_path / "snap.json")
    _replay(tmp_path, "--snapshot", snap, "--activity-top", "0")
    d = json.load(open(snap))
    assert "activity" not in d
    geo, _ = _geo(tmp_path)
    assert ls.build_bundle(_ctx(geo), d)["activity"] is None


# --- home cities (PeeringDB) -------------------------------------------------------
def test_peeringdb_home_city_replaces_country_position(tmp_path):
    rows = [l.split("|") for l in open(os.path.join(S, "delegated_demo.txt")) if "|asn|" in l]
    asn, cc = int(rows[0][3]), rows[0][1]
    pdb = tmp_path / "pdb"; pdb.mkdir()
    tables = {"fac": [{"id": 1, "city": "Testville", "country": cc, "latitude": 10.0, "longitude": 20.0}],
              "netfac": [{"local_asn": asn, "fac_id": 1}], "ix": [], "ixfac": [], "netixlan": []}
    for k, v in tables.items():
        (pdb / f"{k}.json").write_text(json.dumps({"data": v}))
    geo, _ = _geo(tmp_path)
    plain = _ctx(geo)
    a = argparse.Namespace(**{**vars(_ns(geo)), "peeringdb": str(pdb)})
    ctx = ls.Context(a)
    assert ctx.pos[asn] == (10.0, 20.0) and ctx.city[asn] == ("Testville", cc)
    other = int(rows[1][3])
    assert ctx.pos[other] == plain.pos[other]                     # not in PeeringDB: unchanged
    events = [json.loads(l) for l in open(_replay(tmp_path))]
    b = ls.build_bundle(ctx, {"meta": {"total_points": 3}, "events": events})
    if str(asn) in b["ases"]:
        assert b["ases"][str(asn)]["loc"] == "city" and b["ases"][str(asn)]["city"] == "Testville"
    assert "PeeringDB" in b["meta"]["notes"]["locations"]
