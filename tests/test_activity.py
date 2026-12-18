"""Live announcement activity per link (display layer for the live map)."""
import json
import math

from leakradar.activity import LinkActivity
from leakradar.cli import write_snapshot
from leakradar.events import EventBuilder


def test_links_are_undirected_and_prepends_removed():
    act = LinkActivity(half_life_s=300)
    act.feed((3, 2, 2, 2, 1), 100.0)          # peer 3, origin 1, AS2 prepended
    assert set(act.links) == {(2, 3), (1, 2)}
    act.feed((1, 2), 100.0)                   # same link, other direction
    assert act.value((1, 2)) == 2.0
    shares = {tuple(l[:2]): l[5] for l in act.top(10)}
    assert shares[(1, 2)] == 0.5              # once 1 -> 2 (origin 1), once 2 -> 1 (origin 2)
    assert shares[(2, 3)] == 1.0              # 2 -> 3: towards peer 3


def test_value_halves_after_half_life():
    act = LinkActivity(half_life_s=60)
    act.feed((1, 2), 0.0)
    act.feed((5, 6), 60.0)                    # moves stream time on by one half-life
    assert math.isclose(act.value((1, 2)), 0.5, rel_tol=1e-9)


def test_steady_rate_reads_back_as_per_minute():
    act = LinkActivity(half_life_s=60)
    for i in range(3600):                     # 2 messages a second for half an hour
        act.feed((1, 2), i * 0.5)
    (a, b, v, per_min, first, share), = act.top(5)
    assert (a, b) == (1, 2) and first == 0.0
    assert abs(per_min - 120) < 2


def test_top_orders_filters_region_and_prunes():
    act = LinkActivity(half_life_s=10, prune_below=0.02)
    act.feed((7, 8), 0.0)                     # will fade out
    for _ in range(3):
        act.feed((1, 2), 100.0)
    act.feed((2, 9), 100.0)
    act.feed((50, 60), 100.0)                 # outside the region
    top = act.top(10, region={1, 2})
    assert [l[:2] for l in top] == [[1, 2], [2, 9]]
    assert (7, 8) not in act.links            # pruned: 2^-10 < 0.02
    assert (50, 60) in act.links              # kept, just not listed


def test_snapshot_carries_activity(tmp_path):
    b = EventBuilder({}, region_asns={1})
    act = LinkActivity()
    act.feed((1, 2, 3), 10.0)
    b.now = 10.0
    out = tmp_path / "snap.json"
    write_snapshot(b, str(out), activity=act, activity_top=10)
    doc = json.loads(out.read_text())
    assert doc["activity"]["messages"] == 1
    assert [l[:2] for l in doc["activity"]["links"]] == [[1, 2]]     # (2,3) does not touch region {1}
