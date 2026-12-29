"""Offline week analysis: raw messages -> changes -> baseline -> incidents -> scores."""
import json
import os

import pytest

from leakradar import week
from leakradar.events import EventBuilder
from leakradar.severity import score_event
from leakradar.sources import from_ris_message

# 10 and 20 are providers of 1 (the leaker); 5 is 1's customer; 30 is a customer of 20
REL = {}
for prov, cust in ((10, 1), (20, 1), (1, 5), (10, 6), (10, 7), (20, 30), (40, 1), (50, 1), (50, 8)):
    REL[(prov, cust)], REL[(cust, prov)] = "p2c", "c2p"
LEAK = [20, 1, 10, 6]          # peer first: 6 -> 10 -> 1 -> 20: up, down, up again
LEAK2 = [40, 1, 10, 6]         # same leaker, other next AS: a new hop over the known link 10 -> 1
LEAK3 = [40, 1, 50, 8]         # same leaker, both links new
CLEAN = [20, 1, 5]
H = 3600


def msg(ts, path=None, prefixes=("192.0.2.0/24",), withdraw=(), host="rrc00.ripe.net", peer="198.51.100.1"):
    ann = [{"next_hop": peer, "prefixes": list(prefixes)}] if path else []
    return dict(timestamp=ts, peer=peer, peer_asn=str((path or [20])[0]), host=host, type="UPDATE",
                path=path or [], announcements=ann, withdrawals=list(withdraw))


def lines(msgs):
    return [json.dumps(m).encode() + b"\n" for m in msgs]


def changes(msgs, **kw):
    return [r.rstrip("\n").split("\t") for r in week.extract_changes(lines(msgs), REL, None, {}, **kw)]


def test_extract_writes_only_changes():
    recs = changes([msg(0, LEAK), msg(10, LEAK), msg(20, CLEAN), msg(30, CLEAN), msg(40, LEAK),
                    msg(50, withdraw=["192.0.2.0/24"])])
    assert [r[0] for r in recs] == ["P", "F", "C", "F", "C"]
    assert recs[1][4] == "10 1 20 1"                       # previous, leaker, next, RFC 7908 type


def test_offline_incidents_match_the_live_builder():
    msgs = [msg(0, LEAK), msg(5, LEAK, ["198.51.100.0/24"]), msg(60, CLEAN), msg(100, LEAK2, peer="198.51.100.2"),
            msg(400, withdraw=["198.51.100.0/24"]), msg(2000, LEAK), msg(2500, CLEAN)]
    b = EventBuilder(REL)
    for m in msgs:
        for o in from_ris_message(m):
            b.feed(o)
    out = []
    inc = week.Incidents(out.append)
    for r in changes(msgs, heartbeat=0):
        inc.feed(float(r[1]), r[0], r[2:])
    inc.finish(2500)
    key = lambda d: (d["leaker"], d["start"], d["end"], d["n_points"], d["n_prefixes"], d["origins"])
    assert sorted(map(key, out), key=str) == sorted((key(e.to_dict(2500)) for e in b.events), key=str)


def test_state_carries_over_from_one_day_file_to_the_next():
    msgs = [msg(0, LEAK), msg(10, CLEAN, ["203.0.113.0/24"]), msg(90000, CLEAN)]
    mem = {}
    split = changes(msgs[:2], memory=mem) + changes(msgs[2:], memory=mem)
    assert split == changes(msgs)
    assert split[-1][0] == "C"                             # the leak from day 1 ends on day 2


def _write(folder, msgs):
    import gzip
    os.makedirs(folder, exist_ok=True)
    with gzip.open(os.path.join(folder, "rrc00.raw_20261224.tsv.gz"), "wt") as f:
        f.writelines(week.extract_changes(lines(msgs), REL, None, {}))


def _build(tmp_path, msgs, start, end, variants=("main",)):
    _write(tmp_path / "ch", msgs)
    meta = week.build(str(tmp_path / "ch"), start, end, str(tmp_path / "run"), variants)
    return meta, week.read_incidents(tmp_path / "run" / "incidents_main.jsonl")


def _two_leaks(second):
    p2 = ["198.51.100.0/24"]
    return [msg(100, LEAK), msg(26 * H, second, p2, peer="198.51.100.2"),
            msg(26 * H + 600, withdraw=p2, peer="198.51.100.2") | {"peer_asn": "40"}, msg(30 * H, CLEAN)]


