import json
import math
import os
import subprocess
import sys

from leakradar import sources
from leakradar.cutoff import derive_cutoff, gmm_cutoff, otsu_cutoff
from leakradar.events import EventBuilder
from leakradar.hegemony import load_hegemony, region_dependency
from leakradar.reference import european_asns, load_as2org, load_asn_country, load_rels
from leakradar.severity import duration_component, geo_mean, score_event
from leakradar.validate import check, suppressed_matches

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "samples")


def setup_module():
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_demo_data.py")], check=True)


def demo_events():
    rel = load_rels(os.path.join(S, "rels_demo.txt"))
    region = european_asns(load_asn_country([os.path.join(S, "delegated_demo.txt")]))
    b = EventBuilder(rel, region_asns=region)
    for o in sources.jsonl_file(os.path.join(S, "demo_updates.jsonl")):
        b.feed(o)
    total = len(b.all_points)
    return [e.to_dict(b.now, total) for e in b.events], total


# --- events: spans and accepting ASes -------------------------------------------
def test_point_spans_cover_event_duration():
    evs, _ = demo_events()
    a = max(evs, key=lambda e: e["duration_s"])
    starts = [s for _, s, _ in a["point_spans"]]
    ends = [e for _, _, e in a["point_spans"]]
    assert min(starts) == a["start"] and max(ends) == a["end"]


def test_accepting_ases_are_between_peer_and_leaker():
    evs, _ = demo_events()
    a = max(evs, key=lambda e: e["duration_s"])
    assert set(a["accepting"]) == {1301, 1302, 1002}      # peers and the provider that took it


# --- cut-off ------------------------------------------------------------------------
def test_cutoff_falls_between_the_two_groups():
    evs = [json.loads(l) for l in open(os.path.join(S, "many_events.jsonl"))]
    res = derive_cutoff([e["duration_s"] for e in evs], n_boot=100)
    assert 10 < res["gmm_cutoff_s"] < 600          # brief median 4 s, sustained 40 min
    assert 10 < res["otsu_cutoff_s"] < 600
    lo, hi = res["gmm_ci_s"]
    assert lo <= res["gmm_cutoff_s"] <= hi


def test_cutoff_handles_degenerate_input():
    assert gmm_cutoff([1.0, 1.0, 1.0]) == (None, None)
    assert otsu_cutoff([2.0]) is None


# --- dependency and score -------------------------------------------------------------
def test_dependency_union_formula():
    assert region_dependency([1, 2], {1: 0.5, 2: 0.5}) == 0.75
    assert region_dependency([9], {1: 0.5}) == 0.0


def test_duration_component_and_geomean():
    assert duration_component(5, 60) == 0.0
    assert math.isclose(duration_component(24 * 3600, 60), 1.0)
    assert geo_mean([0.9, 0.0, 0.9], [1, 1, 1]) == 0.0


def test_same_leak_scores_high_for_france_low_for_germany():
    evs, total = demo_events()
    table = load_hegemony(os.path.join(S, "hegemony_demo.csv"))
    a = max(evs, key=lambda e: e["duration_s"])         # leaks prefixes of French AS1101
    r = score_event(a, total, table, cutoff=60, n_boot=100)["regions"]
    assert r["FR"]["score"] > 3 * r["DE"]["score"]
    lo, hi = r["FR"]["ci95"]
    assert lo <= r["FR"]["score"] <= hi + 1e-9


def test_brief_event_scores_zero_and_is_flagged():
    evs, total = demo_events()
    table = load_hegemony(os.path.join(S, "hegemony_demo.csv"))
    b = min(evs, key=lambda e: e["duration_s"])         # the 2-second artefact
    res = score_event(b, total, table, cutoff=60, n_boot=20)
    assert res["brief"] and all(v["score"] == 0 for v in res["regions"].values())


# --- validation harness ----------------------------------------------------------------
def test_validation_ranks_expected_leaker():
    scored = [{"id": 1, "leaker": 10, "brief": False, "regions": {"FR": {"score": 80}}},
              {"id": 2, "leaker": 20, "brief": False, "regions": {"FR": {"score": 30}}},
              {"id": 3, "leaker": 30, "brief": True, "regions": {"FR": {"score": 0}}}]
    rows = check(scored, [{"id": "x", "expected_leaker": 20, "region": "FR"}], top_k=1)
    assert rows[0]["rank"] == 2 and not rows[0]["in_top_k"]
    assert [e["id"] for e in suppressed_matches(scored, [{"expected_leaker": 30}])] == [3]


# --- siblings loader -------------------------------------------------------------------
def test_as2org_both_formats(tmp_path):
    j = tmp_path / "x.as-org2info.jsonl"
    j.write_text('{"type":"Organization","organizationId":"O1"}\n'
                 '{"type":"ASN","asn":"64500","organizationId":"O1"}\n')
    t = tmp_path / "x.as-org2info.txt"
    t.write_text("# format:aut|changed|aut_name|org_id|opaque_id|source\n"
                 "64501|20250101|NAME|O1|x|RIPE\n")
    assert load_as2org(str(j)) == {64500: "O1"}
    assert load_as2org(str(t)) == {64501: "O1"}
