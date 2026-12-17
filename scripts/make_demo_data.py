"""Write a small SYNTHETIC dataset for the demo and the tests.

All ASNs, prefixes and peers below are invented for illustration; they do not
describe real networks. The scenario:

- Event A (sustained): AS1201, a customer of both transit networks AS1001 and AS1002,
  passes routes for 3 prefixes from AS1001 up to AS1002 (an RFC 7908 type 1 leak).
  Two collector peers see it for 2 hours, then the clean paths come back.
- Event B (brief): AS1202 does the same for one prefix, seen by one peer for 2 seconds.
- Background: clean announcements that should never be flagged.

Run:  python scripts/make_demo_data.py   (writes into samples/)
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "samples")
T0 = 1794474000  # 2026-11-12 09:00:00 UTC

RELS = """# synthetic CAIDA-style relationships: provider|customer|-1|src  or  peer|peer|0|src
1001|1101|-1|demo
1001|1201|-1|demo
1002|1201|-1|demo
1001|1202|-1|demo
1002|1202|-1|demo
1002|1102|-1|demo
1002|1301|-1|demo
1002|1302|-1|demo
1001|1303|-1|demo
1001|1002|0|demo
"""

COUNTRIES = """# synthetic delegated-extended lines: registry|cc|type|start|count|date|status|id
demo|US|asn|1001|1|20000101|assigned|x
demo|GB|asn|1002|1|20000101|assigned|x
demo|FR|asn|1101|1|20000101|assigned|x
demo|DE|asn|1102|1|20000101|assigned|x
demo|CH|asn|1201|1|20000101|assigned|x
demo|NL|asn|1202|1|20000101|assigned|x
demo|FR|asn|1301|1|20000101|assigned|x
demo|FR|asn|1302|1|20000101|assigned|x
demo|IT|asn|1303|1|20000101|assigned|x
"""

PEERS = {1301: "192.0.2.1", 1302: "192.0.2.2", 1303: "192.0.2.3"}
A_PREFIXES = ["198.51.100.0/24", "203.0.113.0/24", "198.18.0.0/24"]
B_PREFIX = "198.18.1.0/24"


def msg(ts, peer, path=None, prefixes=(), withdrawals=(), host="rrc21"):
    d = {"timestamp": ts, "peer": PEERS[peer], "peer_asn": str(peer), "host": host,
         "type": "UPDATE", "path": path or []}
    if prefixes:
        d["announcements"] = [{"next_hop": PEERS[peer], "prefixes": list(prefixes)}]
    if withdrawals:
        d["withdrawals"] = list(withdrawals)
    return d


def build():
    m = []
    # Background: clean paths (origin AS1101 behind AS1001, seen via AS1002 by peers 1301/1302)
    for peer in (1301, 1302):
        m.append(msg(T0, peer, [peer, 1002, 1001, 1101], A_PREFIXES))
    m.append(msg(T0 + 1, 1303, [1303, 1001, 1002, 1102], [B_PREFIX]))
    # Event A starts: peer 1301 then 1302 now see the leaked path via AS1201
    m.append(msg(T0 + 60, 1301, [1301, 1002, 1201, 1001, 1101], A_PREFIXES))
    m.append(msg(T0 + 75, 1302, [1302, 1002, 1201, 1001, 1101], A_PREFIXES))
    # Event B: a 2-second artefact through AS1202 at peer 1303
    m.append(msg(T0 + 300, 1303, [1303, 1001, 1202, 1002, 1102], [B_PREFIX]))
    m.append(msg(T0 + 302, 1303, [1303, 1001, 1002, 1102], [B_PREFIX]))
    # Background noise during the leak: an unrelated clean route that must not be flagged
    m.append(msg(T0 + 900, 1303, [1303, 1001, 1101], ["192.0.2.0/24"]))
    # Event A ends after 2 hours: clean paths return at both peers (one prefix withdrawn instead)
    m.append(msg(T0 + 60 + 7200, 1301, [1301, 1002, 1001, 1101], A_PREFIXES))
    m.append(msg(T0 + 75 + 7200, 1302, [1302, 1002, 1001, 1101], A_PREFIXES[:2]))
    m.append(msg(T0 + 75 + 7200, 1302, withdrawals=[A_PREFIXES[2]]))
    return m


HEGEMONY = """# SYNTHETIC dependency table: how much each region's networks depend on each AS (0..1)
region,asn,hege
FR,1101,0.60
FR,1102,0.05
FR,1002,0.30
DE,1101,0.02
DE,1102,0.50
DE,1002,0.25
"""

ASPA = {"aspas": [                       # SYNTHETIC rpki-client style ASPA records
    {"customer_asid": 1101, "providers": [1001]},
    {"customer_asid": 1001, "providers": [0]},   # AS0 = "I have no providers"
    {"customer_asid": 1002, "providers": [0]},
]}


def many_events(n_brief=400, n_sustained=60, seed=7):
    """SYNTHETIC event durations: many brief blips, fewer sustained leaks (for the cut-off)."""
    import random
    rnd = random.Random(seed)
    evs, t = [], T0
    for i in range(n_brief + n_sustained):
        sustained = i >= n_brief
        dur = rnd.lognormvariate(math.log(2400 if sustained else 4), 0.8 if sustained else 0.7)
        evs.append({"id": i + 1, "leaker": 1200 + i % 50, "status": "closed",
                    "start": t, "end": t + dur, "duration_s": dur,
                    "n_points": rnd.randint(5, 40) if sustained else rnd.randint(1, 4),
                    "origins": [1101 if i % 2 else 1102], "example_paths": [],
                    "point_spans": [], "total_points": 60})
        t += 600
    return evs


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "rels_demo.txt"), "w") as f:
        f.write(RELS)
    with open(os.path.join(OUT, "delegated_demo.txt"), "w") as f:
        f.write(COUNTRIES)
    with open(os.path.join(OUT, "demo_updates.jsonl"), "w") as f:
        f.write("# SYNTHETIC RIS Live messages for the demo (invented ASNs and prefixes)\n")
        for d in build():
            f.write(json.dumps(d) + "\n")
    with open(os.path.join(OUT, "hegemony_demo.csv"), "w") as f:
        f.write(HEGEMONY)
    with open(os.path.join(OUT, "aspa_demo.json"), "w") as f:
        json.dump(ASPA, f, indent=1)
    with open(os.path.join(OUT, "many_events.jsonl"), "w") as f:
        for e in many_events():
            f.write(json.dumps(e) + "\n")
    print("wrote samples/: rels_demo.txt, delegated_demo.txt, demo_updates.jsonl, "
          "hegemony_demo.csv, aspa_demo.json, many_events.jsonl (all synthetic)")
