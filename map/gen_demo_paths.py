"""DEMO ONLY: invent AS paths for the synthetic many_events.jsonl, so the
globe's node-and-route layer has something to draw for all 460 events.

Real runs use map/export_paths.py instead, which reads the paths the event
builder actually saw. Everything this script writes is invented.
"""
import json
import random

ORIGIN_CC = {1101: "FR", 1102: "DE"}
TRANSIT = [(2001, "GB"), (2002, "NL"), (2003, "IT"), (2004, "ES"), (2005, "SE"),
           (2006, "PL"), (2007, "CH"), (2008, "AT"), (2009, "US"), (2010, "GB")]
# Leakers are mostly European; a few far-away ones keep the Venezuela-style story
LEAKER_CC = ["CH", "NL", "IT", "GB", "PL", "RO", "ES", "AT", "CZ", "PT", "SE", "HU",
             "BG", "GR", "DK", "NO", "BE", "IE", "LT", "HR", "SK", "FI", "VE", "CN", "US"]
PEER = [(3001, "FR"), (3002, "DE"), (3003, "NL"), (3004, "SE"), (3005, "AT")]


def main():
    out = {}
    for line in open("samples/many_events.jsonl"):
        e = json.loads(line)
        rng = random.Random(e["id"])
        leaker, origin = e["leaker"], e["origins"][0]
        peer = rng.choice(PEER)
        t_in = rng.choice(TRANSIT)
        t_out = rng.choice(TRANSIT)
        path = [peer[0], t_out[0], leaker, t_in[0], origin]
        countries = {str(peer[0]): peer[1], str(t_out[0]): t_out[1],
                     str(leaker): LEAKER_CC[leaker % len(LEAKER_CC)],
                     str(t_in[0]): t_in[1], str(origin): ORIGIN_CC[origin]}
        out[str(e["id"])] = dict(leaker=leaker, paths=[path], countries=countries)
    json.dump(out, open("out/demo_paths.json", "w"), separators=(",", ":"))
    print(f"wrote out/demo_paths.json for {len(out)} events (all invented)")


if __name__ == "__main__":
    main()
