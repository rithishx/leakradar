import os
import subprocess
import sys

from leakradar import sources
from leakradar.events import EventBuilder
from leakradar.model import RouteObs
from leakradar.reference import european_asns, load_asn_country, load_rels

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
T0 = 1794474000


def setup_module():
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_demo_data.py")], check=True)


def demo_builder():
    rel = load_rels(os.path.join(SAMPLES, "rels_demo.txt"))
    region = european_asns(load_asn_country([os.path.join(SAMPLES, "delegated_demo.txt")]))
    b = EventBuilder(rel, region_asns=region)
    for obs in sources.jsonl_file(os.path.join(SAMPLES, "demo_updates.jsonl")):
        b.feed(obs)
    return b


def test_demo_finds_one_sustained_and_one_brief_event():
    b = demo_builder()
    assert len(b.events) == 2
    a, brief = sorted(b.events, key=lambda e: -e.duration())
    assert a.leaker == 1201 and a.status == "closed"
    assert a.start == T0 + 60 and a.end == T0 + 75 + 7200
    assert len(a.points) == 2 and len(a.prefixes) == 3 and a.leak_types == {1}
    assert brief.leaker == 1202 and brief.duration() == 2 and len(brief.points) == 1


def test_background_routes_never_flagged():
    b = demo_builder()
    flagged_prefixes = set().union(*(e.prefixes for e in b.events))
    assert "192.0.2.0/24" not in flagged_prefixes


def obs(ts, peer, path, prefix="10.0.0.0/24", kind="A"):
    return RouteObs(ts=ts, collector="rrc00", peer_asn=peer, peer_ip=f"p{peer}",
                    kind=kind, prefix=prefix, as_path=tuple(path))


LEAK = [1301, 1002, 1201, 1001, 1101]
CLEAN = [1301, 1002, 1001, 1101]


def fresh():
    rel = load_rels(os.path.join(SAMPLES, "rels_demo.txt"))
    return EventBuilder(rel, region_asns=None, join_window=900)


def test_withdrawal_closes_event():
    b = fresh()
    b.feed(obs(0, 1301, LEAK))
    b.feed(obs(30, 1301, [], kind="W"))
    (e,) = b.events
    assert e.end == 30 and e.route_persistence == [30]


def test_routes_within_window_join_same_event():
    b = fresh()
    b.feed(obs(0, 1301, LEAK, "10.0.0.0/24"))
    b.feed(obs(100, 1301, CLEAN, "10.0.0.0/24"))        # event closes at 100
    b.feed(obs(200, 1302, [1302] + LEAK[1:], "10.0.1.0/24"))   # new event: old one is closed
    b.feed(obs(250, 1301, LEAK, "10.0.2.0/24"))         # joins the open event (within window)
    assert len(b.events) == 2
    assert len(b.events[1].prefixes) == 2


def test_late_route_starts_new_event_after_window():
    b = fresh()
    b.feed(obs(0, 1301, LEAK, "10.0.0.0/24"))
    b.feed(obs(5000, 1302, [1302] + LEAK[1:], "10.0.1.0/24"))   # > 900 s after last activity
    assert len(b.events) == 2


def test_reserved_asn_is_ignored():
    b = fresh()
    b.feed(obs(0, 1301, [1301, 1002, 64512, 1201, 1001, 1101]))
    assert b.events == [] and b.stats["reserved"] == 1


def test_ris_live_parsing_with_as_set():
    d = {"timestamp": 1.5, "peer": "192.0.2.9", "peer_asn": "3333", "host": "rrc21",
         "path": [3333, 1299, [64496, 64497]],
         "announcements": [{"next_hop": "x", "prefixes": ["10.0.0.0/24", "10.0.1.0/24"]}],
         "withdrawals": ["10.9.0.0/24"]}
    out = list(sources.from_ris_message(d))
    assert [o.kind for o in out] == ["A", "A", "W"]
    assert out[0].as_path == (3333, 1299) and out[0].has_as_set and out[0].peer_asn == 3333
