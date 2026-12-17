"""Objective 6 (harness): do documented incidents rank near the top?

Input: scored events (from `leakradar score`) of a replay that covers an incident's
time window, and eval/incidents.json describing each incident.
"""
import json


def load_incidents(path):
    with open(path) as f:
        return json.load(f)


def rank_of(scored, leaker, region=None):
    """1-based rank of the best event by `leaker` (by score in `region`, or best region)."""
    def key(e):
        if region:
            return e["regions"].get(region, {}).get("score", 0)
        return max((r["score"] for r in e["regions"].values()), default=0)
    ordered = sorted(scored, key=key, reverse=True)
    for i, e in enumerate(ordered, start=1):
        if e["leaker"] == leaker:
            return i, key(e), e
    return None, None, None


def check(scored, incidents, top_k=10):
    rows = []
    for inc in incidents:
        region = inc.get("region")
        rank, score, ev = rank_of(scored, inc["expected_leaker"], region)
        rows.append(dict(id=inc["id"], expected_leaker=inc["expected_leaker"], region=region,
                         found=rank is not None, rank=rank, score=score,
                         in_top_k=bool(rank and rank <= top_k), brief=ev["brief"] if ev else None))
    return rows


def suppressed_matches(scored, incidents):
    """Brief (suppressed) events whose leaker appears in an incident report: possible misses."""
    leakers = {inc["expected_leaker"] for inc in incidents}
    return [e for e in scored if e["brief"] and e["leaker"] in leakers]
