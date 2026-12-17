"""Objective 5: check events against ASPA and count how many severe leaks ASPA confirms.

Implements the verification procedure of draft-ietf-sidrops-aspa-verification
(upstream and downstream), checked against the IETF 122 SIDROPS worked examples in
tests/test_aspa.py. Re-read the current draft before the final results: it is still
changing (for example its treatment of AS_SETs and route servers).
"""
import json

PPLUS, NOTP, NOATT = "provider+", "not_provider+", "no_attestation"


def load_aspa(path):
    """rpki-client JSON (`rpki-client -j`): items in `aspas` with customer_asid + providers."""
    with open(path) as f:
        data = json.load(f)
    table = {}
    for item in data.get("aspas", []):
        cust = item.get("customer_asid", item.get("customer"))
        cust = int(str(cust).upper().replace("AS", ""))
        table[cust] = {int(str(p).upper().replace("AS", "")) for p in item.get("providers", [])}
    return table


def hop(aspa, x, y):
    if x not in aspa:
        return NOATT
    return PPLUS if y in aspa[x] else NOTP


def up_ramp(aspa, p, strict):
    for i in range(len(p) - 1):
        h = hop(aspa, p[i], p[i + 1])
        if h == NOTP or (strict and h == NOATT):
            return i + 1
    return len(p)


def down_ramp(aspa, p, strict):
    n = len(p)
    for j in range(n, 1, -1):              # j = N .. 2, 1-based
        h = hop(aspa, p[j - 1], p[j - 2])
        if h == NOTP or (strict and h == NOATT):
            return n - j + 1
    return n


def aspa_verify(aspa, p, direction):
    """p: compressed path, origin first, ending with the neighbour that sent the route."""
    n = len(p)
    if direction == "upstream":
        if up_ramp(aspa, p, False) < n:
            return "invalid"
        if up_ramp(aspa, p, True) < n:
            return "unknown"
        return "valid"
    if up_ramp(aspa, p, False) + down_ramp(aspa, p, False) < n:
        return "invalid"
    if up_ramp(aspa, p, True) + down_ramp(aspa, p, True) < n:
        return "unknown"
    return "valid"


def check_observed_path(aspa, rel, observed):
    """observed: path as seen at the collector, peer first, origin last.

    The verifier is the collector peer (first AS). The path it received is the rest,
    oriented origin first. If the peer's neighbour is its provider -> downstream,
    otherwise upstream; if the relationship is unknown, report both and use downstream
    (the more permissive one) as the verdict, so a guess never manufactures an Invalid.
    """
    if len(observed) < 2:
        return dict(verdict="valid", direction="n/a")
    verifier, neighbour = observed[0], observed[1]
    received = tuple(reversed(observed[1:]))
    t = rel.get((neighbour, verifier))           # neighbour towards verifier
    if t == "p2c":
        return dict(verdict=aspa_verify(aspa, received, "downstream"), direction="downstream")
    if t in ("c2p", "p2p"):
        return dict(verdict=aspa_verify(aspa, received, "upstream"), direction="upstream")
    down = aspa_verify(aspa, received, "downstream")
    up = aspa_verify(aspa, received, "upstream")
    return dict(verdict=down, direction="unknown", upstream_verdict=up)


def check_event(aspa, rel, ev):
    """Confirmed if any example path is Invalid; else unknown if any is Unknown; else valid."""
    results = [check_observed_path(aspa, rel, tuple(int(a) for a in p.split()))
               for p in ev.get("example_paths", [])]
    verdicts = [r["verdict"] for r in results]
    if "invalid" in verdicts:
        summary = "confirmed"
    elif "unknown" in verdicts or not verdicts:
        summary = "cannot_tell"
    else:
        summary = "contradicted"                 # ASPA says the paths are fine
    return dict(aspa=summary, paths=results)
