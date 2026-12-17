"""Valley-free leak check on a compressed path, origin first.

A route travels from p[i] to p[i+1]. A link is 'c2p' (going up), 'p2p' (flat)
or 'p2c' (going down). Once the route has gone flat or down it may never go up
or flat again; the AS that breaks this rule is the leaker.
"""

LEAK_TYPE = {("p2c", "c2p"): 1, ("p2p", "p2p"): 2, ("p2c", "p2p"): 3, ("p2p", "c2p"): 4}


def valley_free(p, rel, org=None):
    """Return (verdict, leaker, rfc7908_type, unknown_links).

    verdict: 'leak', 'clean' (all links known) or 'uncertain' (some links unknown).
    """
    org = org or {}
    phase, prev, unknown = "up", None, 0
    for i in range(len(p) - 1):
        a, b = p[i], p[i + 1]
        if org.get(a) is not None and org.get(a) == org.get(b):
            continue                          # siblings: neither up nor down
        t = rel.get((a, b))
        if t is None:
            unknown += 1
            prev = None
            continue
        if t in ("c2p", "p2p") and phase == "down":
            return "leak", a, LEAK_TYPE.get((prev, t)), unknown
        if t in ("p2p", "p2c"):
            phase = "down"
        prev = t
    return ("clean" if unknown == 0 else "uncertain"), None, None, unknown