def test_known_leak_is_dropped_and_one_over_new_links_kept(tmp_path):
    meta, inc = _build(tmp_path, _two_leaks(LEAK3), 25 * H, 40 * H)
    assert meta["baselines"]["main"]["regular"] == 2       # the two links of the old hop
    assert [(e["hops"], e["duration_s"]) for e in inc] == [(["50 1 40 1"], 600.0)]
    assert meta["incidents"]["unfiltered"] == 2            # without the filter the old hop is an incident too
    table = open(tmp_path / "run" / "baseline.tsv").read()
    assert "10 > [1]\t24\t24\t1\tregular" in table and "[1] > 20\t24\t24\t1\tregular" in table


def test_new_pair_over_a_known_link_is_dropped_unless_hops_are_exact(tmp_path):
    meta, inc = _build(tmp_path, _two_leaks(LEAK2), 25 * H, 40 * H, ("main", "exact_hop"))
    assert inc == []
    exact = week.read_incidents(tmp_path / "run" / "incidents_exact_hop.jsonl")
    assert [e["hops"] for e in exact] == [["10 1 40 1"]]


def test_regular_but_not_active_at_the_start_is_still_baseline(tmp_path):
    msgs = []
    for h in range(25):                                    # flaps every hour, gone at the start
        msgs += [msg(h * H + 100, LEAK), msg(h * H + 200, CLEAN)]
    msgs += [msg(27 * H, LEAK), msg(27 * H + 50, CLEAN)]
    meta, inc = _build(tmp_path, msgs, 25 * H, 40 * H)
    assert meta["baselines"]["main"] | {"regular": 2, "ongoing_only": 0} == meta["baselines"]["main"]
    assert inc == []


def test_rare_hop_before_the_period_is_not_baseline(tmp_path):
    msgs = [msg(5 * H, LEAK), msg(5 * H + 60, CLEAN), msg(30 * H, LEAK), msg(31 * H, CLEAN)]
    meta, inc = _build(tmp_path, msgs, 25 * H, 40 * H)
    assert meta["baselines"]["main"]["baseline_keys"] == 0
    assert [e["duration_s"] for e in inc] == [3600.0]


def test_link_keys_keep_the_leakers_role():
    base = week.Baseline(["10 > [1]"], week.link_keys)
    assert "10 1 99 1" in base and "99 1 10 1" not in base   # passing on to 10 is another matter


def test_period_must_be_covered_by_the_recordings(tmp_path):
    with pytest.raises(SystemExit):
        _build(tmp_path, [msg(0, LEAK)], 25 * H, 40 * H)


def test_cutoff_is_not_captured_by_the_sub_second_spike():
    import random
    rnd = random.Random(1)
    d = [0.0] * 3000 + [10 ** rnd.gauss(1.2, 0.3) for _ in range(800)] + [10 ** rnd.gauss(3.8, 0.4) for _ in range(500)]
    inc = [dict(duration_s=x, end=1.0) for x in d] + [dict(duration_s=9e5, end=None)]
    c = week.week_cutoff(inc, n_boot=20)
    assert 60 < c["cutoff_s"] < 1500 and c["methods_agree"]
    assert c["n_up_to_1s"] >= 3000 and c["n_open"] == 1


def test_fast_scores_equal_the_official_score():
    table = {"FR": {6: 0.4, 7: 0.1}, "DE": {7: 0.3}, "ES": {99: 0.9}}
    e = dict(id=1, leaker=1, start=0, end=5000, duration_s=5000.0, n_points=40, origins=[6, 7, 8],
             point_spans=[["a", 0, 5000]])
    fast = week.fast_scores([e], table, 120, 300)[0]
    full = score_event(e, 300, table, 120, n_boot=0)["regions"]
    assert set(fast) == {"FR", "DE"} and full["ES"]["score"] == 0
    for cc in fast:
        assert abs(fast[cc] - full[cc]["score"]) < 0.01


def test_ipv6_withdrawal_in_ris_lives_long_form_ends_the_route():
    """Announced as 2a0b:4e07:63ff::/48, withdrawn as 2a0b:4e07:63ff:0:0:0:0:0/48 (real RIS Live output)."""
    msgs = [msg(0, LEAK, ["2a0b:4e07:63ff::/48"]), msg(60, withdraw=["2a0b:4e07:63ff:0:0:0:0:0/48"])]
    assert [r[0] for r in changes(msgs)] == ["P", "F", "C"]
    b = EventBuilder(REL)                                       # the live map's code path
    for m in msgs:
        for o in from_ris_message(m):
            b.feed(o)
    assert b.events[0].end == 60
